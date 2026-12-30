"""Sandboxed local execution verifier for dc, jq, macOS BSD sed, sqlite3, and python3."""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ExecutionResult:
    passed: bool
    returncode: int
    stdout: str
    stderr: str
    detail: str


@dataclass
class SkillTestReport:
    skill_path: str
    skill_id: str
    version: str
    passed: bool
    tests_passed: int
    tests_total: int
    failures: list[str] = field(default_factory=list)


class SandboxVerifier:
    """Runs candidate DSL code strictly locally with timeouts and workspace-local temp files."""

    def __init__(self, workspace_dir: Path, timeout: float = 5.0) -> None:
        self.workspace_dir = workspace_dir
        self.tmp_dir = workspace_dir / ".tmp"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.safe_env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "LC_ALL": "C"}

    def _run_cmd(self, cmd: list[str], stdin_data: str = "") -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                cmd,
                input=stdin_data,
                text=True,
                capture_output=True,
                timeout=self.timeout,
                env=self.safe_env,
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except subprocess.TimeoutExpired:
            return -1, "", f"TIMEOUT after {self.timeout}s (possible infinite loop)"
        except Exception as e:
            return -2, "", f"EXECUTION_ERROR: {e}"

    def execute(self, runtime: str, code: str, stdin_data: str = "") -> tuple[int, str, str]:
        rt = runtime.lower().strip()
        if rt == "dc":
            return self._run_cmd(["dc"], stdin_data=code + "\n")
        if rt == "jq":
            return self._run_cmd(["jq", "-c", code], stdin_data=stdin_data)
        if rt in ("sed", "bsd_sed"):
            script_path = self.tmp_dir / f"run_{uuid.uuid4().hex[:10]}.sed"
            script_path.write_text(code + "\n", encoding="utf-8")
            try:
                return self._run_cmd(["sed", "-f", str(script_path)], stdin_data=stdin_data)
            finally:
                if script_path.exists():
                    script_path.unlink()
        if rt in ("sqlite", "sqlite3"):
            return self._run_cmd(["sqlite3", ":memory:"], stdin_data=code + "\n")
        if rt in ("python", "python3"):
            return self._run_cmd(["python3", "-c", code], stdin_data=stdin_data)
        return -3, "", f"Unsupported runtime: {runtime}"

    def verify_case(self, runtime: str, code: str, case: dict[str, Any]) -> ExecutionResult:
        """Verify candidate code against a declarative test case."""
        if not code.strip():
            return ExecutionResult(False, -1, "", "", "Empty code output")

        # Anti-hardcoding check
        for forbidden in case.get("forbidden_substrings", []):
            if str(forbidden) in code:
                return ExecutionResult(
                    False,
                    -1,
                    "",
                    "",
                    f"Rejected: code contains forbidden literal {forbidden!r} (must compute, not hardcode)",
                )

        stdin_data = case.get("stdin", "")
        if isinstance(stdin_data, (dict, list)):
            stdin_data = json.dumps(stdin_data)

        rc, out, err = self.execute(runtime, code, stdin_data=stdin_data)
        if rc != 0:
            return ExecutionResult(False, rc, out, err, f"rc={rc} err={err[:300]}")

        # 1. JSON comparison mode
        if "expected_json" in case:
            try:
                parsed = json.loads(out)
            except Exception as e:
                return ExecutionResult(
                    False, rc, out, err, f"Invalid JSON output {out!r}: {e}"
                )
            exp = case["expected_json"]
            if parsed != exp:
                return ExecutionResult(
                    False, rc, out, err, f"JSON mismatch: got={parsed!r}, expected={exp!r}"
                )
            if case.get("check_key_order") and isinstance(parsed, dict) and isinstance(exp, dict):
                if list(parsed.keys()) != list(exp.keys()):
                    return ExecutionResult(
                        False,
                        rc,
                        out,
                        err,
                        f"Key order mismatch: got={list(parsed.keys())}, expected={list(exp.keys())}",
                    )
            return ExecutionResult(True, rc, out, err, "OK")

        # 2. Last-line exact match (useful for dc/bc single numeric outputs)
        if "expected_last_line" in case:
            lines = [l.strip() for l in out.splitlines() if l.strip()]
            got = lines[-1] if lines else ""
            exp = str(case["expected_last_line"]).strip()
            ok = got == exp
            detail = "OK" if ok else f"Output mismatch: got={got!r} (full={out!r}), expected={exp!r}"
            return ExecutionResult(ok, rc, out, err, detail)

        # 3. Exact lines match (SQLite / sed)
        if "expected_lines" in case:
            got_lines = [l.strip() for l in out.splitlines() if l.strip()]
            exp_lines = [str(l).strip() for l in case["expected_lines"]]
            ok = got_lines == exp_lines
            detail = "OK" if ok else f"Lines mismatch: got={got_lines!r}, expected={exp_lines!r}"
            return ExecutionResult(ok, rc, out, err, detail)

        # 4. Exact stdout match
        if "expected_stdout" in case:
            exp = str(case["expected_stdout"]).strip()
            ok = out == exp
            detail = "OK" if ok else f"Stdout mismatch: got={out!r}, expected={exp!r}"
            return ExecutionResult(ok, rc, out, err, detail)

        return ExecutionResult(True, rc, out, err, "OK (rc=0)")

    def verify_all_cases(
        self, runtime: str, code: str, cases: list[dict[str, Any]]
    ) -> ExecutionResult:
        for idx, case in enumerate(cases):
            res = self.verify_case(runtime, code, case)
            if not res.passed:
                name = case.get("name", f"case_{idx+1}")
                return ExecutionResult(
                    False,
                    res.returncode,
                    res.stdout,
                    res.stderr,
                    f"[{name}] {res.detail}",
                )
        return ExecutionResult(True, 0, "", "", f"All {len(cases)} test(s) passed")

    def verify_skill_document(self, skill_doc: Any) -> SkillTestReport:
        """Run all embedded regression tests inside a SkillDocument."""
        tests = skill_doc.tests
        if not tests:
            return SkillTestReport(
                skill_path=skill_doc.rel_path,
                skill_id=skill_doc.meta.id,
                version=skill_doc.meta.version,
                passed=False,
                tests_passed=0,
                tests_total=0,
                failures=["No embedded regression tests found in skill file"],
            )
        passed_cnt = 0
        failures: list[str] = []
        for idx, t in enumerate(tests):
            t_name = t.get("name", f"test_{idx+1}")
            rt = t.get("runtime", skill_doc.meta.runtime)
            code = t.get("code", "")
            res = self.verify_case(rt, code, t)
            if res.passed:
                passed_cnt += 1
            else:
                failures.append(f"{t_name}: {res.detail}")
        return SkillTestReport(
            skill_path=skill_doc.rel_path,
            skill_id=skill_doc.meta.id,
            version=skill_doc.meta.version,
            passed=(passed_cnt == len(tests)),
            tests_passed=passed_cnt,
            tests_total=len(tests),
            failures=failures,
        )
