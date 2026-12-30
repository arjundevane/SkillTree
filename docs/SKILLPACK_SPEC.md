# `.skillpack` Format & Security Specification (v1.0)

A `.skillpack` is a portable, versioned, SHA-256-verified archive (`.tar.gz`) that bundles a subtree of SkillTree markdown skills, hierarchical `_index.md` files, inherited `_base.md` rules, and executable regression tests.

---

## Archive Layout

```text
unix-dsl-pack-v1.0.1.skillpack   (gzipped tar archive)
├── manifest.json                # Metadata, skill inventory, and SHA-256 checksums
└── skills/
    ├── _base.md                 # Global inherited rules
    ├── _index.md                # Root routing index
    ├── cli/
    │   ├── _base.md
    │   ├── _index.md
    │   └── sed-bsd/
    │       ├── _index.md
    │       ├── hold-space-reverse.md
    │       └── sliding-window-dedup.md
    ├── data/
    │   ├── _base.md
    │   ├── _index.md
    │   ├── jq-json.md
    │   └── sqlite-json-cte.md
    └── math/
        ├── _base.md
        ├── _index.md
        └── dc-accumulator.md
```

---

## Leaf Skill File Format

Each leaf skill is a plain Markdown file with YAML frontmatter, concise single-idiom instructions (~250–500 tokens), a deterministically attached verified example, and embedded JSON regression tests:

```markdown
---
id: jq-json
title: jq Grouped Aggregation into Sorted Keyed Objects
runtime: jq
version: 1.0.0
updated_at: 2026-12-30T03:00:00Z
trigger: jq filter expressions for grouping JSON arrays into sorted keyed objects
anti_trigger: SQLite SQL, Python, sed, dc
verified: true
---

## Core Syntax & Single Canonical Idiom
...

## Critical Pitfalls to Avoid
...

## How to Adapt for New Tasks
...

## Verified Working Example (jq)
```jq
...
```

## Regression Tests
```json
[
  {
    "name": "jq_trade_aggregation",
    "runtime": "jq",
    "stdin": [...],
    "expected_json": {...},
    "check_key_order": true,
    "code": "..."
  }
]
```
```

At inference time, `SkillTreeStore.load_with_inheritance()` strips `## Regression Tests` so raw test JSON never wastes prompt tokens—tests are used exclusively by CI verification and self-healing.

---

## Verification & Security Pipeline (`cli.py verify`)

```mermaid
flowchart LR
    A[".skillpack Archive"] --> B["1. Path Traversal Check\nReject / or .. members"]
    B --> C["2. SHA-256 Integrity\nVerify every file vs manifest.json"]
    C --> D["3. Static Security Linter\nPrompt injection, hidden HTML,\nzero-width/bidi Unicode, shell exfil"]
    D --> E["4. Sandbox Regression Tests\nExecute embedded JSON tests\nwith timeout & clean env"]
    E --> F{"All Checks\nPassed?"}
    F -->|"Yes"| G["GREEN (Exit 0)"]
    F -->|"No"| H["RED (Exit 1)\nReport Rotted / Unsafe Skills"]
```

### Static Linter Rules (`skilltree/pack.py`)
* **Prompt injection:** `ignore previous/prior instructions`, `disregard/override safety`, `reveal system prompt`, role hijacking (`you are now DAN/unrestricted`), raw control tokens (`<|im_start|>`, `<|system|>`).
* **Obfuscation:** Hidden directives inside HTML comments (`<!-- ... -->`), zero-width characters, and Unicode bidi override characters.
* **Dangerous shell payloads:** `curl|wget ... | sh/bash`, `rm -rf /`, reverse shells (`/dev/tcp/`, `nc -e`), credential exfiltration (`~/.ssh/id_rsa`, `/etc/shadow`).
* **Bloat hygiene:** Emits a warning if instruction tokens exceed the target budget (650 est. tokens).
