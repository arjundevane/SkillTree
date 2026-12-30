# macOS BSD `sed` — Reference Manual (Pure `sed -f` Scripts)

A `sed` script run via `sed -f script.sed` contains ONLY `sed` commands, one per line.
NEVER include `#!/bin/sed`, `if`, `[`, `$1`, bash syntax, or empty labels (`:`).

## Buffers & Auto-Print Rule
- **Pattern space:** Current line (auto-printed at end of cycle unless `-n` or `d`/`D` runs).
- **Hold space:** Persistent buffer across lines (starts empty).
- **Auto-print trap:** Without `-n`, `sed` ALWAYS prints pattern space at the end of the cycle unless `d` ran. NEVER add `p` or `$p` after `$!d` (that prints twice!).
- **Line-1 trap:** If you use hold space, `h` MUST run on line 1 too (NEVER wrap `h` inside `1!{...}` or line 1 is lost!).

## Pattern 1: Hold-Space Line Reversal (Prepend each line before hold space)
Exact 3-line BSD `sed` idiom:
```sed
1!G
h
$!d
```
How it works:
- `1!G`: On lines 2+, append `\n` + hold space after the current line in pattern space.
- `h`: Copy the combined pattern space back into hold space (runs on ALL lines including line 1!).
- `$!d`: Delete pattern space on every line except the last; on the last line `$`, `sed` auto-prints the reversed buffer once.

## Pattern 2: Sliding 2-Line Window (`$!N`, `P`, `D`) for Adjacent-Line Deduplication (`uniq`)
Exact 3-line BSD `sed` idiom:
```sed
$!N
/^\(.*\)\n\1$/!P
D
```
How it works:
- `$!N`: On every line except the last, append `\n` + the next input line to pattern space (`line1\nline2`).
- `/^\(.*\)\n\1$/!P`: If line 1 and line 2 are NOT identical (`!` negates the match), print line 1 (`P` prints up to the first `\n`).
- `D`: Delete line 1 (up to and including `\n`) and restart the script from the top with line 2 still in pattern space.

## Pattern 3: Hold-Space Line Filtering + Reversal or Transformation
Combine a line filter (e.g. `/^$/d` to drop blank lines, or `s/old/new/g`) BEFORE `1!G` / `h` / `$!d`—remember that if the last line could be deleted by a filter, or when modifying lines before reversing, run the `s///` substitution BEFORE `1!G`!
