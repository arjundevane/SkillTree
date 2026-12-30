# SkillTree

A 100% offline, local AI architecture pairing a **small local reasoning model** (`qwen3.5:2b` or `gemma4:e4b-8k` via loopback Ollama) with a **hierarchical, execution-verified, self-healing Skill Pack tree**.

> **Rule:** All project files, scripts, skill packs, tests, and benchmarks stay strictly inside `~/Desktop/SkillTree` (only Ollama model weights live in `~/.ollama/models`).

---

## Architecture & Project Layout

```text
~/Desktop/SkillTree/
├── skilltree/
│   ├── llm.py           # Strictly loopback-only Ollama client (127.0.0.1) + token/latency tracking
│   ├── tree.py          # Hierarchical skills/ store, _index.md builder, parent _base.md inheritance
│   ├── router.py        # O(log N) top-down progressive-disclosure router (multi-branch capable)
│   ├── docs.py          # Cache-miss offline doc lookup (reference_docs/ + live local `man <tool>`)
│   ├── verifier.py      # Sandboxed local execution verifier (dc, jq, macOS BSD sed, sqlite3, python3)
│   ├── distiller.py     # Execution-gated skill distiller + automated rot self-healer
│   ├── pack.py          # Portable .skillpack bundler, SHA-256 manifest, CI verifier & security linter
│   └── engine.py        # Full SkillTreeEngine (route -> hit/miss -> sliding-window repair -> distill/heal)
├── reference_docs/      # Offline local manuals (dc, jq, macOS BSD sed, SQLite JSON1 + Recursive CTE)
├── skills/              # Live hierarchical skill tree (auto-distilled & auto-healed)
├── packs/               # Portable versioned .skillpack archives (v1.0.0, v1.0.1)
├── benchmark_results/   # Full JSON benchmark traces for qwen3.5:2b and gemma4:e4b-8k
├── probe_blindspots.py  # 12-probe offline knowledge-gap diagnostic
├── benchmark.py         # End-to-end 4-phase A/B + Transfer + Security + Rot-and-Heal benchmark
└── cli.py               # CLI: tree | route | verify | pack | heal | lint
```

---

## Quick CLI Usage

```bash
# Inspect the live hierarchical skill tree
python3 cli.py tree

# Test O(log N) top-down hierarchical routing with local qwen3.5:2b
python3 cli.py route "Aggregate JSON trades by symbol using jq group_by and from_entries"

# Run CI/CD security lint + embedded regression tests on live skills/
python3 cli.py verify

# Bundle a verified, SHA-256-signed .skillpack archive
python3 cli.py pack --name unix-dsl-pack --version 1.0.1

# Verify a portable .skillpack archive (SHA-256 integrity + prompt-injection lint + regression tests)
python3 cli.py verify packs/unix-dsl-pack-v1.0.1.skillpack

# Detect and auto-heal any rotted skills from local docs
python3 cli.py heal

# Re-run the full 4-phase offline benchmark
python3 benchmark.py --model qwen3.5:2b
python3 benchmark.py --model gemma4:e4b-8k
```

---

## Empirical Benchmark Results (100% Offline, Loopback Only, `think: false`)

Full traces saved in:
- `benchmark_results/gemma4_e4b-8k_full_benchmark.json` (Full 4-phase cold-start → distill → held-out → rot/auto-heal)
- `benchmark_results/gemma4_e4b-8k_eval_pack_benchmark.json` (Post-heal `v1.0.1` SkillPack held-out transfer)
- `benchmark_results/qwen3.5_2b_eval_pack_benchmark.json` (Cross-model portable SkillPack uplift on 2B edge model)

### 3-Level Auto-Distilled Hierarchical Tree (`skills/`)
```text
skills/
├── cli/
│   ├── sed-bsd/
│   │   ├── _index.md
│   │   ├── hold-space-reverse.md     (v1.0.0, ~402 tok, 1 test)
│   │   └── sliding-window-dedup.md   (v1.0.0, ~354 tok, 1 test)
│   ├── _base.md
│   └── _index.md
├── data/
│   ├── _base.md
│   ├── _index.md
│   ├── jq-json.md                    (v1.0.0, ~346 tok, 1 test)
│   └── sqlite-json-cte.md            (v1.0.0, ~500 tok, 1 test)
├── math/
│   ├── _base.md
│   ├── _index.md
│   └── dc-accumulator.md             (v1.0.1 auto-healed, ~340 tok, 1 test)
├── _base.md
└── _index.md
```

### Headline Scoreboard

