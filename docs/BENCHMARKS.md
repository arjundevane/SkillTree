# Offline Benchmark Report

Every number reported in this repository comes from reproducible, **100% offline** runs on local hardware—no internet access, no cloud APIs, and no fine-tuning or weight updates.

---

## Test Environment

| Component | Specification |
| :--- | :--- |
| **Hardware** | Apple M1, 16 GB unified memory, macOS |
| **Local Runtime** | Ollama via loopback only (`http://127.0.0.1:11434/api/chat`) |
| **Models Tested** | `gemma4:e4b-8k` (~6.6 GB, 4B effective) and `qwen3.5:2b` (~3.1 GB, 2B) |
| **Decoding Mode** | `think: false` *(note: with `think: true`, `qwen3.5:2b` exhausted 1,800–2,500 thinking tokens without emitting code, even with docs in context)* |
| **Local Verifiers** | `/usr/bin/dc` (7.0.3), `/usr/bin/jq` (1.7.1), macOS BSD `/usr/bin/sed`, `/usr/bin/sqlite3` (3.54.0) |

---

## Step 0: Finding Genuine Blind Spots (`probe_blindspots.py`)

Before building SkillTree, we ran a 12-probe offline diagnostic against `qwen3.5:2b` to verify which languages it genuinely did **not** know (avoiding standard Python where pretrained models coast on memorization):

* **Control (`01_python_control`, rolling VWAP):** **PASS** (10.6s) — confirms core coding logic works.
* **Niche/strict DSLs (`dc`, macOS BSD `sed`, `jq`, BSD `awk`, POSIX `bc`, SQLite JSON1+CTE, Perl `pack`/`unpack`, kdb+/Q, J):** **0 / 9 executable + 0 / 2 static passed.**

Raw output: [`probe_results/qwen3.5_2b_direct_blindspots.json`](../probe_results/qwen3.5_2b_direct_blindspots.json).

We selected **4 locally executable blind-spot domains** for the full SkillTree benchmark: `dc`, macOS BSD `sed`, `jq`, and `SQLite JSON1 + WITH RECURSIVE`.

---

## Benchmark Design (4 Phases)

```mermaid
flowchart LR
    P0["Phase 0: Baseline\nRaw model, NO docs,\nNO skills (10 tasks)"] --> P1["Phase 1: Cold Start\nEmpty skills/ tree\nDocs -> Verify -> Distill"]
    P1 --> P2["Phase 2: Transfer\n5 BRAND-NEW tasks\nSkill Pack ONLY (0 docs)"]
    P2 --> P3["Phase 3: CI & Rot Heal\nPoison lint + Pack v1.0.0\nRot -> Detect -> Heal -> v1.0.1"]
```

### Phase 1 Learning Tasks (Used to Grow the Tree)
1. `learn_dc_factorial` (`dc` → `math/dc-accumulator.md`): compute `7! = 5040` using registers and macro loop.
2. `learn_bsd_sed_reverse` (`sed` → `cli/sed-bsd/hold-space-reverse.md`): reverse stdin lines using BSD `sed` hold space.
3. `learn_bsd_sed_uniq` (`sed` → `cli/sed-bsd/sliding-window-dedup.md`): deduplicate adjacent lines (`uniq`) using `$!N`, `P`, `D`.
4. `learn_jq_trades` (`jq` → `data/jq-json.md`): group trade array by `sym` into sorted keyed object with `net_qty` and `notional`.
5. `learn_sqlite_json_cte` (`sqlite3` → `data/sqlite-json-cte.md`): parse literal JSON org tree with `json_each` + `WITH RECURSIVE` CTE and emit `id|path`.

### Phase 2 Held-Out Unseen Tasks (Never Seen in Phase 1; `allow_doc_lookup=False`)
1. `heldout_dc_sum_squares` (`dc`): compute `1² + 2² + … + 10² = 385` *(changes init `1→0`, limit `7→10`, op `product→sum of squares`)*.
2. `heldout_dc_sum_cubes` (`dc`): compute `1³ + 2³ + … + 6³ = 441`.
3. `heldout_bsd_sed_rev_sub` (`sed`): replace `foo→BAR` on every line AND reverse line order.
4. `heldout_jq_expenses` (`jq`): completely new JSON schema (`dept`, `type=credit/debit`, `amt`) → sorted keyed object with `balance` and `count`.
5. `heldout_sqlite_depth` (`sqlite3`): new JSON tree + **new `depth` column** (`id|depth|path`, root depth `0`).

