"""Hierarchical Skill Tree storage, _index.md progressive disclosure, and _base.md inheritance."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .llm import estimate_tokens


@dataclass
class SkillMetadata:
    id: str
    title: str
    runtime: str
    version: str = "1.0.0"
    updated_at: str = ""
    trigger: str = ""
    anti_trigger: str = ""
    verified: bool = False
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class SkillDocument:
    path: Path
    rel_path: str
    meta: SkillMetadata
    body: str
    tests: list[dict[str, Any]]
    raw_text: str

    @property
    def body_tokens(self) -> int:
        """Token count of instructions excluding embedded regression test JSON."""
        return estimate_tokens(self.instructions_only())

    def instructions_only(self) -> str:
        """Return compact skill content without the embedded test harness block."""
        stripped = re.sub(
            r"\n##\s+Regression Tests.*$",
            "",
            self.body,
            flags=re.DOTALL | re.IGNORECASE,
        ).strip()
        return stripped


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    meta_raw, body = m.group(1), m.group(2)
    meta: dict[str, str] = {}
    for line in meta_raw.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body.strip()


def extract_regression_tests(body: str) -> list[dict[str, Any]]:
    m = re.search(
        r"##\s+Regression Tests.*?```json\n(.*?)```",
        body,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def format_skill_markdown(
    meta: SkillMetadata,
    instructions: str,
    tests: list[dict[str, Any]],
) -> str:
    ts = meta.updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "---",
        f"id: {meta.id}",
        f"title: {meta.title}",
        f"runtime: {meta.runtime}",
        f"version: {meta.version}",
        f"updated_at: {ts}",
        f"trigger: {meta.trigger}",
        f"anti_trigger: {meta.anti_trigger}",
        f"verified: {'true' if meta.verified else 'false'}",
    ]
    for k, v in meta.extra.items():
        lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    lines.append(instructions.strip())
    lines.append("")
    lines.append("## Regression Tests")
    lines.append("```json")
    lines.append(json.dumps(tests, indent=2))
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def bump_patch_version(version: str) -> str:
    parts = version.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    return "1.0.1"


BRANCH_DESCRIPTIONS = {
    "math": "Stack calculators, arbitrary-precision arithmetic, and numeric DSLs (e.g. dc, bc).",
    "cli": "Unix stream editors, text filters, and macOS BSD CLI utilities (e.g. BSD sed, awk).",
    "sed-bsd": "macOS BSD sed scripts (-f script.sed): hold-space reversal vs sliding-window multiline dedup.",
    "data": "Structured JSON transforms, query languages, and embedded SQL/CTE pipelines (e.g. jq, SQLite JSON1).",
}

BRANCH_BASES = {
    "": (
        "# Global SkillTree Rules\n"
        "- Output ONLY a single fenced code block containing executable code for the requested runtime.\n"
        "- Never wrap a DSL in bash unless explicitly asked for a shell script.\n"
        "- Never hardcode expected output literals; compute the result algorithmically.\n"
    ),
    "math": (
        "# Math & Stack DSL Base Rules\n"
        "- Verify stack order and operator precedence before printing.\n"
        "- Print only the final requested answer with no debug traces.\n"
    ),
    "cli": (
        "# macOS BSD CLI Base Rules\n"
        "- Target macOS BSD utilities strictly (no GNU-only extensions).\n"
        "- Put each command/label cleanly on its own line in script files.\n"
    ),
    "data": (
        "# Structured Data & Query Base Rules\n"
        "- Return exact JSON/SQL output schema with deterministic ordering.\n"
        "- Handle empty or null edge cases safely.\n"
    ),
}


class SkillTreeStore:
    """Manages hierarchical skills/ directory, _index.md files, and _base.md inheritance."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir

    def initialize_scaffold(self, clean: bool = False) -> None:
        if clean and self.root_dir.exists():
            import shutil

            shutil.rmtree(self.root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        (self.root_dir / "_base.md").write_text(BRANCH_BASES[""], encoding="utf-8")
        for branch, base_text in BRANCH_BASES.items():
            if not branch:
                continue
            bdir = self.root_dir / branch
            bdir.mkdir(parents=True, exist_ok=True)
            (bdir / "_base.md").write_text(base_text, encoding="utf-8")
        self.rebuild_indexes()

    def parse_skill(self, path: Path) -> SkillDocument:
        raw = path.read_text(encoding="utf-8")
        meta_dict, body = parse_frontmatter(raw)
        known = {"id", "title", "runtime", "version", "updated_at", "trigger", "anti_trigger", "verified"}
        extra = {k: v for k, v in meta_dict.items() if k not in known}
        meta = SkillMetadata(
            id=meta_dict.get("id", path.stem),
            title=meta_dict.get("title", path.stem),
            runtime=meta_dict.get("runtime", "unknown"),
            version=meta_dict.get("version", "1.0.0"),
            updated_at=meta_dict.get("updated_at", ""),
            trigger=meta_dict.get("trigger", ""),
            anti_trigger=meta_dict.get("anti_trigger", ""),
            verified=meta_dict.get("verified", "false").lower() == "true",
            extra=extra,
        )
        rel = str(path.relative_to(self.root_dir))
        tests = extract_regression_tests(body)
        return SkillDocument(
            path=path,
            rel_path=rel,
            meta=meta,
            body=body,
            tests=tests,
            raw_text=raw,
        )

    def list_leaf_skills(self) -> list[SkillDocument]:
        if not self.root_dir.exists():
            return []
        leaves: list[SkillDocument] = []
        for p in sorted(self.root_dir.rglob("*.md")):
            if p.name.startswith("_"):
                continue
            leaves.append(self.parse_skill(p))
        return leaves

    def save_skill(
        self,
        branch: str,
        filename: str,
        meta: SkillMetadata,
        instructions: str,
        tests: list[dict[str, Any]],
    ) -> SkillDocument:
        target_dir = self.root_dir / branch if branch else self.root_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        if not (target_dir / "_base.md").exists() and branch in BRANCH_BASES:
            (target_dir / "_base.md").write_text(BRANCH_BASES[branch], encoding="utf-8")
        if not filename.endswith(".md"):
            filename += ".md"
        path = target_dir / filename
        content = format_skill_markdown(meta, instructions, tests)
        path.write_text(content, encoding="utf-8")
        self.rebuild_indexes()
        return self.parse_skill(path)

    def load_with_inheritance(self, skill: SkillDocument) -> str:
        """Assemble inherited parent _base.md rules + compact leaf skill instructions."""
        parts: list[str] = []
        cur = self.root_dir
        rel_parts = Path(skill.rel_path).parts[:-1]
        # Root _base.md
        root_base = cur / "_base.md"
        if root_base.exists():
            parts.append(root_base.read_text(encoding="utf-8").strip())
        # Intermediate branch _base.md files
        for part in rel_parts:
            cur = cur / part
            bfile = cur / "_base.md"
            if bfile.exists():
                parts.append(bfile.read_text(encoding="utf-8").strip())
        # Leaf skill instructions (without raw JSON regression tests)
        parts.append(
            f"# Active Skill: {skill.meta.title} (v{skill.meta.version}, runtime={skill.meta.runtime})\n"
            f"{skill.instructions_only()}"
        )
        return "\n\n".join(parts)

    def list_index_entries(self, directory: Path) -> list[dict[str, str]]:
        """List immediate child branches and leaf skills inside a directory."""
        entries: list[dict[str, str]] = []
        if not directory.exists():
            return entries
        for child in sorted(directory.iterdir()):
            if child.name.startswith(".") or child.name.startswith("_"):
                continue
            if child.is_dir():
                leaf_count = sum(
                    1 for p in child.rglob("*.md") if not p.name.startswith("_")
                )
                desc = BRANCH_DESCRIPTIONS.get(
                    child.name, f"Skill branch '{child.name}'."
                )
                # Also include leaf titles so router knows what's currently populated
                leaf_names = [
                    p.stem for p in sorted(child.rglob("*.md")) if not p.name.startswith("_")
                ]
                populated = f" [skills: {', '.join(leaf_names)}]" if leaf_names else " [empty]"
                entries.append(
                    {
                        "name": child.name,
                        "kind": "branch",
                        "summary": f"{desc}{populated}",
                        "leaf_count": str(leaf_count),
                    }
                )
            elif child.suffix == ".md":
                doc = self.parse_skill(child)
                summary = doc.meta.trigger or doc.meta.title
                if doc.meta.anti_trigger:
                    summary += f" (NOT for: {doc.meta.anti_trigger})"
                entries.append(
                    {
                        "name": child.name,
                        "kind": "skill",
                        "runtime": doc.meta.runtime,
                        "summary": summary,
                    }
                )
        return entries

    def rebuild_indexes(self) -> None:
        """Regenerate _index.md at root and every branch directory."""
        if not self.root_dir.exists():
            return
        dirs = [self.root_dir] + sorted(
            p for p in self.root_dir.rglob("*") if p.is_dir() and not p.name.startswith(".")
        )
        for d in dirs:
            entries = self.list_index_entries(d)
            rel = "." if d == self.root_dir else str(d.relative_to(self.root_dir))
            lines = [f"# SkillTree Index: `{rel}`", ""]
            if not entries:
                lines.append("_(No skills installed in this branch yet.)_")
            else:
                for e in entries:
                    tag = "BRANCH" if e["kind"] == "branch" else f"SKILL:{e.get('runtime', '')}"
                    lines.append(f"- `{e['name']}` [{tag}] — {e['summary']}")
            lines.append("")
            (d / "_index.md").write_text("\n".join(lines), encoding="utf-8")

    def render_ascii_tree(self) -> str:
        lines = [f"{self.root_dir.name}/"]

        def walk(d: Path, prefix: str) -> None:
            children = sorted(
                [c for c in d.iterdir() if not c.name.startswith(".")],
                key=lambda p: (not p.is_dir(), p.name),
            )
            for idx, c in enumerate(children):
                is_last = idx == len(children) - 1
                branch_ch = "└── " if is_last else "├── "
                next_prefix = prefix + ("    " if is_last else "│   ")
                if c.is_dir():
                    lines.append(f"{prefix}{branch_ch}{c.name}/")
                    walk(c, next_prefix)
                else:
                    suffix = ""
                    if not c.name.startswith("_") and c.suffix == ".md":
                        doc = self.parse_skill(c)
                        suffix = f"  (v{doc.meta.version}, ~{doc.body_tokens} tok, {len(doc.tests)} tests)"
                    lines.append(f"{prefix}{branch_ch}{c.name}{suffix}")

        if self.root_dir.exists():
            walk(self.root_dir, "")
        return "\n".join(lines)
