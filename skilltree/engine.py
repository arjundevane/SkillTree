"""High-level SkillTree Engine: Top-Down Route -> Cache Hit/Miss -> Sandbox Verify -> Distill/Heal."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .distiller import SkillDistiller
from .docs import LocalDocRetriever
from .llm import LocalOllamaClient, extract_code_block
from .router import HierarchicalRouter, RouteResult
from .tree import SkillDocument, SkillTreeStore
from .verifier import ExecutionResult, SandboxVerifier

SOLVE_SYSTEM = (
    "You are an offline coding assistant powered by SkillTree. "
    "Follow the provided Skill or Documentation rules strictly. "
    "Output ONLY a single fenced code block containing the exact requested code with no extra prose."
)


@dataclass
class TaskSpec:
    id: str
    runtime: str
    branch: str
    skill_id: str
    skill_title: str
    trigger: str
    anti_trigger: str
    prompt: str
    cases: list[dict[str, Any]]


@dataclass
class SolveTrace:
    task_id: str
    runtime: str
    passed: bool
    mode: str  # "baseline", "cache_hit", "cache_miss_distill", "cache_hit_healed"
    cache_hit: bool
    routed_skills: list[str]
    routing_hops: int
    nodes_inspected: int
    total_leaves_in_tree: int
    routing_tokens: int
    doc_lookups: int
    doc_tokens: int
    solve_attempts: int
    prompt_tokens: int
    completion_tokens: int
    elapsed_s: float
    skill_distilled: str | None = None
    skill_healed: str | None = None
    final_code: str = ""
    detail: str = ""
    repair_notes: list[str] = field(default_factory=list)


class SkillTreeEngine:
    """Orchestrates the full local SkillTree lifecycle."""

    def __init__(
        self,
        workspace_dir: Path,
        model: str = "qwen3.5:2b",
        think: bool = False,
        skills_dir: Path | None = None,
    ) -> None:
        self.workspace_dir = workspace_dir
        self.skills_dir = skills_dir or (workspace_dir / "skills")
        self.reference_dir = workspace_dir / "reference_docs"
        self.llm = LocalOllamaClient(model=model, think=think)
        self.store = SkillTreeStore(self.skills_dir)
        self.docs = LocalDocRetriever(self.reference_dir)
        self.verifier = SandboxVerifier(workspace_dir)
        self.router = HierarchicalRouter(self.store, self.llm)
        self.distiller = SkillDistiller(self.store, self.llm, self.docs, self.verifier)

    def _attempt_solve(
        self,
        task: TaskSpec,
        context_block: str,
        max_attempts: int = 3,
    ) -> tuple[bool, str, ExecutionResult, int, int, int, list[str]]:
        """Run bounded generate -> execute -> sliding-window self-critique repair loop."""
        prompt_toks = 0
        comp_toks = 0
        repair_notes: list[str] = []
        last_code = ""
        last_res = ExecutionResult(False, -1, "", "", "Not executed")
        temp_schedule = [0.0, 0.25, 0.4, 0.55]

        base_user = (
            (f"{context_block}\n\n" if context_block else "")
            + f"## Task\n{task.prompt}\n\nOutput ONLY a single fenced code block with no comments or prose."
        )

        for attempt in range(1, max_attempts + 1):
            temp = temp_schedule[min(attempt - 1, len(temp_schedule) - 1)]
            # Sliding-window context: keep prompt compact for 2B-4B models
            messages: list[dict[str, str]] = [
                {"role": "system", "content": SOLVE_SYSTEM},
                {"role": "user", "content": base_user},
            ]
            if attempt > 1:
                messages.append({"role": "assistant", "content": f"```{task.runtime}\n{last_code}\n```"})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your code FAILED in `{task.runtime}`:\n"
                            f"{last_res.detail}\n\n"
                            f"Fix the exact error by carefully checking the Reference rules above "
                            f"(initialization values, operators, column/register names, syntax). "
                            f"Output ONLY the corrected code inside a single ```{task.runtime} ... ``` fenced code block "
                            f"with NO explanation or prose."
                        ),
                    }
                )

            resp = self.llm.chat(messages=messages, num_predict=700, temperature=temp)
            prompt_toks += resp.prompt_tokens
            comp_toks += resp.completion_tokens
            code = extract_code_block(resp.content)
            last_code = code

            ver = self.verifier.verify_all_cases(task.runtime, code, task.cases)
            last_res = ver
            if ver.passed:
                return True, code, ver, attempt, prompt_toks, comp_toks, repair_notes

            repair_notes.append(f"Attempt {attempt} failed: {ver.detail[:180]}")

        return False, last_code, last_res, max_attempts, prompt_toks, comp_toks, repair_notes

    def solve_baseline(self, task: TaskSpec) -> SolveTrace:
        """Solve with zero skills and zero doc lookups (pure raw model weights)."""
        t0 = time.perf_counter()
        passed, code, ver, attempts, p_tok, c_tok, notes = self._attempt_solve(
            task, context_block="", max_attempts=1
        )
        return SolveTrace(
            task_id=task.id,
            runtime=task.runtime,
            passed=passed,
            mode="baseline",
            cache_hit=False,
            routed_skills=[],
            routing_hops=0,
            nodes_inspected=0,
            total_leaves_in_tree=0,
            routing_tokens=0,
            doc_lookups=0,
            doc_tokens=0,
            solve_attempts=attempts,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            elapsed_s=round(time.perf_counter() - t0, 2),
            final_code=code,
            detail=ver.detail,
            repair_notes=notes,
        )

    def solve(
        self,
        task: TaskSpec,
        allow_doc_lookup: bool = True,
        auto_distill: bool = True,
        auto_heal: bool = True,
        max_attempts_hit: int = 2,
        max_attempts_miss: int = 3,
    ) -> SolveTrace:
        """Run full SkillTree loop: route -> cache hit/miss -> verify -> distill or heal."""
        t0 = time.perf_counter()
        route_res: RouteResult = self.router.route(task.prompt)

        # Filter routed skills to check if any match the target runtime (or keep all multi-branch)
        routed_docs: list[SkillDocument] = route_res.skills
        routed_paths = [s.rel_path for s in routed_docs]
        doc_lookups = 0
        doc_tokens = 0
        total_p_tok = sum(s.prompt_tokens for s in route_res.steps)
        total_c_tok = sum(s.completion_tokens for s in route_res.steps)

        # --- PATH A: CACHE HIT ---
        if routed_docs:
            inherited_blocks = [self.store.load_with_inheritance(s) for s in routed_docs]
            skill_ctx = "\n\n---\n\n".join(inherited_blocks)
            passed, code, ver, attempts, p_tok, c_tok, notes = self._attempt_solve(
                task, context_block=skill_ctx, max_attempts=max_attempts_hit
            )
            total_p_tok += p_tok
            total_c_tok += c_tok

            if passed:
                return SolveTrace(
                    task_id=task.id,
                    runtime=task.runtime,
                    passed=True,
                    mode="cache_hit",
                    cache_hit=True,
                    routed_skills=routed_paths,
                    routing_hops=len(route_res.steps),
                    nodes_inspected=route_res.nodes_inspected,
                    total_leaves_in_tree=route_res.total_leaves_in_tree,
                    routing_tokens=route_res.total_routing_tokens,
                    doc_lookups=0,
                    doc_tokens=0,
                    solve_attempts=attempts,
                    prompt_tokens=total_p_tok,
                    completion_tokens=total_c_tok,
                    elapsed_s=round(time.perf_counter() - t0, 2),
                    final_code=code,
                    detail=ver.detail,
                    repair_notes=notes,
                )

            # Cache hit failed! If auto_heal + doc lookup enabled, check for skill rot and heal
            if not allow_doc_lookup:
                return SolveTrace(
                    task_id=task.id,
                    runtime=task.runtime,
                    passed=False,
                    mode="cache_hit",
                    cache_hit=True,
                    routed_skills=routed_paths,
                    routing_hops=len(route_res.steps),
                    nodes_inspected=route_res.nodes_inspected,
                    total_leaves_in_tree=route_res.total_leaves_in_tree,
                    routing_tokens=route_res.total_routing_tokens,
                    doc_lookups=0,
                    doc_tokens=0,
                    solve_attempts=attempts,
                    prompt_tokens=total_p_tok,
                    completion_tokens=total_c_tok,
                    elapsed_s=round(time.perf_counter() - t0, 2),
                    final_code=code,
                    detail=ver.detail,
                    repair_notes=notes,
                )

            # Self-healing fallback: fetch docs, solve, and patch rotted skill
            chunks = self.docs.lookup(task.runtime, task.prompt)
            doc_lookups += 1
            doc_tokens += sum(c.tokens for c in chunks)
            doc_ctx = self.docs.format_docs(chunks)
            passed2, code2, ver2, attempts2, p2, c2, notes2 = self._attempt_solve(
                task, context_block=doc_ctx, max_attempts=max_attempts_miss
            )
            total_p_tok += p2
            total_c_tok += c2
            healed_label: str | None = None
            distilled_label: str | None = None
            routed_ids = {s.meta.id for s in routed_docs}
            if passed2 and auto_distill and task.skill_id not in routed_ids:
                # Partial miss (new sub-pattern or new runtime in an existing branch) -> grow new leaf skill!
                enriched_cases = [dict(c, prompt=task.prompt) for c in task.cases]
                distill_out = self.distiller.distill_skill(
                    branch=task.branch,
                    skill_id=task.skill_id,
                    title=task.skill_title,
                    runtime=task.runtime,
                    trigger=task.trigger,
                    anti_trigger=task.anti_trigger,
                    doc_text=doc_ctx,
                    verified_task_prompt=task.prompt,
                    verified_code=code2,
                    regression_cases=enriched_cases,
                    repair_notes=notes + notes2,
                )
                if distill_out.success and distill_out.skill:
                    distilled_label = f"{distill_out.skill.rel_path}@v{distill_out.skill.meta.version}"
                    total_c_tok += distill_out.tokens
            elif passed2 and auto_heal:
                target_skill = routed_docs[0]
                heal_out = self.distiller.heal_skill(
                    target_skill,
                    failure_reason=f"Cache-hit task '{task.id}' failed with skill: {ver.detail}",
                )
                if heal_out.success and heal_out.skill:
                    healed_label = f"{heal_out.skill.rel_path}@v{heal_out.skill.meta.version}"

            return SolveTrace(
                task_id=task.id,
                runtime=task.runtime,
                passed=passed2,
                mode=(
                    "partial_miss_distill"
                    if distilled_label
                    else ("cache_hit_healed" if healed_label else "cache_hit_fallback")
                ),
                cache_hit=True,
                routed_skills=routed_paths,
                routing_hops=len(route_res.steps),
                nodes_inspected=route_res.nodes_inspected,
                total_leaves_in_tree=route_res.total_leaves_in_tree,
                routing_tokens=route_res.total_routing_tokens,
                doc_lookups=doc_lookups,
                doc_tokens=doc_tokens,
                solve_attempts=attempts + attempts2,
                prompt_tokens=total_p_tok,
                completion_tokens=total_c_tok,
                elapsed_s=round(time.perf_counter() - t0, 2),
                skill_distilled=distilled_label,
                skill_healed=healed_label,
                final_code=code2,
                detail=ver2.detail,
                repair_notes=notes + notes2,
            )

        # --- PATH B: CACHE MISS ---
        if not allow_doc_lookup:
            return SolveTrace(
                task_id=task.id,
                runtime=task.runtime,
                passed=False,
                mode="cache_miss_no_docs",
                cache_hit=False,
                routed_skills=[],
                routing_hops=len(route_res.steps),
                nodes_inspected=route_res.nodes_inspected,
                total_leaves_in_tree=route_res.total_leaves_in_tree,
                routing_tokens=route_res.total_routing_tokens,
                doc_lookups=0,
                doc_tokens=0,
                solve_attempts=0,
                prompt_tokens=total_p_tok,
                completion_tokens=total_c_tok,
                elapsed_s=round(time.perf_counter() - t0, 2),
                detail="Cache miss and doc lookup disabled",
            )

        chunks = self.docs.lookup(task.runtime, task.prompt)
        doc_lookups = 1
        doc_tokens = sum(c.tokens for c in chunks)
        doc_ctx = self.docs.format_docs(chunks)

        passed, code, ver, attempts, p_tok, c_tok, notes = self._attempt_solve(
            task, context_block=doc_ctx, max_attempts=max_attempts_miss
        )
        total_p_tok += p_tok
        total_c_tok += c_tok

        distilled_label: str | None = None
        if passed and auto_distill:
            # Attach the task prompt into each regression case so future self-healing knows what the test checks
            enriched_cases = [dict(c, prompt=task.prompt) for c in task.cases]
            distill_out = self.distiller.distill_skill(
                branch=task.branch,
                skill_id=task.skill_id,
                title=task.skill_title,
                runtime=task.runtime,
                trigger=task.trigger,
                anti_trigger=task.anti_trigger,
                doc_text=doc_ctx,
                verified_task_prompt=task.prompt,
                verified_code=code,
                regression_cases=enriched_cases,
                repair_notes=notes,
            )
            if distill_out.success and distill_out.skill:
                distilled_label = f"{distill_out.skill.rel_path}@v{distill_out.skill.meta.version}"
                total_c_tok += distill_out.tokens

        return SolveTrace(
            task_id=task.id,
            runtime=task.runtime,
            passed=passed,
            mode="cache_miss_distill",
            cache_hit=False,
            routed_skills=[],
            routing_hops=len(route_res.steps),
            nodes_inspected=route_res.nodes_inspected,
            total_leaves_in_tree=route_res.total_leaves_in_tree,
            routing_tokens=route_res.total_routing_tokens,
            doc_lookups=doc_lookups,
            doc_tokens=doc_tokens,
            solve_attempts=attempts,
            prompt_tokens=total_p_tok,
            completion_tokens=total_c_tok,
            elapsed_s=round(time.perf_counter() - t0, 2),
            skill_distilled=distilled_label,
            final_code=code,
            detail=ver.detail,
            repair_notes=notes,
        )
