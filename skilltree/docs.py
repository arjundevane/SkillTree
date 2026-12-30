"""Cache-miss offline documentation lookup: live `man <tool>` section search + local reference_docs."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .llm import estimate_tokens


@dataclass
class DocChunk:
    source: str
    title: str
    content: str
    tokens: int


class LocalDocRetriever:
    """Fetches local docs ONLY on cache misses or skill rot (zero internet)."""

    TOOL_MAP = {
        "dc": ("dc", "dc_manual.md"),
        "jq": ("jq", "jq_manual.md"),
        "sed": ("sed", "sed_bsd_manual.md"),
        "bsd_sed": ("sed", "sed_bsd_manual.md"),
        "sqlite": ("sqlite3", "sqlite_json_cte.md"),
        "sqlite3": ("sqlite3", "sqlite_json_cte.md"),
    }

    def __init__(self, reference_dir: Path) -> None:
        self.reference_dir = reference_dir
        self._man_cache: dict[str, str] = {}

    def _get_man_text(self, cmd: str) -> str:
        if cmd in self._man_cache:
            return self._man_cache[cmd]
        try:
            proc = subprocess.run(
                f"man {cmd} 2>/dev/null | col -b",
                shell=True,
                text=True,
                capture_output=True,
                timeout=5.0,
            )
            text = proc.stdout if proc.returncode == 0 else ""
        except Exception:
            text = ""
        self._man_cache[cmd] = text
        return text

    def _search_man_sections(self, cmd: str, query: str, max_chars: int = 1600) -> str:
        """Split a local man page into paragraphs and return top keyword-matched excerpts."""
        raw = self._get_man_text(cmd)
        if not raw.strip():
            return ""
        q_terms = {w.lower() for w in re.findall(r"[a-zA-Z0-9_]+", query) if len(w) >= 3}
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if len(p.strip()) > 30]
        scored: list[tuple[int, str]] = []
        for para in paragraphs:
            low = para.lower()
            score = sum(1 for t in q_terms if t in low)
            if score > 0:
                scored.append((score, para))
        scored.sort(key=lambda x: x[0], reverse=True)
        out_parts: list[str] = []
        used = 0
        for _, para in scored[:6]:
            if used + len(para) > max_chars:
                break
            out_parts.append(para)
            used += len(para)
        return "\n\n".join(out_parts)

    def lookup(self, runtime: str, query: str, include_man_excerpts: bool = True) -> list[DocChunk]:
        """Return compact, high-signal local documentation chunks for a cache miss."""
        key = runtime.lower().strip()
        man_cmd, ref_filename = self.TOOL_MAP.get(key, (key, f"{key}_manual.md"))
        chunks: list[DocChunk] = []

        ref_path = self.reference_dir / ref_filename
        if ref_path.exists():
            text = ref_path.read_text(encoding="utf-8").strip()
            chunks.append(
                DocChunk(
                    source=f"reference_docs/{ref_filename}",
                    title=f"{runtime} Reference Manual",
                    content=text,
                    tokens=estimate_tokens(text),
                )
            )
        elif include_man_excerpts:
            # Fallback to live `man <cmd>` keyword search when no curated reference exists
            excerpt = self._search_man_sections(man_cmd, query, max_chars=1800)
            if excerpt:
                chunks.append(
                    DocChunk(
                        source=f"man:{man_cmd}",
                        title=f"Local `man {man_cmd}` matched sections",
                        content=excerpt,
                        tokens=estimate_tokens(excerpt),
                    )
                )

        return chunks

    def format_docs(self, chunks: list[DocChunk]) -> str:
        parts = []
        for ch in chunks:
            parts.append(f"### Source: {ch.source}\n{ch.content}")
        return "\n\n".join(parts)
