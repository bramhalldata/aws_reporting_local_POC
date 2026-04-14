# AWS Reporting Platform — Worktree Execution Plan

## Author: David Harris
## Purpose: Structured worktree strategy for phased implementation using Claude Code

---

# Strategy

> **One worktree per milestone → tightly scoped changes → clean merges → zero drift**

---

# Worktree Plan Table

| Milestone | Branch / Worktree Name | Primary Scope | Allowed Files / Areas | Out of Scope | Acceptance Gates |
|---|---|---|---|---|---|
| 1.1 | feat/execution-abstraction | Execution abstraction + CLI mode | src/publisher/, execution/, CLI, tests | portal/, SQL logic, schemas, S3 | Local unchanged; AWS initializes; no direct DuckDB; tests pass |
| 2.1 | feat/athena-executor | Athena query execution | execution/athena_executor.py, config, tests | portal, schemas, dashboards | Athena query runs; schema matches; logs query_id/duration |
| 2.2 | feat/sent-to-udm-athena | AWS enablement for Sent to UDM | sql/, publisher wiring, validators | portal redesign, SQS work | AWS run succeeds; artifacts match local; metrics reconcile |
| 3.1 | feat/s3-artifact-publishing | S3 artifact output | publisher output modules, config | portal, SQL, dashboard logic | S3 paths correct; run_history valid; local unchanged |
| 4.1 | feat/aws-portal-hosting | Deploy portal to AWS | portal/, deploy config | publisher, SQL, schemas | Portal loads via URL; reads S3 artifacts |
| 4.2 | feat/multi-client-routing-validation | Routing hardening | portal/src/, routing logic | publisher logic | No cross-client leakage; routing works |
| 5.1 | feat/sqs-pressure-contract-fixtures | Define SQS contract + fixtures | sql/, data/, validators | AWS, UI | Schema valid; fixtures reproducible |
| 5.2 | feat/sqs-pressure-local-sql | Local SQL implementation | sql/, publisher logic | AWS, UI | Local run succeeds; matches Excel logic |
| 5.3 | feat/sqs-pressure-local-ui | Portal UI for SQS | portal/src/dashboards/ | publisher, AWS | UI renders correctly; trends/tables visible |
| 6.1 | feat/sqs-pressure-athena | AWS SQS implementation | sql/, publisher | UI changes, auth | AWS output matches local; reconciles to Excel |
| 7.1 | feat/scheduling-eventbridge | Scheduled runs | infra, scripts | portal, dashboards | Scheduled jobs run successfully |
| 7.2 | feat/auth-cognito | Authentication | portal/, auth config | SQL, dashboards | Client isolation enforced |
| 7.3 | feat/export-layer | CSV export | portal/, export logic | auth changes | Exports match UI |
| 7.4 | feat/alerting-thresholds | Alerts | scheduler, notifications | portal redesign | Alerts trigger correctly |

---

# Execution Order

1. execution-abstraction
2. athena-executor
3. sent-to-udm-athena
4. s3-artifact-publishing
5. aws-portal-hosting
6. routing-validation
7. sqs-pressure-contract
8. sqs-pressure-local-sql
9. sqs-pressure-local-ui
10. sqs-pressure-athena
11. scheduling
12. auth
13. export
14. alerting

---

# Operating Rules

- One milestone per worktree
- Do not merge until acceptance gates pass
- Always branch from latest base
- Prevent scope creep
- Enforce schema consistency
