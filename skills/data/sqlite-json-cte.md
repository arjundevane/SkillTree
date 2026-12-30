---
id: sqlite-json-cte
title: SQLite JSON1 (json_each) & WITH RECURSIVE Tree CTEs
runtime: sqlite3
version: 1.0.0
updated_at: 2026-12-30T03:08:26Z
trigger: SQLite SQL queries parsing literal JSON arrays with json_each / json_extract and WITH RECURSIVE hierarchical CTEs (paths, depths, running totals)
anti_trigger: jq, sed, dc, Python
verified: true
---

## Core Syntax & Single Canonical Idiom
The canonical pattern for traversing JSON structures in SQLite is a two-stage CTE approach. First, use `json_each(json_literal)` to flatten the array into a base CTE (`items`), extracting fields using `json_extract(value, '$.field')`. Second, define the recursive CTE (`walk`) which starts with the root nodes (where `parent IS NULL`) and recursively joins the CTE back to the base `items` CTE using `UNION ALL`. String concatenation must use `||`.

## Critical Pitfalls to Avoid
Never join the recursive CTE to itself within the recursive term. Always isolate the initial `json_each` parsing into a non-recursive CTE before defining the recursive traversal. Use `IS NULL` for null checks; never use `= NULL`.

## How to Adapt for New Tasks
*   **Change Field Extraction:** Replace `json_extract(value, '$.field')` with the desired field path (e.g., `$.data.value`).
*   **Modify Base Case:** Change the initial `WHERE` clause in the recursive CTE to filter for different starting conditions (e.g., `WHERE parent IS NOT NULL` if starting mid-tree).
*   **Arithmetic/Power:** Use standard SQL operators (`+`, `*`, `POWER(x, y)`) within the recursive step to accumulate values or calculate depth.
*   **Column Renaming:** Rename output columns in the final `SELECT` statement; the CTE structure remains fixed.

## Verified Working Example (sqlite3)
```sqlite3
WITH RECURSIVE
  items AS (
    SELECT
      json_extract(value, '$.id') AS id,
      json_extract(value, '$.parent') AS parent,
      json_extract(value, '$.name') AS name
    FROM json_each('[{"id":1,"parent":null,"name":"root"},{"id":2,"parent":1,"name":"eng"},{"id":3,"parent":1,"name":"sales"},{"id":4,"parent":2,"name":"ml"}]')
  ),
  walk(id, full_path) AS (
    SELECT id, name AS full_path
    FROM items
    WHERE parent IS NULL
    UNION ALL
    SELECT i.id, w.full_path || '/' || i.name
    FROM items i
    JOIN walk w ON i.parent = w.id
  )
SELECT id, full_path
FROM walk
ORDER BY id;
```

## Regression Tests
```json
[
  {
    "name": "sqlite_json_tree_paths",
    "expected_lines": [
      "1|root",
      "2|root/eng",
      "3|root/sales",
      "4|root/eng/ml"
    ],
    "prompt": "Write a single SQLite query (run via `sqlite3 :memory:`) with no external tables that parses the literal JSON `'[{\"id\":1,\"parent\":null,\"name\":\"root\"},{\"id\":2,\"parent\":1,\"name\":\"eng\"},{\"id\":3,\"parent\":1,\"name\":\"sales\"},{\"id\":4,\"parent\":2,\"name\":\"ml\"}]'` using `json_each` and a `WITH RECURSIVE` CTE, and outputs `id` and full `/` path ordered by `id` (e.g. `4|root/eng/ml`).",
    "runtime": "sqlite3",
    "code": "WITH RECURSIVE\n  items AS (\n    SELECT\n      json_extract(value, '$.id') AS id,\n      json_extract(value, '$.parent') AS parent,\n      json_extract(value, '$.name') AS name\n    FROM json_each('[{\"id\":1,\"parent\":null,\"name\":\"root\"},{\"id\":2,\"parent\":1,\"name\":\"eng\"},{\"id\":3,\"parent\":1,\"name\":\"sales\"},{\"id\":4,\"parent\":2,\"name\":\"ml\"}]')\n  ),\n  walk(id, full_path) AS (\n    SELECT id, name AS full_path\n    FROM items\n    WHERE parent IS NULL\n    UNION ALL\n    SELECT i.id, w.full_path || '/' || i.name\n    FROM items i\n    JOIN walk w ON i.parent = w.id\n  )\nSELECT id, full_path\nFROM walk\nORDER BY id;"
  }
]
```
