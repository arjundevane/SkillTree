"""O(log N) Top-Down Hierarchical Router powered by local qwen3.5:2b (multi-branch capable)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .llm import LocalOllamaClient
from .tree import SkillDocument, SkillTreeStore


@dataclass
class RouteStep:
    directory: str
    candidates_shown: list[str]
    selected: list[str]
    prompt_tokens: int
    completion_tokens: int
    elapsed_s: float


@dataclass
class RouteResult:
    skills: list[SkillDocument] = field(default_factory=list)
    steps: list[RouteStep] = field(default_factory=list)
    cache_hit: bool = False
    total_leaves_in_tree: int = 0
    nodes_inspected: int = 0

    @property
    def total_routing_tokens(self) -> int:
        return sum(s.prompt_tokens + s.completion_tokens for s in self.steps)

    @property
    def total_routing_elapsed_s(self) -> float:
        return round(sum(s.elapsed_s for s in self.steps), 3)


ROUTER_SYSTEM = (
    "You are a strict hierarchical skill-tree router. "
    "Given a user task and the entries at the current tree level, select EVERY entry name "
    "whose language/tool and task type DIRECTLY match the task. "
    "Check every entry's `[SKILL:<runtime>]` and `(NOT for: ...)` carefully: if a leaf is for a "
    "DIFFERENT language/tool or matches its `(NOT for: ...)` clause, you MUST return []. "
    "If the task combines multiple tools (e.g. jq AND sed), return ALL matching entry names. "
    "Reply ONLY with a valid JSON array of exact entry name strings, e.g. [\"data\"] or [\"cli\", \"data\"] or [\"jq-json.md\"] or []."
)


def _parse_selection(raw: str, valid_names: list[str]) -> list[str]:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    valid_set = set(valid_names)
    # 1. Try JSON array extraction
    m = re.search(r"\[.*?\]", cleaned, re.DOTALL)
    if m:
        try:
            arr = json.loads(m.group(0))
            if isinstance(arr, list):
                out = []
                for item in arr:
                    s = str(item).strip().strip("`")
                    if s in valid_set and s not in out:
                        out.append(s)
                    elif f"{s}.md" in valid_set and f"{s}.md" not in out:
                        out.append(f"{s}.md")
                return out
        except json.JSONDecodeError:
            pass
    # 2. Fallback: exact token mention scan
    found = [name for name in valid_names if re.search(rf"\b{re.escape(name)}\b", cleaned)]
    return found


class HierarchicalRouter:
    """Walks skills/_index.md top-down in O(log N) hops, supporting multi-branch selection."""

    def __init__(self, store: SkillTreeStore, llm: LocalOllamaClient, max_branches: int = 3) -> None:
        self.store = store
        self.llm = llm
        self.max_branches = max_branches

    def route(self, task_prompt: str, max_depth: int = 4) -> RouteResult:
        all_leaves = self.store.list_leaf_skills()
        result = RouteResult(total_leaves_in_tree=len(all_leaves))
        if not all_leaves:
            return result

        selected_skills: list[SkillDocument] = []
        seen_paths: set[Path] = set()

        def walk_dir(directory: Path, depth: int) -> None:
            if depth > max_depth:
                return
            entries = self.store.list_index_entries(directory)
            # Only offer branches that actually contain at least 1 skill, or leaf skills
            actionable = [
                e for e in entries
                if e["kind"] == "skill" or int(e.get("leaf_count", "0")) > 0
            ]
            if not actionable:
                return

            rel_dir = "." if directory == self.store.root_dir else str(
                directory.relative_to(self.store.root_dir)
            )
            index_lines = [f"- `{e['name']}` [{e['kind']}] — {e['summary']}" for e in actionable]
            user_msg = (
                f"Task:\n{task_prompt}\n\n"
                f"Available entries at `{rel_dir}`:\n"
                + "\n".join(index_lines)
                + "\n\nReturn ONLY a JSON array of matching entry names (or [] if none match)."
            )

            resp = self.llm.chat(
                messages=[
                    {"role": "system", "content": ROUTER_SYSTEM},
                    {"role": "user", "content": user_msg},
                ],
                num_predict=64,
            )
            valid_names = [e["name"] for e in actionable]
            chosen = _parse_selection(resp.content, valid_names)[: self.max_branches]

            result.nodes_inspected += len(actionable)
            result.steps.append(
                RouteStep(
                    directory=rel_dir,
                    candidates_shown=valid_names,
                    selected=chosen,
                    prompt_tokens=resp.prompt_tokens,
                    completion_tokens=resp.completion_tokens,
                    elapsed_s=resp.elapsed_s,
                )
            )

            for name in chosen:
                child = directory / name
                if child.is_dir():
                    walk_dir(child, depth + 1)
                elif child.is_file() and child.suffix == ".md":
                    if child not in seen_paths:
                        seen_paths.add(child)
                        selected_skills.append(self.store.parse_skill(child))

        walk_dir(self.store.root_dir, 0)
        result.skills = selected_skills
        result.cache_hit = len(selected_skills) > 0
        return result
