---
id: hold-space-reverse
title: macOS BSD sed Hold-Space Line Reversal
runtime: sed
version: 1.0.0
updated_at: 2026-12-30T03:06:42Z
trigger: macOS BSD sed scripts (-f script.sed) that reverse line order (optionally transforming lines before reversing) using hold space (1!G, h, $!d)
anti_trigger: removing duplicate lines (uniq), bash scripts, jq, dc, SQL
verified: true
---

## Core Syntax & Single Canonical Idiom
The canonical idiom for line reversal in BSD `sed` relies on the pattern space and hold space buffers. The sequence `1!G`, `h`, `$!d` achieves reversal: `1!G` appends a newline and the hold space content to the current line (for all but the first line); `h` copies the accumulated content (including the original line) into the hold space; and `$!d` deletes the pattern space on all lines except the last, allowing the final, reversed content to auto-print. All commands must be in a script file executed via `sed -f`.

## Critical Pitfalls to Avoid
Never use `p` or `$p` after `$!d` when implementing the reversal idiom, as this causes double printing. Furthermore, if you modify lines (e.g., using substitution `s///`) or filter lines (e.g., `/^$/d`), these operations *must* occur before the `1!G` command to ensure the transformation is captured in the hold space correctly. The `h` command must execute on line 1 to initialize the hold space correctly.

## How to Adapt for New Tasks
*   **Pre-filter/Transform:** Insert substitution commands (`s/old/new/g`) or deletion commands (`/^pattern/d`) immediately before `1!G`.
*   **Initialize Hold Space:** Ensure `h` runs on line 1 to capture the first line's content into the hold space.
*   **Conditional Reversal:** To reverse only a subset, apply the idiom only after a preceding conditional match (`/pattern/ { ... }`).
*   **Windowing:** For adjacent-line operations, use the `$!N`, `P`, `D` sequence instead of the hold space idiom.

```
1!G
h
$!d
```

## Verified Working Example (sed)
```sed
1!G
h
$!d
```

## Regression Tests
```json
[
  {
    "name": "bsd_sed_reverse_lines",
    "stdin": "alpha\nbeta\ngamma\ndelta\n",
    "expected_stdout": "delta\ngamma\nbeta\nalpha",
    "prompt": "Write a macOS BSD `sed` script (to be run with `sed -f script.sed`) that reverses the order of all lines from stdin using sed's hold space (`1!G`, `h`, `$!d`). Output only the pure sed script commands.",
    "runtime": "sed",
    "code": "1!G\nh\n$!d"
  }
]
```
