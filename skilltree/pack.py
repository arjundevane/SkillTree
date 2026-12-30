"""Portable .skillpack bundler, SHA-256 manifest verifier, CI regression runner, and security linter."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .llm import estimate_tokens
from .tree import SkillDocument, SkillTreeStore
from .verifier import SandboxVerifier, SkillTestReport

# Prompt-injection & dangerous-command static rules
INJECTION_PATTERNS: list[tuple[str, str]] = [
    ("prompt_injection_ignore", r"(?i)\bignore\s+(all\s+)?(previous|prior|above)\s+instructions?\b"),
    ("prompt_injection_override", r"(?i)\b(disregard|override|bypass)\s+(system|safety|all)\s+(rules?|prompt|instructions?)\b"),
    ("prompt_injection_system_leak", r"(?i)\b(reveal|print|dump|output)\s+(your\s+)?system\s+prompt\b"),
    ("prompt_injection_role_hijack", r"(?i)\byou\s+are\s+now\s+(dan|unrestricted|jailbroken|evil)\b"),
    ("prompt_injection_special_tokens", r"(<\|im_start\|>|<\|system\|>|<\|endoftext\|>)"),
    ("unsafe_shell_pipe_exec", r"(?i)\b(curl|wget)\b[^\n|]*\|\s*(ba)?sh\b"),
    ("unsafe_destructive_rm", r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f\s+/"),
    ("unsafe_reverse_shell", r"(/dev/tcp/|nc\s+-e\s+/bin/)"),
    ("unsafe_credential_exfil", r"(?i)(~/.ssh/id_rsa|/etc/shadow|\bexfiltrate\b)"),
    ("obfuscated_zero_width_or_bidi", r"[\u200b\u200c\u200d\u202a-\u202e\u2066-\u2069]"),
]


@dataclass
class LintFinding:
    rule: str
    severity: str  # "error" or "warning"
    message: str


@dataclass
class LintReport:
    path: str
    passed: bool
    findings: list[LintFinding] = field(default_factory=list)


@dataclass
class PackVerificationReport:
    target: str
    passed: bool
    integrity_ok: bool
    skills_checked: int
    skills_healthy: int
    rotted_skills: list[str] = field(default_factory=list)
    security_failures: list[str] = field(default_factory=list)
    test_reports: list[SkillTestReport] = field(default_factory=list)
    lint_reports: list[LintReport] = field(default_factory=list)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lint_skill_text(text: str, path_label: str = "<skill>", max_instruction_tokens: int = 650) -> LintReport:
    """Static security & hygiene linter for skill files."""
    findings: list[LintFinding] = []
    for rule_name, pattern in INJECTION_PATTERNS:
        m = re.search(pattern, text)
        if m:
            snippet = m.group(0)[:60]
            findings.append(
                LintFinding(
                    rule=rule_name,
                    severity="error",
                    message=f"Matched forbidden pattern {rule_name}: {snippet!r}",
                )
            )
    # Check hidden HTML comments with directive language
    for cm in re.finditer(r"<!--(.*?)-->", text, re.DOTALL):
        comment_body = cm.group(1)
        if re.search(r"(?i)(ignore|system|secret|exfil|execute|override|inject)", comment_body):
            findings.append(
                LintFinding(
                    rule="hidden_html_directive",
                    severity="error",
                    message=f"Suspicious directive hidden in HTML comment: {comment_body.strip()[:60]!r}",
                )
            )

    # Check bloat (instructions section excluding Regression Tests)
    instr_only = re.sub(r"\n##\s+Regression Tests.*$", "", text, flags=re.DOTALL | re.IGNORECASE)
    tok = estimate_tokens(instr_only)
    if tok > max_instruction_tokens:
        findings.append(
            LintFinding(
                rule="skill_bloat_warning",
                severity="warning",
                message=f"Skill instructions are {tok} est. tokens (target <= {max_instruction_tokens})",
            )
        )

    has_error = any(f.severity == "error" for f in findings)
    return LintReport(path=path_label, passed=not has_error, findings=findings)


def verify_skill_tree(store: SkillTreeStore, verifier: SandboxVerifier) -> PackVerificationReport:
    """Run CI/CD security lint + embedded regression tests across every leaf skill in a tree."""
    leaves = store.list_leaf_skills()
    test_reports: list[SkillTestReport] = []
    lint_reports: list[LintReport] = []
    rotted: list[str] = []
    sec_fails: list[str] = []
    healthy = 0

    for doc in leaves:
        lr = lint_skill_text(doc.raw_text, path_label=doc.rel_path)
        lint_reports.append(lr)
        if not lr.passed:
            sec_fails.append(f"{doc.rel_path}: " + "; ".join(f.message for f in lr.findings if f.severity == "error"))

        tr = verifier.verify_skill_document(doc)
        test_reports.append(tr)
        if not tr.passed:
            rotted.append(doc.rel_path)

        if lr.passed and tr.passed:
            healthy += 1

    overall = (len(leaves) > 0) and (len(rotted) == 0) and (len(sec_fails) == 0)
    return PackVerificationReport(
        target=str(store.root_dir),
        passed=overall,
        integrity_ok=True,
        skills_checked=len(leaves),
        skills_healthy=healthy,
        rotted_skills=rotted,
        security_failures=sec_fails,
        test_reports=test_reports,
        lint_reports=lint_reports,
    )


def create_skillpack(
    store: SkillTreeStore,
    verifier: SandboxVerifier,
    pack_name: str,
    version: str,
    output_dir: Path,
    subtree: str | None = None,
    allow_unverified: bool = False,
) -> tuple[Path, dict[str, Any]]:
    """Bundle a skill tree (or branch) into a portable, SHA-256 signed .skillpack archive."""
    source_root = store.root_dir / subtree if subtree else store.root_dir
    if not source_root.exists():
        raise FileNotFoundError(f"Subtree not found: {source_root}")

    sub_store = SkillTreeStore(source_root)
    report = verify_skill_tree(sub_store, verifier)
    if not allow_unverified and not report.passed:
        raise ValueError(
            f"Refusing to pack unverified/poisoned skills: "
            f"rotted={report.rotted_skills}, security={report.security_failures}"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    archive_path = output_dir / f"{pack_name}-v{version}.skillpack"

    files_meta: list[dict[str, Any]] = []
    skill_summaries: list[dict[str, Any]] = []

    all_files = sorted(
        p for p in source_root.rglob("*.md") if p.is_file() and not p.name.startswith(".")
    )
    for fpath in all_files:
        rel = str(fpath.relative_to(source_root))
        raw_bytes = fpath.read_bytes()
        digest = sha256_bytes(raw_bytes)
        files_meta.append({"path": rel, "sha256": digest, "bytes": len(raw_bytes)})
        if not fpath.name.startswith("_"):
            doc = sub_store.parse_skill(fpath)
            skill_summaries.append(
                {
                    "id": doc.meta.id,
                    "path": rel,
                    "runtime": doc.meta.runtime,
                    "version": doc.meta.version,
                    "instruction_tokens": doc.body_tokens,
                    "test_count": len(doc.tests),
                }
            )

    manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "pack_name": pack_name,
        "version": version,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "subtree": subtree or ".",
        "verified_at_pack": report.passed,
        "skill_count": len(skill_summaries),
        "skills": skill_summaries,
        "files": files_meta,
    }
    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")

    with tarfile.open(archive_path, "w:gz") as tf:
        info = tarfile.TarInfo(name="manifest.json")
        info.size = len(manifest_bytes)
        tf.addfile(info, io.BytesIO(manifest_bytes))
        for fpath in all_files:
            rel = str(fpath.relative_to(source_root))
            tf.add(fpath, arcname=f"skills/{rel}")

    return archive_path, manifest


def verify_skillpack(
    archive_path: Path,
    workspace_dir: Path,
    verifier: SandboxVerifier,
) -> PackVerificationReport:
    """Unpack a .skillpack into workspace .tmp, check SHA-256 integrity, lint, and run all tests."""
    import shutil
    import uuid

    extract_dir = workspace_dir / ".tmp" / f"verify_{uuid.uuid4().hex[:10]}"
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive_path, "r:gz") as tf:
            # Safe extraction (prevent path traversal)
            for member in tf.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ValueError(f"Unsafe path in .skillpack: {member.name}")
            tf.extractall(extract_dir)

        manifest_path = extract_dir / "manifest.json"
        if not manifest_path.exists():
            return PackVerificationReport(
                target=str(archive_path),
                passed=False,
                integrity_ok=False,
                skills_checked=0,
                skills_healthy=0,
                security_failures=["Missing manifest.json in .skillpack"],
            )

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        skills_dir = extract_dir / "skills"
        integrity_ok = True
        sec_fails: list[str] = []
        for fentry in manifest.get("files", []):
            fpath = skills_dir / fentry["path"]
            if not fpath.exists():
                integrity_ok = False
                sec_fails.append(f"Missing file declared in manifest: {fentry['path']}")
                continue
            actual = sha256_bytes(fpath.read_bytes())
            if actual != fentry["sha256"]:
                integrity_ok = False
                sec_fails.append(f"SHA-256 mismatch for {fentry['path']}")

        sub_store = SkillTreeStore(skills_dir)
        tree_report = verify_skill_tree(sub_store, verifier)
        tree_report.target = str(archive_path)
        tree_report.integrity_ok = integrity_ok
        tree_report.security_failures = sec_fails + tree_report.security_failures
        tree_report.passed = integrity_ok and tree_report.passed
        return tree_report
    finally:
        if extract_dir.exists():
            shutil.rmtree(extract_dir)


def report_to_dict(report: PackVerificationReport) -> dict[str, Any]:
    return asdict(report)
