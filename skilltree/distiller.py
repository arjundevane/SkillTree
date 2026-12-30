"""Execution-gated Skill Distiller & Self-Healer powered by local qwen3.5:2b."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .docs import LocalDocRetriever
from .llm import LocalOllamaClient, estimate_tokens, extract_code_block
from .pack import lint_skill_text
from .tree import (
    SkillDocument,
    SkillMetadata,
    SkillTreeStore,
    bump_patch_version,
)
from .verifier import SandboxVerifier


@dataclass
class DistillOutcome:
    success: bool
    skill: SkillDocument | None
    tokens: int
    elapsed_s: float
    reason: str


DISTILL_SYSTEM = (
    "You are an opinionated Skill Distiller for a small local coding LLM (2B-4B params). "
    "Compress the reference documentation and sandbox lessons into an ultra-crisp, SINGLE-IDIOM cheat-sheet "
    "(140-220 words max) so the small model can adapt it cleanly to NEW, UNSEEN problems in this runtime.\n"
    "Include ONLY these three short sections:\n"
    "## Core Syntax & Single Canonical Idiom\n"
    "## Critical Pitfalls to Avoid\n"
    "## How to Adapt for New Tasks (3-4 short bullets giving exact syntax for common variations from the docs: init values, arithmetic/power/conditional operators, field/column names)\n"
    "STRICT RULES:\n"
    "- Teach ONLY the single canonical idiom proven by the verified working code. NEVER mention alternative/competing approaches.\n"
    "- Do NOT invent new code blocks (the sandbox-verified working code will be appended automatically).\n"
    "- Do NOT include YAML frontmatter or JSON test blocks."
)

HEAL_CODE_SYSTEM = (
    "You are repairing a broken/rotted skill regression test using fresh reference documentation. "
    "Output ONLY a single fenced code block with the fixed executable code and nothing else."
)


class SkillDistiller:
    """Distills verified cache-miss solves into compact skills and auto-heals rotted skills."""

    def __init__(
        self,
        store: SkillTreeStore,
        llm: LocalOllamaClient,
        docs: LocalDocRetriever,
        verifier: SandboxVerifier,
    ) -> None:
        self.store = store
        self.llm = llm
        self.docs = docs
        self.verifier = verifier

    def distill_skill(
        self,
        branch: str,
        skill_id: str,
        title: str,
        runtime: str,
        trigger: str,
        anti_trigger: str,
        doc_text: str,
        verified_task_prompt: str,
        verified_code: str,
        regression_cases: list[dict[str, Any]],
        repair_notes: list[str] | None = None,
    ) -> DistillOutcome:
        """Execution-gated distillation: only writes skill if security lint + regression tests pass."""
        lessons = "\n".join(f"- {n}" for n in (repair_notes or [])) or "- None"
        user_msg = (
            f"Target runtime: {runtime} ({title})\n\n"
            f"Reference Documentation:\n{doc_text[:3600]}\n\n"
            f"Verified Task Solved:\n{verified_task_prompt}\n\n"
            f"Verified Working Code:\n```\n{verified_code}\n```\n\n"
            f"Errors encountered & fixed during sandbox verification:\n{lessons}\n\n"
            "Write the compact reusable Markdown skill instructions now (220-360 words, clear and generalizable)."
        )

        resp = self.llm.chat(
            messages=[
                {"role": "system", "content": DISTILL_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            num_predict=650,
        )
        instructions = re.sub(r"<think>.*?</think>", "", resp.content, flags=re.DOTALL).strip()
        # Strip accidental frontmatter if model included it
        instructions = re.sub(r"^---\n.*?\n---\n?", "", instructions, flags=re.DOTALL).strip()
        if not instructions:
            return DistillOutcome(False, None, resp.total_tokens, resp.elapsed_s, "Empty distilled instructions")

        # Deterministically attach the sandbox-verified working code (prevents hallucinated examples!)
        instructions = (
            f"{instructions}\n\n"
            f"## Verified Working Example ({runtime})\n"
            f"```{runtime}\n{verified_code.strip()}\n```"
        )

        # Build embedded executable regression tests from the verified code + test cases
        embedded_tests: list[dict[str, Any]] = []
        for idx, case in enumerate(regression_cases):
            t_entry = dict(case)
            t_entry["name"] = case.get("name", f"{skill_id}_reg_{idx+1}")
            t_entry["runtime"] = runtime
            t_entry["code"] = verified_code
            embedded_tests.append(t_entry)

        # Gate 1: Security & prompt-injection static lint BEFORE writing
        lint_rep = lint_skill_text(instructions, path_label=f"{branch}/{skill_id}.md")
        if not lint_rep.passed:
            errs = "; ".join(f.message for f in lint_rep.findings if f.severity == "error")
            return DistillOutcome(False, None, resp.total_tokens, resp.elapsed_s, f"Blocked by security linter: {errs}")

        # Gate 2: Execution verification of embedded regression tests BEFORE writing
        ver_res = self.verifier.verify_all_cases(runtime, verified_code, embedded_tests)
        if not ver_res.passed:
            return DistillOutcome(
                False,
                None,
                resp.total_tokens,
                resp.elapsed_s,
                f"Blocked by execution gate: {ver_res.detail}",
            )

        meta = SkillMetadata(
            id=skill_id,
            title=title,
            runtime=runtime,
            version="1.0.0",
            updated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            trigger=trigger,
            anti_trigger=anti_trigger,
            verified=True,
        )
        saved = self.store.save_skill(
            branch=branch,
            filename=f"{skill_id}.md",
            meta=meta,
            instructions=instructions,
            tests=embedded_tests,
        )
        return DistillOutcome(
            success=True,
            skill=saved,
            tokens=resp.total_tokens,
            elapsed_s=resp.elapsed_s,
            reason=f"Distilled & verified ({saved.body_tokens} est. tokens, {len(saved.tests)} tests)",
        )

    def heal_skill(
        self,
        skill: SkillDocument,
        failure_reason: str,
        max_repair_attempts: int = 3,
    ) -> DistillOutcome:
        """Auto-heal a rotted skill: re-fetch docs, repair failing regression tests, rewrite & bump version."""
        total_tokens = 0
        total_elapsed = 0.0

        # 1. Re-fetch authoritative local docs
        doc_chunks = self.docs.lookup(skill.meta.runtime, f"{skill.meta.title} {skill.meta.trigger}")
        doc_text = self.docs.format_docs(doc_chunks)

        # 2. Repair every failing embedded regression test in the sandbox
        healed_tests: list[dict[str, Any]] = []
        repair_notes: list[str] = [f"Detected rot: {failure_reason}"]
        repaired_code_sample = ""

        for idx, t in enumerate(skill.tests):
            rt = t.get("runtime", skill.meta.runtime)
            code = t.get("code", "")
            check = self.verifier.verify_case(rt, code, t)
            if check.passed:
                healed_tests.append(t)
                if not repaired_code_sample:
                    repaired_code_sample = code
                continue

            # Test failed -> ask local model to fix it using fresh docs + error trace
            fixed = False
            last_err = check.detail
            last_code = code
            task_desc = t.get("prompt") or f"Fix the {rt} code for test '{t.get('name', idx+1)}'"
            temp_schedule = [0.0, 0.25, 0.4, 0.55]
            for attempt in range(1, max_repair_attempts + 1):
                temp = temp_schedule[min(attempt - 1, len(temp_schedule) - 1)]
                prompt = (
                    f"Reference Documentation for {rt}:\n{doc_text[:3400]}\n\n"
                    f"Task:\n{task_desc}\n\n"
                    f"Previous broken code:\n```{rt}\n{last_code}\n```\n\n"
                    f"Execution failure:\n{last_err}\n\n"
                    f"Expected output constraint: { {k: v for k, v in t.items() if k.startswith('expected_') or k == 'stdin'} }\n\n"
                    f"Fix the exact bug against the Reference Documentation. "
                    f"Output ONLY the corrected code inside a single ```{rt} ... ``` fenced code block with NO prose."
                )
                resp = self.llm.chat(
                    messages=[
                        {"role": "system", "content": HEAL_CODE_SYSTEM},
                        {"role": "user", "content": prompt},
                    ],
                    num_predict=600,
                    temperature=temp,
                )
                total_tokens += resp.total_tokens
                total_elapsed += resp.elapsed_s
                cand = extract_code_block(resp.content)
                res = self.verifier.verify_case(rt, cand, t)
                if res.passed:
                    new_t = dict(t)
                    new_t["code"] = cand
                    healed_tests.append(new_t)
                    repaired_code_sample = cand
                    repair_notes.append(f"Healed test '{t.get('name', idx+1)}' on attempt {attempt} (was: {check.detail[:120]})")
                    fixed = True
                    break
                last_code = cand
                last_err = res.detail

            if not fixed:
                return DistillOutcome(
                    False,
                    None,
                    total_tokens,
                    round(total_elapsed, 3),
                    f"Failed to heal regression test {t.get('name', idx+1)}: {last_err}",
                )

        # 3. Re-distill clean skill instructions from fresh docs + healed working code
        regen_msg = (
            f"The previous skill file for `{skill.meta.runtime}` ({skill.meta.title}) suffered from SKILL ROT.\n"
            f"Rot diagnosis: {failure_reason}\n\n"
            f"Authoritative Reference Documentation:\n{doc_text[:3600]}\n\n"
            f"Verified Working Code:\n```\n{repaired_code_sample}\n```\n\n"
            f"Repair Notes:\n" + "\n".join(f"- {n}" for n in repair_notes) + "\n\n"
            "Write a clean, corrected, compact Markdown skill guide (220-360 words) that replaces the rotted instructions "
            "and explicitly warns against the bug that caused the rot."
        )
        resp = self.llm.chat(
            messages=[
                {"role": "system", "content": DISTILL_SYSTEM},
                {"role": "user", "content": regen_msg},
            ],
            num_predict=650,
        )
        total_tokens += resp.total_tokens
        total_elapsed += resp.elapsed_s
        new_instructions = re.sub(r"<think>.*?</think>", "", resp.content, flags=re.DOTALL).strip()
        new_instructions = re.sub(r"^---\n.*?\n---\n?", "", new_instructions, flags=re.DOTALL).strip()
        if repaired_code_sample.strip():
            new_instructions = (
                f"{new_instructions}\n\n"
                f"## Verified Working Example ({skill.meta.runtime})\n"
                f"```{skill.meta.runtime}\n{repaired_code_sample.strip()}\n```"
            )

        # Security lint gate
        lint_rep = lint_skill_text(new_instructions, path_label=skill.rel_path)
        if not lint_rep.passed:
            errs = "; ".join(f.message for f in lint_rep.findings if f.severity == "error")
            return DistillOutcome(
                False,
                None,
                total_tokens,
                round(total_elapsed, 3),
                f"Healed skill blocked by security linter: {errs}",
            )

        # Save patched skill with bumped version
        branch = str(skill.path.parent.relative_to(self.store.root_dir))
        if branch == ".":
            branch = ""
        new_version = bump_patch_version(skill.meta.version)
        new_meta = SkillMetadata(
            id=skill.meta.id,
            title=skill.meta.title,
            runtime=skill.meta.runtime,
            version=new_version,
            updated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            trigger=skill.meta.trigger,
            anti_trigger=skill.meta.anti_trigger,
            verified=True,
            extra={"healed_from": skill.meta.version},
        )
        saved = self.store.save_skill(
            branch=branch,
            filename=skill.path.name,
            meta=new_meta,
            instructions=new_instructions,
            tests=healed_tests,
        )
        # Final verification of saved skill file
        final_rep = self.verifier.verify_skill_document(saved)
        if not final_rep.passed:
            return DistillOutcome(
                False,
                None,
                total_tokens,
                round(total_elapsed, 3),
                f"Post-heal verification failed: {final_rep.failures}",
            )

        return DistillOutcome(
            success=True,
            skill=saved,
            tokens=total_tokens,
            elapsed_s=round(total_elapsed, 3),
            reason=f"Auto-healed {skill.rel_path}: v{skill.meta.version} -> v{new_version} ({saved.body_tokens} est. tok)",
        )
