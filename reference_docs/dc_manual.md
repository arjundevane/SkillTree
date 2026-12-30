# Unix `dc` (Desk Calculator) — Reference Manual

`dc` is a Reverse-Polish Notation (RPN) arbitrary-precision stack language.
Commands are single characters separated by spaces. Comments start with `#`. NO `for`/`if`/`def` keywords, NO commas, NO `=` assignments.

## Core Commands
- Push numbers separated by spaces: `3 4 +` -> `7`. Negatives use `_` (e.g. `_5`).
- Arithmetic (pops `top`, then `second`): `+` (`second+top`), `-` (`second-top`), `*` (`second*top`), `/` (`second/top`), `%`, `^` (`second^top`).
- Print: `p` prints top of stack with newline (does NOT pop). Use `p` ONLY ONCE at the very end after the loop finishes.
- Registers (`a`..`z`): `sr` pops top and stores into register `r`; `lr` pushes a copy of register `r`.
- Macros: `[code]` pushes a macro string; `sm` stores it in register `m`; `lmx` loads and executes macro `m`.

## Conditional Branching (CRITICAL STACK ORDER!)
Conditionals pop `top` FIRST, then `second`, and execute register `r` if **`top OP second`** is true:
- `0 ln >m` pushes `second=0`, `top=ln`, checks **`ln > 0`** -> calls `m` while `ln > 0`.
- `1 ln >m` checks **`ln > 1`** -> calls `m` while `ln > 1`.
- Never reverse the order! `ln 0 >m` checks `0 > ln` (FALSE for positive `ln`!).

## Canonical Accumulator Loop Skeleton
Choose initial accumulator `<INIT>` and body update `<UPDATE>` carefully:
- **Products / factorials (`1*2*...*N`)**: `<INIT>` = `1` (`1 sa`), `<UPDATE>` = `la ln * sa` (NEVER `0 sa` for products!).
- **Sums of integers (`1+2+...+N`)**: `<INIT>` = `0` (`0 sa`), `<UPDATE>` = `la ln + sa`.
- **Sums of powers (`1^k+2^k+...+N^k`)**: `<INIT>` = `0` (`0 sa`), `<UPDATE>` = `la ln <k> ^ + sa` (e.g. `la ln 2 ^ + sa` for squares, `la ln 3 ^ + sa` for cubes — NEVER leave `la ln * sa` when computing a sum!).

```dc
<INIT> sa
<START_N> sn
[
  <UPDATE>
  ln 1 - sn
  0 ln >m
] sm
lmx
la p
```

## Canonical 2-State Recurrence Loop Skeleton (e.g. Fibonacci F(N))
To iterate `N` steps updating `(a, b) -> (b, a + b)` starting from `F(0)=0, F(1)=1`:
```dc
0 sa
1 sb
<STEPS> sn
[
  la lb + sc
  lb sa
  lc sb
  ln 1 - sn
  0 ln >m
] sm
lmx
la p
```
Trace for `<STEPS>=3`: after 1 step `(a,b)=(1,1)`, after 2 steps `(1,2)`, after 3 steps `(2,3)` -> `la` holds `F(STEPS)`.
