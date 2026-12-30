# SQLite 3 — JSON1 & `WITH RECURSIVE` CTE Reference

SQLite runs standalone queries via `sqlite3 :memory:` with default pipe-delimited output (`col1|col2`). No external tables are needed when parsing a JSON literal.

## Parsing JSON Arrays with `json_each`
`json_each(json_text)` is a table-valued function that emits one row per element of a JSON array (or key-value pair of a JSON object).
Columns returned by `json_each`:
- `key`: array index (0, 1, 2, ...) or object key
- `value`: the JSON element itself (for an array of objects, `value` is a JSON object string!)
- `type`: `'null'`, `'true'`, `'false'`, `'integer'`, `'real'`, `'text'`, `'array'`, `'object'`

**CRITICAL:** `json_each` does NOT automatically create columns named after JSON object fields! You MUST extract fields from `value` using `json_extract(value, '$.field')` or the arrow operator `value ->> '$.field'` (which returns unwrapped SQL types: integer/text/null):
```sql
SELECT
  json_extract(value, '$.id') AS id,
  json_extract(value, '$.parent') AS parent,
  json_extract(value, '$.name') AS name
FROM json_each('[{"id":1,"parent":null,"name":"root"}]')
```

## `WITH RECURSIVE` Rules in SQLite (CRITICAL!)
1. **Single recursive reference rule:** Inside the recursive term (after `UNION ALL`), the recursive CTE name may appear **AT MOST ONCE** in the `FROM`/`JOIN` clauses — NEVER join the recursive CTE to itself (`FROM tree t JOIN tree t2` causes `Parse error: multiple references to recursive table`) and NEVER reference it in a subquery!
2. **Separate base data into a non-recursive CTE first:** Always put the `json_each(...)` parsing into a regular CTE (e.g., `nodes AS (...)`), then define the recursive CTE joining `cte` to `nodes`:
```sql
WITH RECURSIVE
  items AS (
    SELECT
      json_extract(value, '$.id') AS id,
      json_extract(value, '$.parent') AS parent,
      json_extract(value, '$.label') AS label
    FROM json_each('<json_array_literal>')
  ),
  walk(id, full_path) AS (
    SELECT id, label
    FROM items
    WHERE parent IS NULL
    UNION ALL
    SELECT i.id, w.full_path || '/' || i.label
    FROM items i
    JOIN walk w ON i.parent = w.id
  )
SELECT id, full_path
FROM walk
ORDER BY id;
```
3. **String concatenation:** SQLite uses `||` (NOT `CONCAT` or `+`).
4. **NULL comparison:** Always use `IS NULL` / `IS NOT NULL` (never `= NULL`).
5. **Recursive aggregates / depth:** Carry `depth` (`0` in base case, `w.depth + 1` in recursive case) or running totals (`amount` in base case, `w.total + i.amount` in recursive case) as explicit columns in the recursive CTE.
