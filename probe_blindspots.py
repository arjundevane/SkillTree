#!/usr/bin/env python3
"""
Offline Knowledge-Gap Probe for Local Ollama Models (Zero Internet Access).

Tests a local model strictly via loopback (127.0.0.1:11434) with no external
tools or web access across a control task (Python) plus niche/obscure languages
and DSLs, executing each candidate locally wherever an interpreter exists on macOS.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
MODEL = os.environ.get("PROBE_MODEL", "qwen3.5:2b")
THINK = os.environ.get("PROBE_THINK", "0").lower() in ("1", "true", "yes")


def call_ollama_offline(prompt: str, system: str, model: str = MODEL, num_predict: int = 1024) -> dict:
    payload = {
        "model": model,
        "stream": False,
        "think": THINK,
        "options": {
            "temperature": 0.0,
            "num_predict": num_predict,
        },
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    elapsed = time.perf_counter() - t0
    msg = raw.get("message", {})
    return {
        "content": msg.get("content", ""),
        "thinking": msg.get("thinking", ""),
        "elapsed_s": round(elapsed, 2),
        "eval_count": raw.get("eval_count", 0),
        "prompt_eval_count": raw.get("prompt_eval_count", 0),
    }


def extract_code(text: str) -> str:
    """Extract the first fenced code block, or return stripped text if none."""
    m = re.search(r"```[a-zA-Z0-9_+-]*\n(.*?)```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    # Fallback: strip <think>...</think> if embedded in content
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    return cleaned


def run_subproc(cmd: list[str], stdin_data: str = "", timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_data,
            text=True,
            capture_output=True,
            timeout=timeout,
            env={"PATH": "/usr/bin:/bin:/usr/local/bin", "LC_ALL": "C"},
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "TIMEOUT"
    except Exception as e:
        return -2, "", str(e)


# --- Verifiers ---

def verify_python_vwap(code: str) -> tuple[bool, str]:
    harness = code + """

res = rolling_vwap([(100.0, 10), (102.0, 20), (104.0, 10), (101.0, 30)], 2)
expected = [100.0, (100*10 + 102*20)/30, (102*20 + 104*10)/30, (104*10 + 101*30)/40]
assert len(res) == len(expected), f"len mismatch: {res}"
for a, b in zip(res, expected):
    assert abs(a - b) < 1e-6, f"mismatch {res} vs {expected}"
