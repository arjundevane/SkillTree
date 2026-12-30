# `jq` 1.7 — Reference Manual (Opinionated Grouping & Aggregation)

A `jq` filter expression is passed directly to `jq '<filter>'` (NOT a shell command; NEVER include `jq`, quotes around the filter, or bash).

## Core Rules
- `.` is the current JSON value. NEVER write `$.` or `$.[]` (`$` is ONLY for named variables).
- `.[]` streams array elements.
- `map(f)` transforms every element of an array and returns an array.
- `add // 0` sums an array of numbers safely (returns `0` if empty).
- `length` returns the number of elements in an array.
- `if COND then A else B end` is a conditional expression (always include `else` and `end`).

## Canonical Pattern: Group Array into Sorted Keyed Object
**ALWAYS use `group_by(.key_field) | map({key: ..., value: ...}) | from_entries`!**
- `group_by(.field)` automatically sorts groups alphabetically by `.field` and produces an array of group arrays `[[...], [...]]`.
- Inside `map(...)`, `.` is ONE group array (all objects sharing the same `.field`):
  - The group key is `.[0].<field>`.
  - Group count is `length`.
  - Unconditional sum of an expression is `(map(<expr>) | add // 0)`.
  - Conditional signed sum is `(map(if .<flag> == "<pos>" then .<val> else -.<val> end) | add // 0)`.
- `from_entries` turns `[{"key": k, "value": v}, ...]` into a single JSON object `{ "<k>": <v>, ... }` preserving sorted key order!

```jq
group_by(.category)
| map({
    key: .[0].category,
    value: {
      count: length,
      net: (map(if .kind == "in" then .amt else -.amt end) | add // 0),
      gross: (map(.amt * .weight) | add // 0)
    }
  })
| from_entries
```

## Critical Pitfalls
- **NEVER use `reduce`** when `group_by | map(...) | from_entries` solves the task—`reduce` easily breaks object types (`Cannot index number with string`).
- **NEVER chain two mutually exclusive `select(...) as $a | select(...) as $b`**—that drops every item and returns `[]`.
