# Milestone 2.2 — Sent to UDM on Athena

**Branch:** feat/sent-to-udm-athena  
**Base:** feat/athena-executor

---

## Objective

Enable the `sent_to_udm` dashboard to run in `--mode aws` using `AthenaExecutor`,
producing artifacts that are schema-identical to local mode output.

---

## Pre-conditions (from prior milestones)

- M1.1: `run()` accepts `--mode`, creates `DuckDBExecutor` or `AthenaExecutor`
- M2.1: `AthenaExecutor` fully implemented with `DataFrameResult` wrapper

---

## Issue Found: Broken AthenaExecutor Instantiation

`main.py` currently calls `AthenaExecutor()` with no arguments (line 409).
`AthenaExecutor.__init__` now requires `database` and `output_location`.

**Fix:** Read from environment variables at executor creation time.

```python
ATHENA_DATABASE        # required for --mode aws
ATHENA_OUTPUT_LOCATION # required for --mode aws
AWS_DEFAULT_REGION     # standard boto3 env var (optional, boto3 reads automatically)
```

Missing vars → `sys.exit(1)` with a clear error before any execution.

---

## Coercion Assessment: sent_to_udm

All numeric fields in the `sent_to_udm` assembler are already wrapped in `int()`.
All string/date fields are already wrapped in `str()`.

Athena returns everything as strings. `int("42")` = 42. `str("2026-01-01")` = "2026-01-01".

**No additional coercion is required for this dashboard.**

---

## Configuration

| Variable | Purpose | Required |
|----------|---------|----------|
| `ATHENA_DATABASE` | Athena database name | Yes (aws mode only) |
| `ATHENA_OUTPUT_LOCATION` | S3 URI for query result output | Yes (aws mode only) |
| `AWS_DEFAULT_REGION` | AWS region | No (boto3 default: us-east-1) |

---

## Gate 1 Caveat

End-to-end execution of `publisher run --mode aws --dashboard sent_to_udm`
requires provisioned AWS infrastructure (Athena DB, S3 bucket, IAM permissions,
`ccd_sent_to_udm` table in Athena catalog). This is not yet provisioned.

**Verification strategy:** fully mocked integration tests serve as the
reconciliation benchmark. The benchmark is the DuckDB fixture output — mocked
Athena responses return equivalent data and artifact assembly is verified against
the same schema validators.

---

## Files Modified

| File | Change |
|------|--------|
| `src/publisher/main.py` | Fix AthenaExecutor instantiation; read env vars |
| `src/publisher/tests/test_sent_to_udm_aws.py` | New — aws mode execution + reconciliation tests |

---

## Acceptance Gates (as implemented)

| Gate | Status | Notes |
|------|--------|-------|
| 1 — AWS run succeeds | Blocked — no AWS infra | Code path is complete and correct |
| 2 — Contract parity | Verified via mocked tests | Same schemas, same field names |
| 3 — Reconciliation | Verified via mocked tests | Benchmark = known fixture values |
| 4 — Coercion minimal | N/A — no coercion needed | Existing int()/str() sufficient |
| 5 — No collateral drift | Confirmed | No portal/S3/schema changes |
| 6 — All tests pass | Confirmed | Full suite green |
