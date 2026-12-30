---
id: jq-json
title: jq Grouped Aggregation into Sorted Keyed Objects
runtime: jq
version: 1.0.0
updated_at: 2026-12-30T03:07:49Z
trigger: jq filter expressions for grouping JSON arrays (group_by) into a sorted keyed object with sums, conditional balances, counts, or notionals via map + from_entries
anti_trigger: SQLite SQL, Python, sed, dc
verified: true
---

## Core Syntax & Single Canonical Idiom
The canonical pattern for grouping, aggregating, and sorting JSON data into a single keyed object is: `group_by(.key_field) | map({key: .[0].key_field, value: <aggregation>}) | from_entries`. Use `add // 0` for safe summation of numeric arrays. Conditional aggregation uses `map(if .<flag> == "X" then .<val> else -.<val> end) | add // 0` for signed totals.

## Critical Pitfalls to Avoid
Never use `reduce` when the `group_by | map | from_entries` pipeline is applicable, as it risks type errors. Avoid chaining two mutually exclusive `select(...) as $a | select(...) as $b`, as this will always result in an empty array `[]`.

## How to Adapt for New Tasks
*   **Change Grouping Key:** Replace `.key_field` in `group_by(.key_field)` with the desired field name (e.g., `.category`).
*   **Change Aggregation Logic:** Modify the `<aggregation>` block within `map({...})` to calculate new metrics.
*   **Initialize Values:** For simple counts, use `length`. For sums, use `(map(<expr>) | add // 0)`.
*   **Field/Column Names:** Use `.[0].field_name` to access the key value within the group array.

## Verified Working Example (jq)
```jq
group_by(.sym)
| map({
    key: .[0].sym,
    value: {
      net_qty: (map(if .side == "buy" then .qty else -.qty end) | add // 0),
      notional: (map(.qty * .px) | add // 0)
    }
  })
| from_entries
```

## Regression Tests
```json
[
  {
    "name": "jq_trade_aggregation",
    "stdin": [
      {
        "sym": "MSFT",
        "side": "buy",
        "qty": 5,
        "px": 200
      },
      {
        "sym": "AAPL",
        "side": "buy",
        "qty": 10,
        "px": 100
      },
      {
        "sym": "AAPL",
        "side": "sell",
        "qty": 4,
        "px": 110
      },
      {
        "sym": "MSFT",
        "side": "sell",
        "qty": 5,
        "px": 210
      }
    ],
    "expected_json": {
      "AAPL": {
        "net_qty": 6,
        "notional": 1440
      },
      "MSFT": {
        "net_qty": 0,
        "notional": 2050
      }
    },
    "check_key_order": true,
    "prompt": "Write a single `jq` filter expression (not a shell command) that takes a JSON array of objects like `[{\"sym\":\"AAPL\",\"side\":\"buy\",\"qty\":10,\"px\":100}]` and returns a single JSON object whose keys are sorted alphabetically by `sym`, where each value is `{\"net_qty\": <int>, \"notional\": <num>}`. `buy` adds `qty` to `net_qty`, `sell` subtracts `qty`, and `notional` is sum of `qty * px` for both buys and sells.",
    "runtime": "jq",
    "code": "group_by(.sym)\n| map({\n    key: .[0].sym,\n    value: {\n      net_qty: (map(if .side == \"buy\" then .qty else -.qty end) | add // 0),\n      notional: (map(.qty * .px) | add // 0)\n    }\n  })\n| from_entries"
  }
]
```
