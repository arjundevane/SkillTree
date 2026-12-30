---
id: sliding-window-dedup
title: macOS BSD sed Sliding-Window Deduplication (uniq)
runtime: sed
version: 1.0.0
updated_at: 2026-12-30T03:07:21Z
trigger: macOS BSD sed scripts (-f script.sed) that remove consecutive duplicate lines (like uniq) using sliding 2-line window ($!N, P, D)
anti_trigger: reversing line order, bash scripts, jq, dc, SQL
verified: true
---

## Core Syntax & Single Canonical Idiom
The canonical idiom for sliding-window deduplication in BSD `sed` is: `$!N\n/^\(.*\)\n\1$/!P\nD`. This script reads two lines into the pattern space (`$!N`), checks if they are identical (`/^\(.*\)\n\1$/!P`), and if not, prints the first line (`P`) before deleting the first line and restarting the cycle (`D`). This process effectively skips consecutive duplicates.

## Critical Pitfalls to Avoid
Never use `p` or `$p` after `$!d` when relying on the auto-print trap. Ensure any line filtering or substitution (`s///`) occurs *before* the `$!N` command if the filter might affect the line being compared or deleted. Remember that `sed` scripts must contain only commands; avoid shell constructs like `if` or `[ ]`.

## How to Adapt for New Tasks
*   **Pre-filter Lines:** Insert a delete command (e.g., `/^$/d`) before `$!N` to remove blank lines before comparison.
*   **Modify Content:** Place a substitution command (e.g., `s/old/new/g`) immediately before `$!N` to transform lines before the windowing logic applies.
*   **Change Window Size:** For $N$-line windows, replace `$!N` with `$!N` (where $N$ is the desired window size).
*   **Conditional Output:** Use the negation operator (`!`) in the pattern match to selectively print lines based on content differences.

```
$!N
/^\(.*\)\n\1$/!P
D
```

## Verified Working Example (sed)
```sed
$!N
/^\(.*\)\n\1$/!P
D
```

## Regression Tests
```json
[
  {
    "name": "bsd_sed_dedup_runs",
    "stdin": "a\na\nb\nc\nc\nc\na\n",
    "expected_stdout": "a\nb\nc\na",
    "prompt": "Write a macOS BSD `sed` script (to be run with `sed -f script.sed`) that removes consecutive duplicate lines (like `uniq`) while preserving non-consecutive duplicates, using sed's sliding 2-line window (`$!N`, `/^\\(.*\\)\\n\\1$/!P`, `D`). Output only the pure sed script commands.",
    "runtime": "sed",
    "code": "$!N\n/^\\(.*\\)\\n\\1$/!P\nD"
  }
]
```
