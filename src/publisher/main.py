"""
main.py — dlq_operations Publisher

Implements the publisher layer of the reporting pipeline.

Pipeline:
  Parquet (data/parquet/) → DuckDB (sql/athena_views.sql) → JSON artifacts (artifacts/)

Architecture rules enforced here:
  - Metrics are defined in sql/athena_views.sql, not in this file.
  - This file only executes queries, assembles results, validates, and writes.
  - report_ts and generated_at are each computed once and shared across all artifacts.

In production, this service runs in ECS/Fargate, queries AWS Athena, and writes to S3.

Run: python src/publisher/main.py
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

# Ensure the 'validators' subpackage resolves whether main.py is run directly
# (python src/publisher/main.py) or imported as part of the installed package.
_publisher_dir = os.path.dirname(os.path.abspath(__file__))
if _publisher_dir not in sys.path:
    sys.path.insert(0, _publisher_dir)

import jsonschema

from execution import DuckDBExecutor, AthenaExecutor
from output import LocalArtifactPublisher, S3ArtifactPublisher

from validators import (
    exceptions_schema,
    manifest_schema,
    pipeline_health_failure_types_schema,
    pipeline_health_summary_schema,
    run_history_schema,
    sent_to_udm_lifetime_detail_schema,
    sent_to_udm_recent_detail_30d_schema,
    sent_to_udm_region_summary_schema,
    sent_to_udm_summary_schema,
    sent_to_udm_trend_30d_schema,
    summary_schema,
    top_sites_schema,
    trend_30d_schema,
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PARQUET_PATH   = os.path.join(REPO_ROOT, "data", "parquet", "ccd_failures.parquet")
LOCAL_SQL_PATH = os.path.join(REPO_ROOT, "sql", "local_views.sql")
AWS_SQL_PATH   = os.path.join(REPO_ROOT, "sql", "aws_views.sql")
DASHBOARDS_DIR = os.path.join(REPO_ROOT, "dashboards")
ARTIFACTS_BASE_DIR = os.path.join(REPO_ROOT, "artifacts")

SCHEMA_VERSION = "1.2.0"


# ---------------------------------------------------------------------------
# Publisher factory
# ---------------------------------------------------------------------------

def _create_publisher(output: str):
    """Return the appropriate ArtifactPublisher for *output* mode.

    'local' → LocalArtifactPublisher(ARTIFACTS_BASE_DIR)
    's3'    → S3ArtifactPublisher from ARTIFACT_BUCKET / ARTIFACT_S3_PREFIX env vars.
              Missing ARTIFACT_BUCKET → sys.exit(1).
    """
    if output == "local":
        return LocalArtifactPublisher(ARTIFACTS_BASE_DIR)
    if output == "s3":
        bucket = os.environ.get("ARTIFACT_BUCKET", "")
        if not bucket:
            print(
                "ERROR: ARTIFACT_BUCKET environment variable must be set for --output s3",
                file=sys.stderr,
            )
            sys.exit(1)
        prefix = os.environ.get("ARTIFACT_S3_PREFIX", "")
        return S3ArtifactPublisher(bucket=bucket, prefix=prefix)
    print(f"ERROR: Invalid output '{output}'. Must be 'local' or 's3'.", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# SQL parsing
# ---------------------------------------------------------------------------

def parse_sql_blocks(sql_text: str) -> dict[str, str]:
    """Extract named query blocks from the SQL file.

    Blocks are delimited by:
        -- [block_name]
        ... SQL ...
        -- [end]
    """
    pattern = re.compile(
        r"--\s*\[(?P<name>\w+)\]\s*\n(?P<body>.*?)--\s*\[end\]",
        re.DOTALL,
    )
    blocks = {}
    for match in pattern.finditer(sql_text):
        name = match.group("name").strip()
        body = match.group("body").strip()
        if name != "end":
            blocks[name] = body
    return blocks


def load_dashboard_config(dashboard_id: str) -> dict:
    """Load and return the dashboard config from dashboards/<dashboard_id>/dashboard.json."""
    config_path = os.path.join(DASHBOARDS_DIR, dashboard_id, "dashboard.json")
    if not os.path.exists(config_path):
        print(f"ERROR: Dashboard config not found: {config_path}", file=sys.stderr)
        sys.exit(1)
    with open(config_path, encoding="utf-8") as f:
        return json.load(f)


def validate_required_blocks(blocks: dict[str, str], required_blocks: set[str], sql_path: str) -> None:
    """Fail fast if any required SQL block is missing."""
    missing = required_blocks - blocks.keys()
    if missing:
        missing_list = ", ".join(sorted(missing))
        print(f"ERROR: Missing required SQL blocks in {sql_path}: {missing_list}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Run history index
# ---------------------------------------------------------------------------

def _rebuild_run_history(publisher, generated_at: str, *, client_id: str, env_id: str) -> None:
    """Scan {client_id}/{env_id}/runs/ and rebuild run_history.json via publisher.

    Called at the end of every successful publisher run. Reads all manifest.json
    files under the scoped runs directory, assembles a sorted list of run entries,
    validates against run_history_schema, and writes to the scoped current/ directory.

    On validation failure, logs a warning and returns without writing — dashboard
    artifacts are already committed at this point and should not be invalidated.
    """
    runs = []
    run_prefix = f"{client_id}/{env_id}/runs/"
    manifest_keys = publisher.list_keys(run_prefix, "manifest.json")
    for manifest_key in manifest_keys:
        try:
            m = publisher.read_json(manifest_key)
            # Key structure: {client}/{env}/runs/{run_id}/{dashboard_id}/manifest.json
            parts = manifest_key.rstrip("/").split("/")
            dashboard_id = parts[-2]
            artifact_objects = [
                {
                    "name": filename,
                    "type": filename.replace(".json", ""),
                    "path": f"{client_id}/{env_id}/runs/{m['run_id']}/{dashboard_id}/{filename}",
                }
                for filename in m["artifacts"]
            ]
            runs.append({
                "run_id":         m["run_id"],
                "dashboard_id":   dashboard_id,
                "report_ts":      m["report_ts"],
                "generated_at":   m["generated_at"],
                "status":         m["status"],
                "artifacts":      artifact_objects,
                "schema_version": m["schema_version"],
            })
        except (KeyError, json.JSONDecodeError):
            pass  # Skip malformed or incomplete manifests

    # Sort: run_id descending (most recent first); within same run_id, dashboard_id ascending.
    # Two-sort approach: stable sort on secondary key first, then primary key descending.
    runs.sort(key=lambda r: r["dashboard_id"])
    runs.sort(key=lambda r: r["run_id"], reverse=True)

    run_history = {
        "schema_version": "1.2.0",
        "client_id":      client_id,
        "env_id":         env_id,
        "generated_at":   generated_at,
        "runs":           runs,
    }

    try:
        run_history_schema.validate(run_history)
    except jsonschema.ValidationError as exc:
        print(
            f"WARNING: run_history.json schema validation failed — history not updated: {exc.message}",
            file=sys.stderr,
        )
        return

    history_key = f"{client_id}/{env_id}/current/run_history.json"
    publisher.write_json(history_key, run_history)

    print(f"  history        : {publisher.format_path(history_key)} ({len(runs)} entries)")


# ---------------------------------------------------------------------------
# Platform manifest — global capability registry
# ---------------------------------------------------------------------------

def _rebuild_platform_manifest(publisher, generated_at: str) -> None:
    """Scan all scoped run_history.json files and rebuild platform-manifest.json via publisher.

    Called at the end of every publisher run, after _rebuild_run_history().
    Targets only v1.2.0 scoped histories at {client}/{env}/current/run_history.json —
    root-level legacy files are excluded by the 4-segment key structure check.

    The manifest reflects actual artifact presence, not portal scopes config.
    A scope configured in the portal but not bootstrapped does not appear here.

    Phase 1 note: this function is called once per dashboard during a bootstrap run.
    All calls are idempotent; the overhead is negligible at current scale.
    """
    clients_map: dict[str, dict[str, list]] = {}

    history_keys = publisher.list_keys("", "current/run_history.json")
    for history_key in sorted(history_keys):
        # Key structure: {client}/{env}/current/run_history.json (exactly 4 segments)
        parts = history_key.split("/")
        if len(parts) != 4:
            continue  # skip root-level or non-scoped files
        client_id = parts[0]
        env_id    = parts[1]

        try:
            hist = publisher.read_json(history_key)
            if not isinstance(hist.get("runs"), list):
                continue
        except (json.JSONDecodeError, OSError, Exception):
            continue

        seen: dict[str, dict] = {}
        for run in hist["runs"]:
            dashboard_id = run.get("dashboard_id")
            if not dashboard_id or run.get("status") != "SUCCESS":
                continue
            if dashboard_id not in seen:
                seen[dashboard_id] = {
                    "dashboard_id":   dashboard_id,
                    "latest_run_id":  run["run_id"],
                    "artifact_types": sorted(a["type"] for a in run.get("artifacts", [])),
                }

        dashboards = sorted(seen.values(), key=lambda d: d["dashboard_id"])
        if client_id not in clients_map:
            clients_map[client_id] = {}
        clients_map[client_id][env_id] = dashboards

    clients = [
        {
            "client_id": cid,
            "envs": [
                {"env_id": eid, "dashboards": clients_map[cid][eid]}
                for eid in sorted(clients_map[cid])
            ],
        }
        for cid in sorted(clients_map)
    ]

    manifest = {
        "schema_version": "1.0.0",
        "generated_at":   generated_at,
        "clients":        clients,
    }

    manifest_key = "platform-manifest.json"
    publisher.write_json(manifest_key, manifest)

    scope_count = sum(len(clients_map[c]) for c in clients_map)
    print(f"  platform-manifest: {publisher.format_path(manifest_key)} ({len(clients)} client(s), {scope_count} scope(s))")


# ---------------------------------------------------------------------------
# Dashboard discovery
# ---------------------------------------------------------------------------

def discover_dashboards() -> list[str]:
    """Return sorted list of dashboard IDs found in DASHBOARDS_DIR.

    A valid dashboard directory contains a dashboard.json config file.
    Stays in sync with load_dashboard_config() — both use DASHBOARDS_DIR as
    the canonical source, so no separate dashboard list is needed.
    """
    ids = []
    for name in sorted(os.listdir(DASHBOARDS_DIR)):
        config_path = os.path.join(DASHBOARDS_DIR, name, "dashboard.json")
        if os.path.isfile(config_path):
            ids.append(name)
    return ids


# ---------------------------------------------------------------------------
# Bootstrap metadata writer
# ---------------------------------------------------------------------------

def _write_bootstrap_metadata(publisher, *, client_id: str, env_id: str) -> None:
    """Write _bootstrap.json to {client_id}/{env_id}/_bootstrap.json.

    The portal reads this file to determine whether a scope has been
    bootstrapped and is ready to render.  Shape must match exactly:

        {
            "scopes": {
                "<client_id>": {
                    "<env_id>": {
                        "bootstrapped": true
                    }
                }
            }
        }
    """
    bootstrap_key = f"{client_id}/{env_id}/_bootstrap.json"
    payload = {
        "scopes": {
            client_id: {
                env_id: {
                    "bootstrapped": True,
                }
            }
        }
    }
    publisher.write_json(bootstrap_key, payload)
    print(f"  bootstrap      : {publisher.format_path(bootstrap_key)}")


# ---------------------------------------------------------------------------
# Bootstrap — initialize a full client/env scope
# ---------------------------------------------------------------------------

def bootstrap(*, env: str, client: str | None = None, mode: str = "local", output: str = "local", metadata_only: bool = False) -> None:
    """Initialize a full client/env scope by running all discovered dashboards.

    Uses a shared report_ts so all dashboards produce the same run_id and
    appear as a coherent group in run_history.json.

    Continues past individual dashboard failures and prints a summary at the
    end. Writes _bootstrap.json if at least one dashboard succeeds.
    Exits 0 if all dashboards succeeded, 1 if any failed.

    When metadata_only=True, writes scope metadata files only (_bootstrap.json,
    run_history.json, platform-manifest.json) without executing any dashboards.
    """
    client_id = client or "default"
    env_id    = env

    if metadata_only:
        print(f"Bootstrapping scope {client_id}/{env_id} -- metadata only (no dashboards)")
        publisher = _create_publisher(output)
        generated_at = (
            datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
        )
        _write_bootstrap_metadata(publisher, client_id=client_id, env_id=env_id)
        _rebuild_run_history(publisher, generated_at, client_id=client_id, env_id=env_id)
        _rebuild_platform_manifest(publisher, generated_at)
        print(f"\nMetadata-only bootstrap complete.")
        print(f"  scope          : {client_id}/{env_id}")
        return

    report_ts = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    run_id = re.sub(r"[^a-zA-Z0-9]", "", report_ts)

    dashboards_list = discover_dashboards()
    n = len(dashboards_list)
    print(f"Bootstrapping scope {client_id}/{env_id} -- {n} dashboard(s)  run_id={run_id}")

    # Note: run() calls _rebuild_run_history() at the end of each dashboard.
    # With N dashboards this triggers N rebuilds. All are idempotent and fast
    # for the current dashboard count. Future optimization: add a
    # skip_history_rebuild flag to run() and call _rebuild_run_history() once
    # after the loop.
    results = []
    for i, dashboard_id in enumerate(dashboards_list, start=1):
        print(f"  [{i}/{n}] {dashboard_id} ...")
        try:
            run(report_ts, env=env_id, dashboard=dashboard_id, client=client_id, mode=mode, output=output)
            results.append((dashboard_id, True))
        except SystemExit:
            results.append((dashboard_id, False))

    succeeded = sum(1 for _, ok in results if ok)
    failed    = n - succeeded

    print(f"\nBootstrap complete -- {succeeded}/{n} dashboard(s) succeeded.")
    for dashboard_id, ok in results:
        mark = "OK  " if ok else "FAIL"
        print(f"  {mark} {dashboard_id}")

    publisher = _create_publisher(output)
    history_key = f"{client_id}/{env_id}/current/run_history.json"
    print(f"\n  run_id  : {run_id}")
    print(f"  scope   : {client_id}/{env_id}")
    print(f"  history : {publisher.format_path(history_key)}")

    # Write _bootstrap.json whenever at least one dashboard succeeded.
    # The portal uses this file to recognize the scope as bootstrapped.
    if succeeded > 0:
        _write_bootstrap_metadata(publisher, client_id=client_id, env_id=env_id)

    if failed:
        print(f"\n{failed} dashboard(s) failed. Re-run individually with:")
        for dashboard_id, ok in results:
            if not ok:
                print(
                    f"  publisher run --client {client_id} --env {env_id}"
                    f" --dashboard {dashboard_id}"
                )
        sys.exit(1)


# ---------------------------------------------------------------------------
# Publisher pipeline
# ---------------------------------------------------------------------------

def run(report_ts: str, *, env: str, dashboard: str, client: str | None = None, mode: str = "local", output: str = "local") -> None:
    """Execute the full publish pipeline.

    Args:
        report_ts:  ISO-8601 UTC timestamp anchoring all SQL metric windows.
        env:        Deployment environment (e.g. 'local', 'prod').
        dashboard:  Dashboard identifier to publish (e.g. 'dlq_operations').
        client:     Optional client identifier for multi-client deployments.
        mode:       Execution mode — 'local' uses DuckDB; 'aws' uses Athena.
        output:     Output destination — 'local' writes to filesystem; 's3' writes to S3.
    """
    if mode not in ("local", "aws"):
        print(f"ERROR: Invalid mode '{mode}'. Must be 'local' or 'aws'.", file=sys.stderr)
        sys.exit(1)
    client_id = client or "default"
    env_id    = env

    # Create artifact publisher — validates S3 config early (before any SQL execution).
    publisher = _create_publisher(output)

    print(f"publisher run  env={env_id}  dashboard={dashboard}  client={client_id}")

    # 1. Load dashboard configuration
    config = load_dashboard_config(dashboard)
    required_blocks = set(config["sql_blocks"])
    artifact_list = config["artifacts"]  # drives manifest and current/ copy

    # 2. Validate Parquet source exists (local mode only)
    if mode == "local" and not os.path.exists(PARQUET_PATH):
        print(
            f"ERROR: Parquet file not found: {PARQUET_PATH}\n"
            "Run: python data/generate_fixtures.py",
            file=sys.stderr,
        )
        sys.exit(1)

    # 3. Read and parse SQL — file selection is mode-specific.
    #    local → sql/local_views.sql (DuckDB syntax)
    #    aws   → sql/aws_views.sql   (Athena/Presto syntax)
    sql_path = LOCAL_SQL_PATH if mode == "local" else AWS_SQL_PATH
    with open(sql_path, encoding="utf-8") as f:
        raw_sql = f.read()

    sql_with_ts = raw_sql.replace("{report_ts}", report_ts)
    blocks = parse_sql_blocks(sql_with_ts)
    validate_required_blocks(blocks, required_blocks, sql_path)

    # 4. Create executor and register Parquet table (local mode only)
    if mode == "local":
        executor = DuckDBExecutor()
        executor.run_query(f"CREATE TABLE ccd_failures AS SELECT * FROM read_parquet('{PARQUET_PATH}')")
    else:
        athena_database        = os.environ.get("ATHENA_DATABASE", "")
        athena_output_location = os.environ.get("ATHENA_OUTPUT_LOCATION", "")
        if not athena_database or not athena_output_location:
            print(
                "ERROR: ATHENA_DATABASE and ATHENA_OUTPUT_LOCATION environment variables "
                "must be set for --mode aws",
                file=sys.stderr,
            )
            sys.exit(1)
        executor = AthenaExecutor(
            database=athena_database,
            output_location=athena_output_location,
        )

    # generated_at is fixed once here; every artifact payload uses this same value.
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    # 5. Execute metric queries and assemble artifacts (dashboard-specific).
    #    Each branch produces artifacts_to_write: {filename: payload}.
    #    All metric logic lives in the SQL file; this code only transforms rows.
    if dashboard == "dlq_operations":
        failures_24h = executor.run_query(blocks["failures_last_24h"]).fetchone()[0]
        failures_7d = executor.run_query(blocks["failures_last_7d"]).fetchone()[0]

        top_sites_7d_rows = executor.run_query(blocks["top_sites_by_failures"]).fetchall()
        top_sites_7d = [{"site": row[0], "failures": int(row[1])} for row in top_sites_7d_rows]

        trend_rows = executor.run_query(blocks["trend_30d"]).fetchall()
        trend_days = [{"date": str(row[0]), "failures": int(row[1])} for row in trend_rows]

        top_sites_30d_rows = executor.run_query(blocks["top_sites_30d"]).fetchall()
        top_sites_30d = [{"site": row[0], "failures": int(row[1])} for row in top_sites_30d_rows]

        exceptions_rows = executor.run_query(blocks["exceptions_7d"]).fetchall()
        exceptions = [{"failure_type": row[0], "count": int(row[1])} for row in exceptions_rows]

        summary = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "failures_last_24h": int(failures_24h),
            "failures_last_7d": int(failures_7d),
            "top_sites": top_sites_7d,
        }
        try:
            summary_schema.validate(summary)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: summary.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        trend_30d = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "days": trend_days,
        }
        try:
            trend_30d_schema.validate(trend_30d)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: trend_30d.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        top_sites = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "window_days": 30,
            "sites": top_sites_30d,
        }
        try:
            top_sites_schema.validate(top_sites)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: top_sites.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        exceptions_artifact = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "window_days": 7,
            "exceptions": exceptions,
        }
        try:
            exceptions_schema.validate(exceptions_artifact)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: exceptions.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        artifacts_to_write = {
            "summary.json":    summary,
            "trend_30d.json":  trend_30d,
            "top_sites.json":  top_sites,
            "exceptions.json": exceptions_artifact,
        }

    elif dashboard == "pipeline_health":
        total_docs   = executor.run_query(blocks["pipeline_docs_24h"]).fetchone()[0]
        active_sites = executor.run_query(blocks["pipeline_active_sites_24h"]).fetchone()[0]
        latest_event = executor.run_query(blocks["pipeline_latest_event"]).fetchone()[0]
        ft_rows      = executor.run_query(blocks["pipeline_failures_by_type_24h"]).fetchall()
        failure_types_list = [{"failure_type": r[0], "count": int(r[1])} for r in ft_rows]

        ph_summary = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "total_documents_last_24h": int(total_docs),
            "active_sites_last_24h": int(active_sites),
            "latest_event_timestamp": str(latest_event),
        }
        try:
            pipeline_health_summary_schema.validate(ph_summary)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: summary.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        ph_failure_types = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": generated_at,
            "report_ts": report_ts,
            "window_days": 1,
            "failure_types": failure_types_list,
        }
        try:
            pipeline_health_failure_types_schema.validate(ph_failure_types)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: failure_types.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        artifacts_to_write = {
            "summary.json":       ph_summary,
            "failure_types.json": ph_failure_types,
        }

    elif dashboard == "sent_to_udm":
        if mode == "local":
            udm_parquet_path = os.path.join(REPO_ROOT, "data", "parquet", "ccd_sent_to_udm.parquet")
            if not os.path.exists(udm_parquet_path):
                print(
                    f"ERROR: Parquet file not found: {udm_parquet_path}\n"
                    "Run: python data/generate_fixtures.py",
                    file=sys.stderr,
                )
                sys.exit(1)
            executor.run_query(
                f"CREATE TABLE ccd_sent_to_udm AS SELECT * FROM read_parquet('{udm_parquet_path}')"
            )

        # sent_to_udm_summary returns a single row with 7 columns.
        # Column order matches the SQL contract in sql/athena_views.sql — do not reorder.
        # 0: total_regions_active  1: total_sites_active  2: total_ccds_sent
        # 3: earliest_event_ts     4: latest_event_ts
        # 5: regions_active_30d    6: sites_active_30d
        summary_row = executor.run_query(blocks["sent_to_udm_summary"]).fetchone()
        udm_summary = {
            "schema_version":       SCHEMA_VERSION,
            "generated_at":         generated_at,
            "report_ts":            report_ts,
            "total_regions_active": int(summary_row[0]),
            "total_sites_active":   int(summary_row[1]),
            "total_ccds_sent":      int(summary_row[2]),
            "earliest_event_ts":    str(summary_row[3]),
            "latest_event_ts":      str(summary_row[4]),
            "regions_active_30d":   int(summary_row[5]),
            "sites_active_30d":     int(summary_row[6]),
        }
        try:
            sent_to_udm_summary_schema.validate(udm_summary)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: summary.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        region_rows = executor.run_query(blocks["sent_to_udm_region_summary"]).fetchall()
        udm_region_summary = {
            "schema_version": SCHEMA_VERSION,
            "generated_at":   generated_at,
            "report_ts":      report_ts,
            "regions": [
                {
                    "region":     row[0],
                    "site_count": int(row[1]),
                    "ccd_count":  int(row[2]),
                    "first_seen": str(row[3]),
                    "last_seen":  str(row[4]),
                }
                for row in region_rows
            ],
        }
        try:
            sent_to_udm_region_summary_schema.validate(udm_region_summary)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: region_summary.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        trend_rows = executor.run_query(blocks["sent_to_udm_trend_30d"]).fetchall()
        udm_trend_30d = {
            "schema_version": SCHEMA_VERSION,
            "generated_at":   generated_at,
            "report_ts":      report_ts,
            "days": [{"date": str(row[0]), "ccd_count": int(row[1])} for row in trend_rows],
        }
        try:
            sent_to_udm_trend_30d_schema.validate(udm_trend_30d)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: trend_30d.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        lifetime_rows = executor.run_query(blocks["sent_to_udm_lifetime_detail"]).fetchall()
        udm_lifetime_detail = {
            "schema_version": SCHEMA_VERSION,
            "generated_at":   generated_at,
            "report_ts":      report_ts,
            "rows": [
                {
                    "region":     row[0],
                    "site":       row[1],
                    "ccd_count":  int(row[2]),
                    "first_seen": str(row[3]),
                    "last_seen":  str(row[4]),
                }
                for row in lifetime_rows
            ],
        }
        try:
            sent_to_udm_lifetime_detail_schema.validate(udm_lifetime_detail)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: lifetime_detail.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        recent_rows = executor.run_query(blocks["sent_to_udm_recent_detail_30d"]).fetchall()
        udm_recent_detail_30d = {
            "schema_version": SCHEMA_VERSION,
            "generated_at":   generated_at,
            "report_ts":      report_ts,
            "window_days":    30,
            "rows": [
                {
                    "region":         row[0],
                    "site":           row[1],
                    "ccd_count":      int(row[2]),
                    "first_seen_30d": str(row[3]),
                    "last_seen_30d":  str(row[4]),
                }
                for row in recent_rows
            ],
        }
        try:
            sent_to_udm_recent_detail_30d_schema.validate(udm_recent_detail_30d)
        except jsonschema.ValidationError as exc:
            print(f"ERROR: recent_detail_30d.json schema validation failed: {exc.message}", file=sys.stderr)
            sys.exit(1)

        artifacts_to_write = {
            "summary.json":           udm_summary,
            "region_summary.json":    udm_region_summary,
            "trend_30d.json":         udm_trend_30d,
            "lifetime_detail.json":   udm_lifetime_detail,
            "recent_detail_30d.json": udm_recent_detail_30d,
        }

    else:
        print(f"ERROR: No artifact assembler for dashboard '{dashboard}'", file=sys.stderr)
        sys.exit(1)

    executor.close()

    # Derive run_id from report_ts — strip non-alphanumeric characters.
    # e.g. "2026-03-07T22:49:59Z" → "20260307T224959Z"
    run_id = re.sub(r"[^a-zA-Z0-9]", "", report_ts)
    run_prefix     = f"{client_id}/{env_id}/runs/{run_id}/{dashboard}"
    current_prefix = f"{client_id}/{env_id}/current/{dashboard}"

    # 6. Build and validate manifest.json (artifact list sourced from dashboard config)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "generated_at": generated_at,
        "report_ts": report_ts,
        "status": "SUCCESS",
        "artifacts": artifact_list,
    }
    try:
        manifest_schema.validate(manifest)
    except jsonschema.ValidationError as exc:
        print(f"ERROR: manifest.json schema validation failed: {exc.message}", file=sys.stderr)
        sys.exit(1)

    # 7. Write artifacts to the versioned run folder (payload artifacts first, manifest last).
    for filename, payload in artifacts_to_write.items():
        publisher.write_json(f"{run_prefix}/{filename}", payload)
    publisher.write_json(f"{run_prefix}/manifest.json", manifest)

    # 8. Write current/ copies so the portal reads stable URLs.
    for filename, payload in artifacts_to_write.items():
        publisher.write_json(f"{current_prefix}/{filename}", payload)
    publisher.write_json(f"{current_prefix}/manifest.json", manifest)

    # 9. Report
    print("Publisher complete.")
    print(f"  dashboard      : {dashboard}")
    print(f"  run_id         : {run_id}")
    print(f"  report_ts      : {report_ts}")
    print(f"  generated_at   : {generated_at}")
    print(f"  artifacts      : {list(artifacts_to_write.keys())}")
    print(f"  run folder     : {publisher.format_path(run_prefix)}")
    print(f"  current folder : {publisher.format_path(current_prefix)}")

    # 10. Rebuild run history index.
    _rebuild_run_history(publisher, generated_at, client_id=client_id, env_id=env_id)

    # 11. Rebuild global platform manifest.
    # Called once per dashboard; during bootstrap this triggers N rebuilds (one per dashboard).
    # All rebuilds are idempotent and fast at current scale. See bootstrap() for future
    # optimization note.
    _rebuild_platform_manifest(publisher, generated_at)


if __name__ == "__main__":
    # Compute report_ts once for the entire run.
    # All SQL metric windows and all artifact timestamps are anchored to these values.
    report_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    run(report_ts, env="local", dashboard="dlq_operations", client="default")
