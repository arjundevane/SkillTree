"""Loopback-only Ollama LLM client for local small reasoning models (zero internet)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_MODEL = os.environ.get("SKILLTREE_MODEL", "qwen3.5:2b")


@dataclass
class LLMResponse:
    content: str
    thinking: str
    elapsed_s: float
    prompt_tokens: int
    completion_tokens: int
    model: str

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LocalOllamaClient:
    """Strictly loopback-only client talking to local Ollama (127.0.0.1)."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        url: str = DEFAULT_OLLAMA_URL,
        think: bool = False,
        temperature: float = 0.0,
        timeout: int = 180,
    ) -> None:
        if not (url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")):
            raise ValueError(f"Offline policy violation: non-loopback Ollama URL {url!r}")
        self.model = model
        self.url = url
        self.think = think
        self.temperature = temperature
        self.timeout = timeout
        self.call_count = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_elapsed_s = 0.0

    def chat(
        self,
        messages: list[dict[str, str]],
        num_predict: int = 1024,
        temperature: float | None = None,
        think: bool | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "think": self.think if think is None else think,
            "options": {
                "temperature": self.temperature if temperature is None else temperature,
                "num_predict": num_predict,
            },
            "messages": messages,
        }
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        elapsed = round(time.perf_counter() - t0, 3)

        msg = raw.get("message", {})
        content = msg.get("content", "")
        thinking = msg.get("thinking", "")
        p_tok = int(raw.get("prompt_eval_count", 0))
        c_tok = int(raw.get("eval_count", 0))

        self.call_count += 1
        self.total_prompt_tokens += p_tok
        self.total_completion_tokens += c_tok
        self.total_elapsed_s += elapsed

        return LLMResponse(
            content=content,
            thinking=thinking,
            elapsed_s=elapsed,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            model=self.model,
        )

    def reset_stats(self) -> None:
        self.call_count = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_elapsed_s = 0.0


def extract_code_block(text: str) -> str:
    """Extract the first fenced code block, or stripped text if none."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    m = re.search(r"```[a-zA-Z0-9_+-]*\n(.*?)```", cleaned, re.DOTALL)
    if m:
        return m.group(1).strip()
    # Handle unclosed fence gracefully
    m2 = re.search(r"```[a-zA-Z0-9_+-]*\n(.*)$", cleaned, re.DOTALL)
    if m2:
        return m2.group(1).strip()
    # Strip accidental leading prose labels like "Bug: ..." or "Code:"
    lines = cleaned.splitlines()
    while lines and re.match(r"^(Bug|Fix|Explanation|Note|Code)\s*:", lines[0], re.IGNORECASE):
        lines.pop(0)
    return "\n".join(lines).strip()


def estimate_tokens(text: str) -> int:
    """Fast deterministic token count heuristic (~4 chars/token)."""
    return max(1, (len(text) + 3) // 4)
