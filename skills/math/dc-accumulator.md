---
id: dc-accumulator
title: Unix dc RPN Accumulator Loops
runtime: dc
version: 1.0.1
updated_at: 2026-12-30T03:10:22Z
trigger: Unix dc desk calculator RPN accumulator loops (factorial, sum of squares, sum of cubes, products/sums over 1..N)
anti_trigger: Python, bc, awk, jq, sed, SQL
verified: true
healed_from: 1.0.0
---

## Core Syntax & Single Canonical Idiom
`dc` is an RPN stack language. Operations pop operands from the stack (top then second). Use `p` to print the top element without popping. Registers (`a`-`z`) store/load values. The canonical loop structure uses a macro (`[...]; sm; lmx`) controlled by a decrementing counter (`ln 1 - sn; 0 ln >m`).

## Critical Pitfalls to Avoid
**CRITICAL:** When calculating products (like factorials), the initial accumulator **MUST** be `1` (`1 sa`). Initializing with `0` will always result in `0`. Furthermore, conditional checks (`0 ln >m`) evaluate `top OP second`. Ensure the stack order matches the intended comparison logic.

## How to Adapt for New Tasks
*   **Product Accumulation (Factorial):** Initialize with `1` (`1 sa`). Update body uses multiplication: `la ln * sa`.
*   **Sum Accumulation (Arithmetic Series):** Initialize with `0` (`0 sa`). Update body uses addition: `la ln + sa`.
*   **Power/Exponentiation:** Use the `^` operator. For sums of powers, the update must include the power calculation: `la ln <power> ^ + sa`.
*   **Register Usage:** Use `sr` to save the current top value into a register, and `lr` to restore it later.

```dc
1 sa
7 sn
[
  la ln * sa
  ln 1 - sn
  0 ln >m
] sm
lmx
la p
```

## Verified Working Example (dc)
```dc
1 sa
7 sn
[
  la ln * sa
  ln 1 - sn
  0 ln >m
] sm
lmx
la p
```

## Regression Tests
```json
[
  {
    "name": "dc_factorial_7",
    "expected_last_line": "5040",
    "forbidden_substrings": [
      "5040",
      "7 6 * 5 *"
    ],
    "prompt": "Write a Unix `dc` program (executed via `dc` reading stdin) that computes 7! (7 factorial = 5040) using dc registers and a recursive macro loop (do not hardcode 5040 or multiply 1*2*3*4*5*6*7 literally). Remember: for a product, initialize the accumulator register to 1 (`1 sa`), NOT 0! Print only the final integer with `p`.",
    "runtime": "dc",
    "code": "1 sa\n7 sn\n[\n  la ln * sa\n  ln 1 - sn\n  0 ln >m\n] sm\nlmx\nla p"
  }
]
```