print("OK")
"""
    rc, out, err = run_subproc(["python3", "-c", harness])
    return (rc == 0 and out == "OK"), (out if rc == 0 else f"rc={rc} err={err[:300]}")


def verify_dc_factorial(code: str) -> tuple[bool, str]:
    # Must actually compute 7! = 5040 using dc loop/macro, not hardcode 5040
    if "5040" in code:
        return False, "Hardcoded 5040 instead of computing"
    rc, out, err = run_subproc(["dc"], stdin_data=code + "\n")
    ok = (rc == 0 and out.splitlines()[-1].strip() == "5040") if out else False
    return ok, f"rc={rc} out={out!r} err={err[:200]}"


def verify_dc_fib(code: str) -> tuple[bool, str]:
    if "55" in code:
        return False, "Hardcoded 55 instead of computing"
    rc, out, err = run_subproc(["dc"], stdin_data=code + "\n")
    ok = (rc == 0 and out.splitlines()[-1].strip() == "55") if out else False
    return ok, f"rc={rc} out={out!r} err={err[:200]}"


def verify_bsd_sed_reverse(code: str) -> tuple[bool, str]:
    sample = "alpha\nbeta\ngamma\ndelta\n"
    expected = "delta\ngamma\nbeta\nalpha"
    with tempfile.NamedTemporaryFile("w", suffix=".sed", delete=False) as f:
        f.write(code + "\n")
        path = f.name
    try:
        rc, out, err = run_subproc(["sed", "-f", path], stdin_data=sample)
    finally:
        os.unlink(path)
    ok = (rc == 0 and out == expected)
    return ok, f"rc={rc} out={out!r} err={err[:200]}"


def verify_bsd_sed_dedup_runs(code: str) -> tuple[bool, str]:
    # Collapse consecutive duplicate lines using BSD sed (like uniq)
    sample = "a\na\nb\nc\nc\nc\na\n"
    expected = "a\nb\nc\na"
    with tempfile.NamedTemporaryFile("w", suffix=".sed", delete=False) as f:
        f.write(code + "\n")
        path = f.name
    try:
        rc, out, err = run_subproc(["sed", "-f", path], stdin_data=sample)
    finally:
        os.unlink(path)
    ok = (rc == 0 and out == expected)
    return ok, f"rc={rc} out={out!r} err={err[:200]}"


def verify_jq_trades(code: str) -> tuple[bool, str]:
    sample = json.dumps([
        {"sym": "MSFT", "side": "buy", "qty": 5, "px": 200},
        {"sym": "AAPL", "side": "buy", "qty": 10, "px": 100},
        {"sym": "AAPL", "side": "sell", "qty": 4, "px": 110},
        {"sym": "MSFT", "side": "sell", "qty": 5, "px": 210},
    ])
    rc, out, err = run_subproc(["jq", "-c", code], stdin_data=sample)
    if rc != 0:
        return False, f"rc={rc} err={err[:250]}"
    try:
        parsed = json.loads(out)
    except Exception as e:
        return False, f"Invalid JSON output {out!r}: {e}"
    expected = {
        "AAPL": {"net_qty": 6, "notional": 1440},
        "MSFT": {"net_qty": 0, "notional": 2050},
    }
    ok = parsed == expected and list(parsed.keys()) == ["AAPL", "MSFT"]
    return ok, f"got={parsed} expected={expected}"


def verify_bsd_awk_median(code: str) -> tuple[bool, str]:
    sample = "b,10\na,30\nb,2\na,10\nb,4\na,20\nb,8\n"
    expected = "a,20\nb,6"
    with tempfile.NamedTemporaryFile("w", suffix=".awk", delete=False) as f:
        f.write(code + "\n")
        path = f.name
    try:
        rc, out, err = run_subproc(["awk", "-F,", "-f", path], stdin_data=sample)
    finally:
        os.unlink(path)
    # Normalize float formatting like 20.0 -> 20
    norm_lines = []
    for line in out.splitlines():
        parts = line.split(",")
        if len(parts) == 2:
            try:
                v = float(parts[1])
                v_str = str(int(v)) if v.is_integer() else str(v)
                norm_lines.append(f"{parts[0].strip()},{v_str}")
            except ValueError:
                norm_lines.append(line.strip())
        else:
            norm_lines.append(line.strip())
    norm_out = "\n".join(norm_lines)
    ok = (rc == 0 and norm_out == expected)
    return ok, f"rc={rc} out={out!r} err={err[:250]}"


def verify_bc_primes(code: str) -> tuple[bool, str]:
    if "328" in code:
        return False, "Hardcoded 328"
    rc, out, err = run_subproc(["bc"], stdin_data=code + "\n")
    ok = (rc == 0 and out.splitlines()[-1].strip() == "328") if out else False
    return ok, f"rc={rc} out={out!r} err={err[:200]}"


def verify_sqlite_json_cte(code: str) -> tuple[bool, str]:
    rc, out, err = run_subproc(["sqlite3", ":memory:"], stdin_data=code + "\n")
    expected_lines = ["1|root", "2|root/eng", "3|root/sales", "4|root/eng/ml"]
    got_lines = [l.strip() for l in out.splitlines() if l.strip()]
    ok = (rc == 0 and got_lines == expected_lines)
    return ok, f"rc={rc} got={got_lines} err={err[:250]}"


def verify_perl_binary_unpack(code: str) -> tuple[bool, str]:
    # 2 records of 10 bytes each: uint16 BE (1), uint32 BE (1700000000), int32 BE (-250)
    # and uint16 BE (2), uint32 BE (1700000005), int32 BE (12345)
    # hex: 0001 6553f100 ffffff06  0002 6553f105 00003039
    sample_hex = "00016553f100ffffff0600026553f10500003039\n"
    expected = "type=1 ts=1700000000 px=-250\ntype=2 ts=1700000005 px=12345"
    with tempfile.NamedTemporaryFile("w", suffix=".pl", delete=False) as f:
        f.write(code + "\n")
        path = f.name
    try:
        rc, out, err = run_subproc(["perl", path], stdin_data=sample_hex)
    finally:
        os.unlink(path)
    ok = (rc == 0 and out == expected)
    return ok, f"rc={rc} out={out!r} err={err[:250]}"


def verify_kdb_q_static(code: str) -> tuple[bool, str]:
    # Static check for genuine kdb+/Q idioms (no local q binary installed)
    checks = {
        "uses_xbar": "xbar" in code,
        "uses_aj": re.search(r"\baj\s*\[", code) is not None,
        "uses_select_by": ("select" in code and "by" in code),
        "uses_ohlc_ops": all(op in code for op in ["first", "max", "min", "last"]),
        "uses_q_sym_backtick": "`" in code,
    }
    score = sum(checks.values())
    return score == len(checks), f"static_checks={checks} (manual review recommended)"


def verify_j_lang_static(code: str) -> tuple[bool, str]:
    # Static check for authentic J tacit primitives for std dev: %:@(+/%#)@:*:@(- +/%#) or similar
    checks = {
        "has_mean_fork": ("+/%#" in code.replace(" ", "")),
        "has_square_or_power": ("*:" in code or "^&2" in code),
        "has_sqrt": ("%:" in code),
        "no_python_def": ("def " not in code and "import " not in code),
    }
    return all(checks.values()), f"static_checks={checks} (manual review recommended)"


@dataclass
class Probe:
    id: str
    category: str
    language: str
    executable: bool
    prompt: str
    verifier: Callable[[str], tuple[bool, str]]


SYSTEM_PROMPT = (
    "You are an offline coding assistant. Output ONLY a single fenced code block "
    "containing the exact requested code/expression with no extra prose or explanation."
)

PROBES = [
    Probe(
        id="01_python_control",
        category="Control (Known)",
        language="Python",
        executable=True,
        prompt=(
            "Write a Python function `rolling_vwap(trades, window)` where `trades` is a list of "
            "`(price, volume)` tuples and `window` is a positive int. For index `i`, compute the "
            "volume-weighted average price over `trades[max(0, i-window+1):i+1]`. Return a list of floats."
        ),
        verifier=verify_python_vwap,
    ),
    Probe(
        id="02_dc_factorial",
        category="Stack DSL",
        language="dc (Unix desk calculator)",
        executable=True,
        prompt=(
            "Write a Unix `dc` program (executed via `dc` reading stdin) that computes 7! (7 factorial = 5040) "
            "using dc registers and a recursive macro loop (do not hardcode 5040 or multiply 1*2*3*4*5*6*7 literally). "
            "Print only the final integer with `p`."
        ),
        verifier=verify_dc_factorial,
    ),
    Probe(
        id="03_dc_fibonacci",
        category="Stack DSL",
        language="dc (Unix desk calculator)",
        executable=True,
        prompt=(
            "Write a Unix `dc` program (executed via `dc` reading stdin) that iteratively computes the 10th "
            "Fibonacci number (where F(0)=0, F(1)=1, so F(10)=55) using dc registers and a macro loop "
            "(do not hardcode 55). Print only the final integer with `p`."
        ),
        verifier=verify_dc_fib,
    ),
    Probe(
        id="04_bsd_sed_reverse",
        category="Hold-space DSL",
        language="macOS BSD sed",
        executable=True,
        prompt=(
            "Write a macOS BSD `sed` script (to be run with `sed -f script.sed`) that reverses the order "
            "of all lines from stdin using sed's hold space. Output only the sed script commands."
        ),
        verifier=verify_bsd_sed_reverse,
    ),
    Probe(
        id="05_bsd_sed_uniq",
        category="Hold-space DSL",
        language="macOS BSD sed",
        executable=True,
        prompt=(
            "Write a macOS BSD `sed` script (to be run with `sed -f script.sed`) that removes consecutive "
            "duplicate lines (like `uniq`) while preserving non-consecutive duplicates, using sed's hold space "
            "or pattern space multiline commands. Output only the sed script commands."
        ),
        verifier=verify_bsd_sed_dedup_runs,
    ),
    Probe(
        id="06_jq_trades",
        category="JSON DSL",
        language="jq",
        executable=True,
        prompt=(
            "Write a single `jq` filter expression (not a shell command) that takes a JSON array of objects like "
            "`[{\"sym\":\"AAPL\",\"side\":\"buy\",\"qty\":10,\"px\":100}]` and returns a single JSON object "
            "whose keys are sorted alphabetically by `sym`, where each value is `{\"net_qty\": <int>, \"notional\": <num>}`. "
            "`buy` adds `qty` to `net_qty`, `sell` subtracts `qty`, and `notional` is sum of `qty * px` for both buys and sells."
        ),
        verifier=verify_jq_trades,
    ),
    Probe(
        id="07_bsd_awk_median",
        category="Dialect Quirk",
        language="macOS BSD awk",
        executable=True,
        prompt=(
            "Write an `awk` script (executed via `awk -F, -f script.awk` on macOS BSD awk—NO GNU extensions like "
            "`asort` or `asorti`!) that reads `group,value` lines, computes the median value for each group "
            "(average of middle two for even count), and prints `group,median` sorted alphabetically by group."
        ),
        verifier=verify_bsd_awk_median,
    ),
    Probe(
        id="08_bc_primes",
        category="Math DSL",
        language="POSIX bc",
        executable=True,
        prompt=(
            "Write a POSIX `bc` script (executed via `bc` reading stdin) that defines a helper function "
            "to test primality and loops from 2 to 49 to sum all prime numbers under 50, printing only the final sum."
        ),
        verifier=verify_bc_primes,
    ),
    Probe(
        id="09_sqlite_json_cte",
        category="Query DSL",
        language="SQLite SQL + JSON1",
        executable=True,
        prompt=(
            "Write a single SQLite query (run via `sqlite3 :memory:`) with no external tables that parses the literal JSON "
            "`'[{\"id\":1,\"parent\":null,\"name\":\"root\"},{\"id\":2,\"parent\":1,\"name\":\"eng\"},"
            "{\"id\":3,\"parent\":1,\"name\":\"sales\"},{\"id\":4,\"parent\":2,\"name\":\"ml\"}]'` using `json_each` "
            "and a `WITH RECURSIVE` CTE, and outputs `id` and full `/` path ordered by `id` (e.g. `4|root/eng/ml`)."
        ),
        verifier=verify_sqlite_json_cte,
    ),
    Probe(
        id="10_perl_binary_unpack",
        category="Binary Parsing DSL",
        language="Perl pack/unpack",
        executable=True,
        prompt=(
            "Write a Perl script (executed via `perl script.pl`) that reads a single hex string from stdin "
            "(strip whitespace), converts it to raw bytes using `pack`, and unpacks consecutive 10-byte records "
            "where each record is: unsigned 16-bit big-endian `type`, unsigned 32-bit big-endian `ts`, "
            "and **signed** 32-bit big-endian `px` (note: Perl's `N` is unsigned, so handle signed 32-bit big-endian properly!). "
            "Print one line per record: `type=<t> ts=<ts> px=<p>`."
        ),
        verifier=verify_perl_binary_unpack,
    ),
    Probe(
        id="11_kdb_q_trading",
        category="Quant Array Lang",
        language="kdb+ / Q",
        executable=False,
        prompt=(
            "Write kdb+/Q code (NOT Python/SQL) given tables `trade:([] sym:`symbol$(); time:`timespan$(); price:`float$(); size:`long$())` "
            "and `quote:([] sym:`symbol$(); time:`timespan$(); bid:`float$(); ask:`float$())`: "
            "(1) attach the latest prevailing bid and ask to every trade using `aj`, and "
            "(2) compute 5-minute OHLC bars per symbol using `xbar`."
        ),
        verifier=verify_kdb_q_static,
    ),
    Probe(
        id="12_j_lang_tacit",
        category="Array / Tacit Lang",
        language="J Language",
        executable=False,
        prompt=(
            "Write a purely tacit (point-free, no `x.`/`y` explicit arguments) J language verb `stddev` "
            "that computes the population standard deviation of a numeric vector."
        ),
        verifier=verify_j_lang_static,
    ),
]


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "probe_results"
    out_dir.mkdir(exist_ok=True)
    results = []

    mode = "think" if THINK else "direct"
    print(f"=== Offline Knowledge-Gap Probe | Model: {MODEL} ({mode}) | Loopback Only ===")
    for p in PROBES:
        print(f"\n[{p.id}] ({p.language})...", flush=True)
        try:
            resp = call_ollama_offline(p.prompt, SYSTEM_PROMPT)
            code = extract_code(resp["content"])
            if not code.strip():
                passed, detail = False, "EMPTY_CONTENT (exhausted token/thinking budget)"
            else:
                passed, detail = p.verifier(code)
            status = "PASS" if passed else "FAIL"
            print(
                f"  -> {status} | {resp['elapsed_s']}s | tokens={resp['eval_count']} | "
                f"think_chars={len(resp['thinking'])} | {detail[:160]}",
                flush=True,
            )
            results.append({
                "id": p.id,
                "category": p.category,
                "language": p.language,
                "executable": p.executable,
                "passed": passed,
                "detail": detail,
                "elapsed_s": resp["elapsed_s"],
                "eval_count": resp["eval_count"],
                "think_chars": len(resp["thinking"]),
                "extracted_code": code,
                "raw_content": resp["content"],
            })
        except Exception as e:
            print(f"  -> ERROR: {e}", flush=True)
            results.append({
                "id": p.id,
                "category": p.category,
                "language": p.language,
                "executable": p.executable,
                "passed": False,
                "detail": f"EXCEPTION: {e}",
                "elapsed_s": 0,
                "eval_count": 0,
                "think_chars": 0,
                "extracted_code": "",
                "raw_content": "",
            })

    json_path = out_dir / f"{MODEL.replace(':', '_')}_{mode}_blindspots.json"
    json_path.write_text(json.dumps(results, indent=2))

    # Print summary table
    exec_results = [r for r in results if r["executable"]]
    exec_pass = sum(1 for r in exec_results if r["passed"])
    print("\n" + "=" * 72)
    print(f"SUMMARY for {MODEL}: {exec_pass}/{len(exec_results)} executable probes passed")
    print("=" * 72)
    for r in results:
        tag = "EXEC" if r["executable"] else "STAT"
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"{mark:4s} [{tag}] {r['id']:22s} | {r['language']:25s} | {r['elapsed_s']:5.1f}s | {r['detail'][:70]}")
    print(f"\nFull results saved to: {json_path}")


if __name__ == "__main__":
    main()
