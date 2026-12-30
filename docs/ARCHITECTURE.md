# SkillTree Architecture

This document explains how SkillTree works under the hood in plain English, including the real failure modes we encountered while building it on local 2B–4B models and the design choices that fixed them.

---

## 1. The 3-Tier Memory Model

Large monolithic models pack **reasoning** and **memorized facts/APIs** into the same multi-hundred-gigabyte weight file. SkillTree separates them into three tiers—similar to L1/L2/RAM caching in a CPU:

```mermaid
flowchart TB
    subgraph T1["Tier 1: Small Core Model (Weights)"]
        M["4B Local Model (e.g. gemma4:e4b)\nEnglish comprehension, logic,\nrouting, error diagnosis"]
    end
    subgraph T2["Tier 2: Hierarchical Skill Tree (Local Disk)"]
        S["Compact ~350-token leaf skills\n+ inherited _base.md rules\n+ embedded regression tests"]
    end
    subgraph T3["Tier 3: Docs & Verifier Sandbox (Cache Miss Only)"]
        D["Local man pages / API docs\n+ real interpreter / test runner"]
    end

    T1 <-->|"Fast cache hit\n(0 doc lookups)"| T2
    T2 <-->|"Cache miss or rot\n(pay lookup once)"| T3
```

| Tier | Responsibility | Speed / Token Cost | Freshness |
| :--- | :--- | :--- | :--- |
| **Core Model** | Reading, reasoning, adapting patterns, routing | Instant local inference | Frozen |
| **Skill Tree** | Verified, single-idiom recipes + gotchas | ~340–500 tokens/skill | Auto-heals in seconds |
| **Docs + Sandbox** | Source-of-truth manuals + deterministic execution | Slowest; paid only on miss/rot | Always current |

---

## 2. Top-Down `O(log N)` Hierarchical Routing

Flat RAG over hundreds of skills struggles on small models: semantically similar skills blur together and irrelevant context degrades output quality.

SkillTree instead maintains an `_index.md` at every folder level (`skilltree/tree.py`). At runtime, `skilltree/router.py` walks top-down:

```mermaid
flowchart TD
    Q["Task: 'Aggregate JSON trades with jq\nand reverse lines with BSD sed'"]
    Q --> H1["Hop 1: Read skills/_index.md\nOptions: cli, data, math"]
    H1 -->|"Selects ['cli', 'data']"| H2A["Hop 2a: Read skills/cli/_index.md\nOptions: sed-bsd/"]
    H1 -->|"Selects ['cli', 'data']"| H2B["Hop 2b: Read skills/data/_index.md\nOptions: jq-json.md, sqlite-json-cte.md"]
    H2A --> H3A["Hop 3: Read skills/cli/sed-bsd/_index.md\nOptions: hold-space-reverse, sliding-window-dedup"]
    H3A --> L1["Matched: cli/sed-bsd/hold-space-reverse.md"]
    H2B --> L2["Matched: data/jq-json.md"]
```

### Key Routing Safeguards
* **Trigger + Anti-Trigger Pairs:** Every leaf declares both what it handles (`trigger`) and what it explicitly does *not* handle (`anti_trigger`), preventing false positives when a branch only has one populated leaf.
* **Empty-Branch Skipping:** Branches with zero leaves are filtered out before prompting the router, avoiding wasted hops.
* **Multi-Branch Selection:** The router returns a JSON array of matching entries at each level, so tasks spanning multiple domains load all relevant leaves in one walk.

---

## 3. Parent-to-Child `_base.md` Inheritance

Shared rules live once on parent nodes (`skills/_base.md`, `skills/cli/_base.md`, `skills/data/_base.md`, `skills/math/_base.md`) instead of being duplicated in every leaf file. When a leaf is loaded, `SkillTreeStore.load_with_inheritance()` concatenates:

```text
skills/_base.md          (global formatting & no-hardcoding rules)
  + skills/cli/_base.md  (macOS BSD dialect rules)
  + leaf instructions    (compact ~350-token recipe, WITHOUT raw JSON test blocks)
```

---

## 4. Partial-Miss Tree Growth & Sliding-Window Repair

When a task hits an existing branch, three outcomes are handled cleanly in `skilltree/engine.py`:

```mermaid
flowchart TD
    START["Incoming Task"] --> ROUTE["Top-Down Router"]
    ROUTE -->|"Cache Hit"| TRY["Solve with Skill\n(0 doc lookups)"]
    TRY -->|"Sandbox PASS"| DONE["Return Verified Code"]
    TRY -->|"Sandbox FAIL"| CHECK{"Doc Lookup\nEnabled?"}
    CHECK -->|"No (Strict Eval)"| FAIL["Return Failure"]
    CHECK -->|"Yes"| FALLBACK["Fetch Local Docs\n+ Sliding-Window Repair"]
    FALLBACK -->|"New Sub-Pattern\n(Partial Miss)"| GROW["Distill Sibling Leaf\n(Tree Grows Deeper)"]
    FALLBACK -->|"Same Skill Rotted"| HEAL["Auto-Heal Existing Leaf\n(Bump v1.0.0 -> v1.0.1)"]
    ROUTE -->|"Cache Miss"| MISS["Fetch Local Docs\n+ Sliding-Window Repair"]
    MISS -->|"Sandbox PASS"| DISTILL["Execution-Gated Distill\n(Lint + Test -> Save)"]
```

### Three Real-World Engineering Lessons Built Into the Engine

1. **Sliding-Window Self-Repair (`engine.py`)**  
   Early runs accumulated 4 full failed turns in chat history (~6,000 prompt tokens), causing small models to lose track of the reference rules and repeat identical mistakes. Keeping only `[docs/skill + task + latest failed attempt + exact stderr]` with mild temperature annealing (`0.0 → 0.25 → 0.4 → 0.55`) cut prompt bloat in half and unlocked reliable recovery.
2. **Anti-Self-Poisoning Distillation (`distiller.py`)**  
   When a 2B–4B model was allowed to invent fresh example snippets while summarizing a skill, it introduced subtle syntax bugs (missing commas, wrong CTE aliases) into its own cheat-sheet. SkillTree fixes this by letting the model write only concise rules/pitfalls (~200 words) while **deterministically injecting the actual sandbox-verified working code** as the canonical example.
3. **Opinionated, Single-Idiom Leaves (`distiller.py`)**  
   Mentioning two competing ways to solve the same task (e.g., `reduce` alongside `group_by | map | from_entries` in `jq`) caused small models to switch to the harder idiom and fail. Restricting each leaf to **one verified canonical idiom** plus an explicit *"How to Adapt for New Tasks"* checklist lifted unseen transfer from `1/5` to `4/5`.

---

## 5. Two-Tier Edge Pattern (2B Router + 4B/Cloud Solver)

Our benchmarks revealed an unexpected practical split:
* **`qwen3.5:2b`** achieved **100% routing accuracy** (`5/5` single-branch + exact multi-branch) in **0.2–1.1s/hop**, even though it could only solve `1/5` unseen coding adaptations.
* **`gemma4:e4b-8k`** crossed the adaptation threshold (`4/5` on Attempt 1 with 0 doc lookups).

In production, this naturally suggests a **two-tier pipeline**: use an ultra-fast ~1–2B model purely for `O(log N)` tree routing, and hand the selected ~350-token skill to a 4B–9B local model (or cloud API) for code synthesis.
