# SkillTree

**Self-healing, execution-verified Skill Packs for AI agents and small local LLMs.**

SkillTree is a lightweight, 100% offline-capable engine and CI/CD toolkit that turns brittle, hand-written agent instruction files (`SKILL.md`) into a **hierarchical, regression-tested, security-linted, and self-healing skill library**.

> **Live Docs (GitHub Pages):** `https://arjundevane.github.io/SkillTree/` *(available once GitHub Pages is enabled in repository settings)*  
> **Deep Dives:** [Architecture Guide](docs/ARCHITECTURE.md) · [Offline Benchmark Report](docs/BENCHMARKS.md) · [20-Repo Public Audit](docs/PUBLIC_AUDIT_REPORT.md) · [`.skillpack` Specification](docs/SKILLPACK_SPEC.md)

---

## The Problem (In Plain English)

Teams building with AI coding agents—or running small local models on private data—keep running into the same four walls:

1. **Giant models are expensive; small models don't know your tools.** A 4B local model running on a laptop cannot memorize niche DSLs, private internal SDKs, or fast-changing APIs.
2. **Static `SKILL.md` files rot silently.** When a library or internal API changes, outdated markdown instructions stay in the repo and confidently steer the agent into broken code.
3. **Flat skill folders don't scale.** Dumping 500 skill files into context wastes tokens and confuses small models.
4. **Unverified skill files are a security risk.** A single community skill can hide a prompt injection or destructive shell command (`curl | sh`).

---

## How SkillTree Works

Think of SkillTree like a **CPU cache for AI procedural knowledge**:

```mermaid
flowchart LR
    U["User Task"] --> R["1. O(log N) Hierarchical Router\nWalks tiny _index.md files"]
    R -->|"Cache Hit"| S["2. Skill Tree (skills/)\n~350-token verified leaves\n+ inherited _base.md rules"]
    R -->|"Cache Miss"| D["3. Local Docs / Manuals\nFetched only when needed"]
    S --> M["Small Local Model\n(e.g. gemma4:e4b, qwen3.5:2b)"]
    D --> M
    M --> V["4. Execution Verifier Sandbox\nRuns real code + assertions"]
    V -->|"Pass"| OUT["Verified Output"]
    V -->|"Cache Miss Passed"| DIST["5. Execution-Gated Distiller\nLint + Test -> Write New Skill"]
    V -->|"Skill Failed / Rot"| HEAL["6. Self-Healer\nRe-fetch Docs -> Fix -> Bump v1.0.1"]
    DIST --> S
    HEAL --> S
```

### The Four Core Ideas

1. **Hierarchical Progressive Disclosure (`O(log N)` Routing)**  
   Instead of stuffing every skill into the prompt, SkillTree organizes skills into nested folders with tiny `_index.md` tables of contents and shared `_base.md` parent rules. The model walks 2–3 levels down, seeing only a handful of options at each step.

```mermaid
graph TD
    ROOT["skills/_index.md\n+ _base.md (global rules)"]
    ROOT --> CLI["cli/_index.md\n+ _base.md (macOS BSD rules)"]
    ROOT --> DATA["data/_index.md\n+ _base.md (JSON/SQL rules)"]
    ROOT --> MATH["math/_index.md\n+ _base.md (RPN/math rules)"]

    CLI --> SED["sed-bsd/_index.md"]
    SED --> SED1["hold-space-reverse.md\n~402 tok · 1 test"]
    SED --> SED2["sliding-window-dedup.md\n~354 tok · 1 test"]

    DATA --> JQ["jq-json.md\n~346 tok · 1 test"]
    DATA --> SQL["sqlite-json-cte.md\n~500 tok · 1 test"]

    MATH --> DC["dc-accumulator.md\nv1.0.1 · ~340 tok · 1 test"]
```