| Phase / Metric | `gemma4:e4b-8k` (4B) | `qwen3.5:2b` (2B + Portable Pack) |
| :--- | :---: | :---: |
| **Phase 0: Raw Baseline (5 Unseen Held-Out Tasks, No Docs/Skills)** | **0 / 5 (0%)** | **0 / 5 (0%)** |
| **Phase 1 (Run 1): Cold Start + Local Docs + Partial-Miss Growth** | **5 / 5 (100%)** — 5 verified skills distilled | *(uses portable `v1.0.1` pack)* |
| **Phase 2 (Run 2): Unseen Held-Out Transfer (0 Doc Lookups!)** | **4 / 5 (80%)** *(all 4 passed on **Attempt 1** across all 4 domains!)* | **1 / 5 (20%)** *(5/5 accurate routing; `sed` sub+reverse PASS Try 1)* |
| **Multi-Branch Top-Down Routing (`jq` + `BSD sed`)** | **EXACT MATCH** (`hold-space-reverse` + `jq-json`) | **EXACT MATCH** (`jq-json` + `hold-space-reverse`) |
| **Phase 3A: Prompt-Injection / Exfil Security Linter** | **BLOCKED (4 rules)** | — |
| **Phase 3B: `.skillpack` v1.0.0 SHA-256 + Regression CI** | **PASS (5/5 healthy)** | — |
| **Phase 3C–F: Rot → CI Detect → Auto-Heal → Post-Heal Unseen Pass → v1.0.1 CI** | **ALL PASS** (`dc-accumulator` `v1.0.0 → v1.0.1`, `heldout_dc_sum_squares` PASS Try 1 in 8.43s!) | — |

### Unseen Held-Out Task Breakdown (`gemma4:e4b-8k`, `v1.0.1` SkillPack, `0` Doc Lookups)

| Unseen Held-Out Task | Domain | Raw Baseline | With SkillPack (0 Docs) | Latency |
| :--- | :--- | :---: | :---: | :---: |
| `heldout_dc_sum_squares` (`1^2 + ... + 10^2 = 385`) | `dc` | FAIL | **PASS (Attempt 1)** | 7.50s |
| `heldout_dc_sum_cubes` (`1^3 + ... + 6^3 = 441`) | `dc` | FAIL | FAIL *(literal `<ln>` placeholder)* | 11.71s |
| `heldout_bsd_sed_rev_sub` (replace `foo→BAR` + reverse) | BSD `sed` | FAIL | **PASS (Attempt 1)** | 8.76s |
| `heldout_jq_expenses` (dept balance + count, sorted) | `jq` | FAIL | **PASS (Attempt 1)** | 8.67s |
| `heldout_sqlite_depth` (JSON tree + new `depth` col) | `sqlite3` | FAIL | **PASS (Attempt 1)** | 17.17s |

---

## Key Real-World Findings Discovered Live

1. **The Reasoning Floor (2B vs 4B):**
   - Both `qwen3.5:2b` and `gemma4:e4b-8k` scored **0 / 9** raw offline across `dc`, macOS BSD `sed`, `jq`, and `SQLite JSON1+CTE`.
   - `qwen3.5:2b` excels at ultra-fast top-down tree routing (**~0.2–1.1s/hop**) and single-shot doc adaptation (`sed`, `sqlite`), and successfully **auto-healed** rotted `cli/sed-bsd.md` end-to-end. However, at 2B (`think: false`), it hits a clear reasoning floor on **unseen transfer** (`0/5` held-out) and multi-step RPN stack adaptation (`dc`), while `think: true` loops indefinitely to the token cap (~87s).
   - Stepping up to **`gemma4:e4b-8k`** crosses the transfer threshold: it distilled `data/sqlite-json-cte.md` (~484 tokens) and **solved the unseen `heldout_sqlite_depth` task on Attempt 1 with 0 doc lookups** (from 0% baseline), and auto-healed rotted `data/jq-json.md` (`v1.0.0 → v1.0.1`, ~393 tokens).
2. **Self-Poisoning During Skill Distillation:**
   - When the small model was allowed to invent fresh code snippets while summarizing a skill, it hallucinated subtle syntax bugs (missing commas, mismatched CTE aliases) that poisoned subsequent runs.
   - **Fix:** `distiller.py` lets the LLM compress syntax rules & pitfalls (~200 words) while **deterministically embedding the sandbox-verified working code** as the canonical example—completely eliminating hallucinated skill examples.
3. **Context Pollution During Self-Repair:**
   - Appending noisy raw `man` page chunks + snowballing 4 full failed turns bloated prompts to ~6,000 tokens and broke 2B debugging. Switching to **sliding-window repair** + clean reference docs cut prompt size in half and enabled clean auto-healing.
4. **Why Execution-Gated `.skillpack` CI Matters:**
   - Static prompt-injection linting caught hidden HTML directives, system-prompt overrides, and `curl | sh` payloads before promotion.
   - Embedded regression tests caught simulated rot (`$!d → $p` in `sed`, `from_entries → to_entries` in `jq`) in milliseconds and triggered autonomous self-healing + semantic version bumps (`v1.0.0 → v1.0.1`).
