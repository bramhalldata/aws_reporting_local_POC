# Milestone 2.1 — Athena Executor

**Branch:** feat/athena-executor  
**Base:** feat/execution-abstraction

---

## Objective

Replace the AthenaExecutor stub with a real implementation that submits SQL to AWS
Athena, polls for completion, retrieves results, and returns them through the
existing M1.1 execution interface.

---

## Architectural Decision: DataFrameResult Wrapper

The M2.1 plan specifies `pandas.DataFrame` as the return type, but M1.1 established
a `run_query()` interface whose callers use `.fetchone()` and `.fetchall()`.

**Resolution:** `DataFrameResult` — a thin wrapper over a DataFrame that adapts it
to the `.fetchone()` / `.fetchall()` contract. `AthenaExecutor.run_query()` returns
`DataFrameResult`. The interface from M1.1 is unchanged; `main.py` is untouched.

```
AthenaExecutor.run_query()
  → submits SQL to Athena
  → polls until SUCCEEDED / FAILED / CANCELLED
  → fetches rows via get_query_results (paginated)
  → builds pandas DataFrame
  → wraps in DataFrameResult
  → returns DataFrameResult
```

---

## New Dependencies

- `pandas>=2.0.0`
- `boto3>=1.26.0`

Both added to `requirements.txt` and `pyproject.toml`.

---

## Configuration

Passed via constructor — no config framework:

```python
AthenaExecutor(
    database="my_db",
    output_location="s3://my-bucket/athena-results/",
    region_name="us-east-1",       # default
    poll_interval=1.5,             # seconds between polls
    timeout=300.0,                  # max wait before TimeoutError
)
```

---

## Execution Flow

```
start_query_execution
  → poll get_query_execution until terminal state
      SUCCEEDED → fetch results
      FAILED / CANCELLED → raise RuntimeError(state + reason)
      elapsed > timeout → raise TimeoutError
  → paginate get_query_results
  → build DataFrame (columns from ColumnInfo metadata)
  → log query_execution_id, elapsed seconds, row count
  → return DataFrameResult(df)
```

---

## Data Types

Athena `get_query_results` returns all values as strings (`VarCharValue`).
`main.py` wraps scalar results in `int()` or `str()` — both work with string inputs.
Raw string values are acceptable for M2.1; type inference can be added in M2.2 if
reconciliation reveals mismatches.

---

## Error Handling

| Condition | Behaviour |
|-----------|-----------|
| Query FAILED | `RuntimeError("Athena query <id> FAILED: <reason>")` |
| Query CANCELLED | `RuntimeError("Athena query <id> CANCELLED: <reason>")` |
| Timeout | `TimeoutError("Athena query <id> timed out after Ns")` |
| Empty result | Empty DataFrame → `DataFrameResult` with empty `.fetchall()` |

---

## Logging

Per query (Python `logging` module, level INFO):

```
Athena query completed: id=<qid> elapsed=<N.NN>s rows=<N>
```

---

## Files Created / Modified

| File | Action |
|------|--------|
| `src/publisher/execution/athena_executor.py` | Replace stub with full implementation |
| `src/publisher/tests/test_athena_executor.py` | New — mocked boto3 tests |
| `requirements.txt` | Add pandas, boto3 |
| `pyproject.toml` | Add pandas, boto3 |

---

## Acceptance Gates

1. `AthenaExecutor("db", "s3://...").run_query("SELECT 1")` returns DataFrameResult
2. `.fetchone()` returns a tuple; `.fetchall()` returns list of tuples
3. Failed query raises RuntimeError with Athena error message
4. Timeout raises TimeoutError
5. Empty result returns empty DataFrameResult (no exception)
6. Log line includes query_execution_id, elapsed, row count
7. DuckDBExecutor and all existing tests unchanged