2. **Execution-Gated Skill Distillation (No Self-Poisoning)**  
   When the model solves a new task via docs and passes real sandbox execution, `distiller.py` compresses the syntax rules and pitfalls into ~200 words—and **deterministically embeds the actual verified working code** (preventing small models from hallucinating buggy examples into their own cheat-sheets). Nothing is saved unless both the security linter and embedded tests pass.

```mermaid
sequenceDiagram
    participant E as SkillTree Engine
    participant M as Local LLM (4B)
    participant S as Sandbox Verifier
    participant L as Security Linter
    participant T as skills/ Tree

    E->>M: Task + Local Reference Docs (Cache Miss)
    M->>S: Candidate Code
    S-->>M: Stderr / Mismatch (if failed, sliding-window retry)
    M->>S: Fixed Code
    S-->>E: PASS (Exit 0 + Output Verified)
    E->>M: Compress syntax rules + pitfalls (single idiom)
    M-->>E: ~200-word Skill Draft
    E->>E: Attach verified working code + embedded JSON tests
    E->>L: Static Prompt-Injection & Exfil Scan
    L-->>E: PASS (0 security findings)
    E->>S: Execute Embedded Regression Tests
    S-->>E: PASS (100% green)
    E->>T: Write Leaf Skill + Rebuild _index.md
```

3. **CI/CD & Automated Self-Healing for Skill Rot**  
   Every skill carries embedded executable regression tests. When an API changes or a skill rots, `cli.py verify` catches it immediately and `cli.py heal` re-fetches docs, fixes the code, re-distills the rules, bumps the semantic version (`v1.0.0 → v1.0.1`), and re-verifies.

```mermaid
flowchart LR
    P1["Signed .skillpack v1.0.0\nSHA-256 + 5/5 Tests Green"] --> ROT["API Change / Skill Rot\n(e.g. >m corrupted to <m)"]
    ROT --> CI1["cli.py verify\nCI Detects Rotted Skill"]
    CI1 --> DOCS["Re-fetch Local Docs\n+ Failure Traceback"]
    DOCS --> FIX["Local Model Repairs Code\n& Re-distills Instructions"]
    FIX --> GATE["Security Lint +\nSandbox Regression Tests"]
    GATE -->|"Pass"| P2["Auto-Healed v1.0.1\n5/5 Tests Green + Re-packed"]
```

4. **Portable, Signed `.skillpack` Archives**  
   Any branch (or the entire tree) packages into a single `.skillpack` (`.tar.gz`) containing `manifest.json`, SHA-256 checksums for every file, embedded tests, and a static security linter that blocks prompt injections, hidden HTML/Unicode directives, and unsafe shell pipes (`curl | sh`).

---

## Grounded Empirical Results (Apple M1, 16 GB RAM, 100% Offline)

We tested SkillTree strictly offline (loopback Ollama only, zero internet) across **four real Unix/data blind-spot domains** where raw local models score **0%**: Unix `dc` (RPN stack language), macOS BSD `sed`, `jq`, and SQLite JSON1 + `WITH RECURSIVE` CTEs.

### Summary Scoreboard (`think: false`, Loopback Only)

| Stage | `gemma4:e4b-8k` (4B) | `qwen3.5:2b` (2B + Portable Pack) |
| :--- | :---: | :---: |
| **Phase 0 — Raw Baseline** *(5 brand-new unseen tasks, no docs/skills)* | **0 / 5 (0%)** | **0 / 5 (0%)** |
| **Phase 1 — Cold Start Learning** *(local docs + partial-miss tree growth)* | **5 / 5 (100%)** *(5 verified skills distilled)* | *(evaluated on portable `v1.0.1` pack)* |
| **Phase 2 — Unseen Held-Out Transfer** *(Skill Pack ONLY, **0 doc lookups**)* | **4 / 5 (80%)** *(all 4 passed on Attempt 1)* | **1 / 5 (20%)** *(5/5 accurate routing)* |
| **Multi-Branch Top-Down Routing** *(`jq` + macOS BSD `sed` combined)* | **Exact match** (both leaves) | **Exact match** (both leaves) |
| **Phase 3 — Security Linter** *(poisoned skill with hidden prompt injection + `curl \| sh`)* | **Blocked** (4 rules triggered) | — |
| **Phase 3 — Simulated Rot → Auto-Heal** *(`math/dc-accumulator.md`)* | **Detected → Healed (`v1.0.0 → v1.0.1`) → CI 5/5 Green** | — |

