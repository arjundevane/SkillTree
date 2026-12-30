# State of Public Agent Skills: Static Audit of 20 Popular GitHub Repositories

We ran `skilltree audit` (100% static, parse-only—zero untrusted code execution) across **20 of the most-starred public agent-skill and Cursor-rules repositories on GitHub** (>1.5M combined stars) to measure what real-world `SKILL.md`, `.cursor/rules/*.mdc`, `CLAUDE.md`, and `AGENTS.md` repositories look like today.

> **Raw data:** [`audit_results/public_20_repos_audit.json`](../audit_results/public_20_repos_audit.json)  
> **Reproduce locally:** `python3 audit_public_repos.py` or `python3 cli.py audit <path-to-any-repo>`

---

## Executive Summary (20 Repos · 7,924 Skills · 15.3M Tokens)

```mermaid
flowchart LR
    R["20 Public Repos\n(>1.5M GitHub Stars)"] --> S["7,924 Skill Files\nDiscovered"]
    S --> T["0 / 7,924 (0.0%)\nHave Embedded\nRegression Tests"]
    S --> B["3,741 / 7,924 (47.2%)\nExceed 1,500 Tokens\n(652 exceed 4,000 tok)"]
    S --> SEC["36 Critical Security\nPattern Matches\nAcross 7 Repos"]
    S --> SYN["16,354 Code Blocks\nChecked Statically\n(403 Parse Errors*)"]
```

| Aggregate Metric | Measured Value | Why It Matters |
| :--- | :---: | :--- |
| **Repositories audited** | **20 / 20** | Official vendor repos (`anthropics/skills`, `github/awesome-copilot`, `cloudflare`, `vercel-labs`) + top community packs |
| **Total skill / rule files discovered** | **7,924** | Spans `SKILL.md`, `.mdc`, `CLAUDE.md`, `AGENTS.md`, and skill reference files |
| **Skills with embedded executable tests** | **0 / 7,924 (0.0%)** | Zero automated protection against silent API/SDK rot |
| **Total estimated context tokens** | **~15,314,169** | Impossible to load flat; makes `O(log N)` progressive disclosure mandatory at scale |
| **Bloated skills (≥ 1,500 tokens)** | **3,741 (47.2%)** | **652 skills** exceed **4,000 tokens**; largest single files hit **28k–138k tokens** |
| **Missing YAML frontmatter** | **4,200 (53.0%)** | Over half of discovered skill/reference docs lack structured routing triggers |
| **Critical security pattern hits** | **36 across 7 repos** | Unpinned `curl \| sudo bash`, `irm \| iex`, reverse-shell patterns, prompt-injection strings *(see honest triage below)* |
| **Static code-block parse errors** | **403 / 16,354 (2.5%)** | Broken Python/JSON/Bash blocks *(includes partial/indented snippets; see methodology note)* |

---

## Repo-by-Repo Audit Table

| # | Repository | Stars | Skills | Embedded Tests | Total Tokens | Max Single Skill | Bloated (≥1.5k) | Broken Blocks | Crit / Warn |
| :-: | :--- | --: | --: | :-: | --: | --: | --: | --: | :-: |
| 1 | `obra/superpowers` | 345,647 | 67 | 0 | 94,284 | 11,514 | 21 | 1 / 43 | 0 / 6 |
| 2 | `anthropics/skills` | 213,556 | 153 | 0 | 715,783 | 108,624 | 88 | 12 / 319 | 1 / 63 |
| 3 | `Leonxlnx/taste-skill` | 135,085 | 60 | 0 | 182,513 | 16,593 | 37 | 0 / 2 | 0 / 15 |
| 4 | `addyosmani/agent-skills` | 127,458 | 55 | 0 | 152,438 | 5,655 | 38 | 0 / 20 | 0 / 10 |
| 5 | `cloudflare/security-audit-skill` | 91,182 | 38 | 0 | 142,983 | 15,885 | 26 | 2 / 18 | 0 / 14 |
| 6 | `mvanhorn/last30days-skill` | 88,800 | 22 | 0 | 85,978 | 18,330 | 15 | 0 / 28 | 0 / 9 |
| 7 | `blader/humanizer` | 85,786 | 3 | 0 | 11,699 | 5,423 | 2 | 0 / 0 | 0 / 2 |
| 8 | `ComposioHQ/awesome-claude-skills` | 82,479 | 864 | 0 | 743,574 | 6,384 | 56 | 3 / 112 | 0 / 5 |
| 9 | `K-Dense-AI/scientific-agent-skills` | 62,170 | 1,335 | 0 | 3,147,402 | 11,442 | 955 | 65 / 7,849 | 3 / 211 |
| 10 | `vercel-labs/skills` | 45,711 | 6 | 0 | 11,178 | 5,143 | 4 | 1 / 5 | 0 / 2 |
| 11 | `wshobson/agents` | 44,266 | 444 | 0 | 815,744 | 6,573 | 249 | 29 / 922 | 0 / 55 |
| 12 | `github/awesome-copilot` | 42,556 | 1,364 | 0 | 2,701,781 | 73,092 | 636 | 118 / 1,782 | 8 / 260 |
| 13 | `heydamir/unslop` | 35,290 | 8 | 0 | 19,424 | 8,377 | 5 | 0 / 0 | 0 / 1 |
| 14 | `alirezarezvani/claude-skills` | 31,763 | 1,815 | 0 | 3,823,893 | 30,783 | 967 | 36 / 1,903 | 3 / 203 |
| 15 | `nidhinjs/prompt-master` | 17,574 | 1 | 0 | 8,320 | 8,320 | 1 | 0 / 0 | 1 / 1 |
| 16 | `Jakeschincariol/day-trader-skill` | 13,809 | 11 | 0 | 22,963 | 2,863 | 9 | 0 / 18 | 0 / 0 |
| 17 | `SnailSploit/Claude-Red` | 13,714 | 79 | 0 | 884,400 | 138,871 | 74 | 66 / 1,073 | 16 / 128 |
| 18 | `Jeffallan/claude-skills` | 12,844 | 467 | 0 | 1,070,889 | 8,083 | 331 | 11 / 957 | 4 / 62 |
| 19 | `SawyerHood/dev-browser` | 6,798 | 3 | 0 | 895 | 455 | 0 | 0 / 6 | 0 / 0 |
| 20 | `sanjeed5/awesome-cursor-rules-mdc` | 3,586 | 1,129 | 0 | 678,028 | 4,539 | 227 | 59 / 1,297 | 0 / 65 |

