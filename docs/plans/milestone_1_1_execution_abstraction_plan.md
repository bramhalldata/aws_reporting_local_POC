# Milestone 1.1 — Execution Abstraction

**Branch:** feat/execution-abstraction  
**Base:** feature/dashboard-plugin-architecture

---

## Objective

Implement a pluggable execution layer for the publisher that cleanly separates query
execution from dashboard logic, introducing support for:

- `--mode local` (existing DuckDB behavior)
- `--mode aws` (stub only)

WITHOUT changing any existing functionality or artifact outputs.

---

## Required Design

### 1. Create Execution Interface

File: `src/publisher/execution/base.py`

```python
class QueryExecutor:
    def run_query(self, sql: str, params: dict | None = None):
        raise NotImplementedError
```

### 2. Implement DuckDBExecutor

File: `src/publisher/execution/duckdb_executor.py`

- Move ALL existing DuckDB execution logic into this class
- Must fully preserve current behavior
- No logic changes — only relocation/refactor

### 3. Implement AthenaExecutor (Stub Only)

File: `src/publisher/execution/athena_executor.py`

- `run_query()` raises: `NotImplementedError("Athena execution not yet implemented")`
- No real AWS logic

### 4. Add CLI Flag

`publisher run --mode local|aws`

- Default = `local`
- Validate input; fail cleanly on invalid values

### 5. Wire Executor into Publisher

- Replace ALL direct DuckDB usage with `executor.run_query(...)`
- Executor selected based on `--mode`

---

## Hard Constraints

- Do NOT modify: `sql/`, artifact schemas, JSON structure, `portal/`, S3 logic
- Do NOT introduce new dependencies
- Do NOT change output values, file structure, or run behavior

---

## Allowed Files

- `src/publisher/**`
- New directory: `src/publisher/execution/`
- Tests related to publisher execution

---

## Acceptance Gates

1. `publisher run --mode local` behaves EXACTLY as before
2. `publisher run --mode aws` does not crash on startup; fails only when query executes
3. No direct DuckDB usage remains outside `DuckDBExecutor`
4. All existing tests pass
5. New tests: executor selection, invalid mode handling
6. Zero changes to artifact outputs

---

## Required Tests

- Default mode = local
- Invalid mode raises error
- Executor selection works correctly
- AWS mode raises expected NotImplementedError

---

## Files Created / Modified

| File | Action |
|------|--------|
| `src/publisher/execution/__init__.py` | Create |
| `src/publisher/execution/base.py` | Create |
| `src/publisher/execution/duckdb_executor.py` | Create |
| `src/publisher/execution/athena_executor.py` | Create |
| `src/publisher/tests/test_execution.py` | Create |
| `src/publisher/cli.py` | Modify — add `--mode` flag |
| `src/publisher/main.py` | Modify — accept mode, use executor |