### Unseen Held-Out Transfer Breakdown (`gemma4:e4b-8k`, `v1.0.1` Pack, 0 Doc Lookups)

| Unseen Held-Out Task | Domain | Raw Baseline | With SkillPack (0 Docs) | Latency |
| :--- | :--- | :---: | :---: | :---: |
| Sum of squares `1² + … + 10² = 385` | `dc` | FAIL | **PASS (Try 1)** | 7.5s |
| Replace `foo→BAR` and reverse all lines | BSD `sed` | FAIL | **PASS (Try 1)** | 8.8s |
| Department `balance` + `count`, sorted | `jq` | FAIL | **PASS (Try 1)** | 8.7s |
| JSON tree with new `depth` column | `sqlite3` | FAIL | **PASS (Try 1)** | 17.2s |
| Sum of cubes `1³ + … + 6³ = 441` | `dc` | FAIL | **FAIL** *(emitted literal `<ln>`)* | 11.7s |

Full raw traces are checked into [`benchmark_results/`](benchmark_results/) and detailed in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

---

## Real-World Evidence: Audit of 20 Popular Public Agent-Skill Repos

We ran `python3 cli.py audit` (100% static, parse-only) across **20 top-starred public agent-skill & Cursor-rules repos on GitHub** (>1.5M combined stars, including `obra/superpowers`, `anthropics/skills`, `github/awesome-copilot`, `K-Dense-AI/scientific-agent-skills`, and `sanjeed5/awesome-cursor-rules-mdc`):

* **7,924 skills audited · 0 / 7,924 (0.0%) have embedded executable regression tests.**
* **47.2% (3,741 skills) exceed 1,500 tokens** (652 exceed 4,000 tokens; single files reach 28k–138k tokens across 15.3M total tokens).
* **36 critical security pattern matches across 7 repos** (unpinned `curl | sudo bash`, `irm | iex`, red-team reverse shells, and prompt-injection strings—demonstrating why enterprises need PR allowlists and security gates).
* **Real API rot caught in the wild:** legacy `openai.ChatCompletion.create`, deprecated `gpt-3.5-turbo`, legacy `docker-compose up`, and Pydantic v1 `.parse_obj(` inside a file named `pydantic-v2.md`.

Read the full repo-by-repo breakdown with honest false-positive triage in [docs/PUBLIC_AUDIT_REPORT.md](docs/PUBLIC_AUDIT_REPORT.md).

---

## Honest Scope & Known Limitations

SkillTree is a working proof of concept, **not** magic. Here is what the experiments actually showed:

* **2B models are below the transfer floor today.** `qwen3.5:2b` routed accurately (`5/5` single-branch, `100%` multi-branch) in under a second, but only reached `1/5` on unseen adaptation. The practical local reasoning floor today is **~4B–9B** (`gemma4:e4b`, etc.).
* **An automated verifier is essential.** Execution-gated distillation and self-healing shine on code, SQL, CLI, APIs, and structured transforms where pass/fail is deterministic. Soft, unverifiable tasks (open-ended writing or strategy) require human review or custom rubrics.
* **Opinionated, pattern-scoped skills beat encyclopedic cheat-sheets.** Small models over-anchor on unrelated examples and get confused by competing idioms (`reduce` vs `group_by`). Narrow leaves with one verified idiom consistently outperform broad summaries.
* **Static linting is defense-in-depth, not a formal proof.** The prompt-injection linter catches common injection and shell-exfil patterns, and should always be paired with sandboxed execution.