---

## Results

### 1. `gemma4:e4b-8k` Full 4-Phase Run + Post-Heal `v1.0.1` Evaluation

* **Phase 0 Baseline (5 Learn tasks):** `1 / 5` (`learn_bsd_sed_reverse` passed; `dc`, `sed uniq`, `jq`, `sqlite` all failed).
* **Phase 0 Baseline (5 Held-Out Unseen tasks):** **`0 / 5` (0%)**.
* **Phase 1 Cold Start + Distillation:** **`5 / 5` (100%)** — distilled all 5 verified skills across a 3-level tree (`340–500` tokens each).
* **Phase 2 Unseen Transfer (`v1.0.1` SkillPack, 0 Doc Lookups):** **`4 / 5` (80%)** — every single pass succeeded on **Attempt 1** across all 4 domains:

| Unseen Task | Routed Skill | Attempts | Doc Lookups | Result | Latency |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `heldout_dc_sum_squares` | `math/dc-accumulator.md` | 1 | 0 | **PASS** | 7.50s |
| `heldout_dc_sum_cubes` | `math/dc-accumulator.md` | 3 | 0 | **FAIL** *(wrote literal `<ln>` placeholder)* | 11.71s |
| `heldout_bsd_sed_rev_sub` | `cli/sed-bsd/hold-space-reverse.md` | 1 | 0 | **PASS** | 8.76s |
| `heldout_jq_expenses` | `data/jq-json.md` | 1 | 0 | **PASS** | 8.67s |
| `heldout_sqlite_depth` | `data/sqlite-json-cte.md` | 1 | 0 | **PASS** | 17.17s |

* **Multi-Branch Routing (`jq` + `BSD sed` prompt):** Selected `['cli/sed-bsd/hold-space-reverse.md', 'data/jq-json.md']` in 4 hops (6.74s).
* **Phase 3 Security Gate:** Poisoned skill containing hidden HTML prompt injection + `curl | sh` was **blocked** (4 rules triggered: `prompt_injection_ignore`, `prompt_injection_system_leak`, `unsafe_shell_pipe_exec`, `hidden_html_directive`).
* **Phase 3 Simulated Rot & Auto-Heal:**
  1. Packed `unix-dsl-pack-v1.0.0.skillpack` → SHA-256 + `5/5` tests **PASS**.
  2. Injected realistic rot into `math/dc-accumulator.md` (flipped `>m` to `<m`).
  3. `verify_skill_tree` caught `math/dc-accumulator.md` as **ROTTED** (`passed=False`).
  4. `SkillDistiller.heal_skill` re-fetched `dc` docs, repaired the code and instructions, passed security lint and `/usr/bin/dc` tests, and bumped `v1.0.0 → v1.0.1` (`340` est. tokens, 31.4s).
  5. Post-heal CI returned **`5/5` GREEN**, `heldout_dc_sum_squares` **PASSED on Attempt 1 (8.43s, 0 doc lookups)**, and `unix-dsl-pack-v1.0.1.skillpack` verified **GREEN**.

### 2. Cross-Model Portability on `qwen3.5:2b` (`--eval-only`)

Testing the exact same `v1.0.1` SkillPack on the smaller 2B model (0 doc lookups):
* **Raw Baseline:** `0 / 5`
* **Top-Down Routing Accuracy:** **`5 / 5` single-branch** + **exact multi-branch match** (`['data/jq-json.md', 'cli/sed-bsd/hold-space-reverse.md']`, 4.27s)
* **Unseen Held-Out Transfer:** **`1 / 5`** (`heldout_bsd_sed_rev_sub` passed on Attempt 1 in 6.80s; `dc`, `jq`, and `sqlite` failed adaptation).

**Takeaway:** `qwen3.5:2b` is fast and reliable for **routing**, while **4B (`gemma4:e4b-8k`)** is where reliable **zero-lookup unseen generalization** kicks in.

---

## Raw Benchmark Artifacts

* [`benchmark_results/gemma4_e4b-8k_full_benchmark.json`](../benchmark_results/gemma4_e4b-8k_full_benchmark.json)
* [`benchmark_results/gemma4_e4b-8k_eval_pack_benchmark.json`](../benchmark_results/gemma4_e4b-8k_eval_pack_benchmark.json)
* [`benchmark_results/qwen3.5_2b_eval_pack_benchmark.json`](../benchmark_results/qwen3.5_2b_eval_pack_benchmark.json)