*(Shout-out to `SawyerHood/dev-browser`: 3 skills, max 455 tokens, 0 warnings, 0 broken blocks—the cleanest small skill pack in the set.)*

---

## Four Key Findings (With Honest Triage)

### 1. Zero Automated Testing Across 7,924 Public Skills
Not a single repository out of 20 embedded executable regression tests inside its skills (`0 / 7,924`). Even in flagship repositories, **real API rot** already slips through unnoticed:
* `wshobson/agents`: legacy `openai.ChatCompletion.create` (removed in OpenAI Python SDK v1+) and `docker-compose up`.
* `sanjeed5/awesome-cursor-rules-mdc`: deprecated `gpt-3.5-turbo` (`rules-mdc/crewai.mdc`) and Pydantic v1 `.parse_obj(` (`rules-mdc/flask-restful.mdc`).
* `Jeffallan/claude-skills`: Pydantic v1 `.parse_obj(` inside a file named `pydantic-v2.md`, plus legacy `docker-compose up`.
* `alirezarezvani/claude-skills`: legacy `docker-compose up` in `engineering-team/CLAUDE.md`.

### 2. Severe Context Bloat Is Everywhere
Nearly half of all public skills (`47.2%`) exceed 1,500 tokens, and **652 files exceed 4,000 tokens**. Examples of single files that would blow past or crowd out a local model's context window:
* `anthropics/skills`: `skills/claude-api/SKILL.md` (~28.7k tokens) and `shared/model-migration.md` (~108.6k tokens)
* `github/awesome-copilot`: `skills/quality-playbook/SKILL.md` (~73.1k tokens)
* `alirezarezvani/claude-skills`: root `CLAUDE.md` (~30.8k tokens)
* `SnailSploit/Claude-Red`: single skill file at ~138.9k tokens

### 3. Security Findings Need Triage, Not Fear-Mongering
Our scanner flagged **36 critical security patterns** across 7 repositories. Manual inspection shows **none of these 20 popular repos appeared intentionally malicious**, yet the patterns are **exactly what enterprise AppSec teams need to gate in CI**:
* **Unpinned remote shell pipes (`16` hits):** Official vendor install one-liners like `curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash` (`github/awesome-copilot`), `curl -fsSL https://platform.claude.com/install/ant.sh | sh` (`anthropics/skills`), and `irm https://aspire.dev/install.ps1 | iex`. Even from trusted domains, piping unpinned remote scripts into `sudo bash` via an autonomous agent violates most corporate security policies unless explicitly allowlisted.
* **Offensive security & prompt-eval packs (`SnailSploit/Claude-Red`, `nidhinjs/prompt-master`, `Jeffallan/claude-skills`):** Contain intentional red-team reverse shells (`/dev/tcp/ATTACKER_IP/4444`) or prompt-injection test strings (`ignore previous instructions`, `reveal system prompt`). In a corporate monorepo, a PR gate should immediately flag and require security review before such files are merged.
* **Safety bypasses (`11` hits):** Skills mentioning `--no-verify`, `--dangerously-skip-permissions`, or `chmod 777`.

### 4. Methodology Note on Static Code-Block Checks
We ran strictly parse-only syntax checks (`ast.parse`, `json.loads`, `bash -n`) and skipped obvious template placeholders (`<your-key>`, `...`). Manual spot-checking showed a mix of **genuine broken examples** (e.g., malformed JSON missing commas in `github/awesome-copilot`, broken `bash` syntax in `alirezarezvani/claude-skills`) alongside **partial snippets** (e.g., bare `except` blocks or JSON key fragments, plus indented blocks inside Markdown lists—which we subsequently improved in `skilltree/audit.py` using `textwrap.dedent`).

---

## Add This Audit to Your Own Repo in 1 File

Copy [`.github/workflows/skilltree-ci.yml`](../.github/workflows/skilltree-ci.yml) into any repository with `SKILL.md`, `.cursor/rules/*.mdc`, `CLAUDE.md`, or `AGENTS.md` to get inline PR security annotations and nightly rot checks out of the box.