---

## Quickstart

### Prerequisites
* macOS or Linux with Python 3.9+ (zero external Python dependencies—standard library only)
* [Ollama](https://ollama.com) running locally on `127.0.0.1:11434` with `gemma4:e4b-8k` (and optionally `qwen3.5:2b`)
* Local interpreters for the demo pack: `dc`, `jq`, `sed`, `sqlite3` (pre-installed on macOS)

### Common CLI Commands

```bash
# 1. View the 3-level hierarchical skill tree
python3 cli.py tree

# 2. Test O(log N) top-down hierarchical routing (supports multi-branch)
python3 cli.py route "Aggregate JSON trades with jq and reverse lines with BSD sed"

# 3. Run CI security lint + embedded regression tests on live skills/
python3 cli.py verify

# 4. Package a verified, SHA-256 signed .skillpack archive
python3 cli.py pack --name unix-dsl-pack --version 1.0.1

# 5. Verify a portable .skillpack archive (checksums + security + tests)
python3 cli.py verify packs/unix-dsl-pack-v1.0.1.skillpack

# 6. Audit ANY external SKILL.md / .cursor/rules / CLAUDE.md repository statically
python3 cli.py audit /path/to/any-repo

# 7. Auto-heal any rotted skills from local docs
python3 cli.py heal

# 8. Run the full offline 4-phase benchmark
python3 benchmark.py --model gemma4:e4b-8k
python3 benchmark.py --model qwen3.5:2b --eval-only
```

### Drop-In GitHub Action (PR Gate + Nightly Rot Check)

Use the included reusable action ([`action.yml`](action.yml)) and workflow ([`.github/workflows/skilltree-ci.yml`](.github/workflows/skilltree-ci.yml)) to lint PRs touching `SKILL.md` / `.cursor/rules` / `CLAUDE.md` with inline GitHub annotations and run nightly skill-rot checks:

```yaml
- uses: arjundevane/SkillTree@main
  with:
    path: "."
    mode: "audit"           # "audit", "verify", or "both"
    fail-on-warning: "false"
```

---

## Repository Structure

```text
SkillTree/
├── skilltree/             # Core Python engine (zero third-party pip deps)
│   ├── llm.py             # Strictly loopback-only Ollama client + token accounting
│   ├── tree.py            # Hierarchical skills/ store, _index.md & _base.md inheritance
│   ├── router.py          # O(log N) top-down multi-branch router
│   ├── docs.py            # Cache-miss local doc lookup (reference_docs/ + man fallback)
│   ├── verifier.py        # Sandboxed local execution verifier
│   ├── distiller.py       # Execution-gated skill distiller + rot self-healer
│   ├── pack.py            # .skillpack bundler, SHA-256 manifest, CI & security linter
│   └── engine.py          # End-to-end orchestrator (route -> repair -> distill/heal)
├── skills/                # Auto-distilled 3-level hierarchical skill tree
├── packs/                 # Signed portable .skillpack archives (v1.0.0, v1.0.1)
├── reference_docs/        # Local offline tool manuals (dc, jq, BSD sed, SQLite)
├── docs/                  # Architecture, Benchmarks, Spec, and GitHub Pages site
├── benchmark_results/     # Complete JSON telemetry from offline runs
├── probe_results/         # Initial 12-probe offline blind-spot baseline
├── cli.py                 # CLI entrypoint (tree, route, verify, pack, heal, lint)
├── benchmark.py           # Full 4-phase A/B + transfer + rot-and-heal benchmark
└── probe_blindspots.py    # 12-probe offline knowledge-gap diagnostic
```

---

## License

Licensed under the **[Apache License 2.0](LICENSE)** — free for personal, open-source, and commercial use with an explicit patent grant.

*Looking for multi-repo org policies, automated self-healing PR bots, multi-agent rule syncing, or a private signed `.skillpack` registry? Those live in the companion commercial layer (`skilltree-cloud`).*
