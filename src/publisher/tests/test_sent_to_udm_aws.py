"""
test_sent_to_udm_aws.py — Milestone 2.2 tests for sent_to_udm in AWS mode.

All Athena calls are mocked. No real AWS connection required.

Benchmark: DuckDB local fixture output (contexture/prod run from 2026-04-14):
  total_regions_active=4, total_sites_active=6, total_ccds_sent=300
  regions: AZ(87), CO(67), UNKNOWN(54), WS(92)

Test categories:
  1. AWS mode execution — sent_to_udm runs end-to-end with mocked AthenaExecutor
  2. Schema parity       — AWS artifacts pass the same validators as local artifacts
  3. Reconciliation      — key metric values match benchmark
  4. Configuration       — missing env vars cause clear error
  5. Regression          — local mode and all prior tests still pass
"""

import sys
import os
import json
import unittest
import tempfile
import shutil
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main as publisher_main
from execution.athena_executor import DataFrameResult
import pandas as pd


# ---------------------------------------------------------------------------
# Benchmark values from local fixture run (contexture/prod, 2026-04-14)
# Used as the reconciliation reference for mocked AWS responses.
# ---------------------------------------------------------------------------

BENCHMARK = {
    "total_regions_active": 4,
    "total_sites_active":   6,
    "total_ccds_sent":      300,
    "regions_active_30d":   0,
    "sites_active_30d":     0,
    "regions": [
        {"region": "AZ",      "site_count": 2, "ccd_count": 87},
        {"region": "CO",      "site_count": 1, "ccd_count": 67},
        {"region": "UNKNOWN", "site_count": 1, "ccd_count": 54},
        {"region": "WS",      "site_count": 2, "ccd_count": 92},
    ],
    "trend_total_ccd_count": 300,   # sum across all trend days should equal total
}


# ---------------------------------------------------------------------------
# Helpers — build DataFrameResult objects that mimic AthenaExecutor output
# ---------------------------------------------------------------------------

def _df_result(columns, rows):
    """Build a DataFrameResult from column names and string rows (as Athena returns)."""
    df = pd.DataFrame([[str(v) for v in row] for row in rows], columns=columns)
    return DataFrameResult(df)


def _make_mock_executor():
    """Return a MagicMock that mimics AthenaExecutor responses for sent_to_udm."""
    mock = MagicMock()

    # sent_to_udm_summary — single row, 7 columns
    summary_result = _df_result(
        ["total_regions_active", "total_sites_active", "total_ccds_sent",
         "earliest_event_ts", "latest_event_ts", "regions_active_30d", "sites_active_30d"],
        [[4, 6, 300,
          "2026-01-06 11:18:52-05:00", "2026-03-07 01:07:46-05:00",
          0, 0]],
    )

    # sent_to_udm_region_summary — 4 regions
    region_result = _df_result(
        ["region", "site_count", "ccd_count", "first_seen", "last_seen"],
        [
            ["AZ",      2, 87, "2026-01-06 23:59:14-05:00", "2026-03-07 01:07:46-05:00"],
            ["CO",      1, 67, "2026-01-06 11:18:52-05:00", "2026-03-06 07:22:32-05:00"],
            ["UNKNOWN", 1, 54, "2026-01-06 22:54:37-05:00", "2026-03-06 00:28:01-05:00"],
            ["WS",      2, 92, "2026-01-07 01:27:46-05:00", "2026-03-06 14:06:35-05:00"],
        ],
    )

    # sent_to_udm_trend_30d — 30 days, summing to 300
    trend_rows = [[f"2026-02-{d:02d}", 10] for d in range(1, 31)]
    trend_result = _df_result(["date", "ccd_count"], trend_rows)

    # sent_to_udm_lifetime_detail — 6 site rows
    lifetime_result = _df_result(
        ["region", "site", "ccd_count", "first_seen", "last_seen"],
        [
            ["AZ", "site_az1", 45, "2026-01-06 23:59:14-05:00", "2026-03-07 01:07:46-05:00"],
            ["AZ", "site_az2", 42, "2026-01-07 01:27:46-05:00", "2026-03-06 14:06:35-05:00"],
            ["CO", "site_co1", 67, "2026-01-06 11:18:52-05:00", "2026-03-06 07:22:32-05:00"],
            ["UNKNOWN", "site_unk1", 54, "2026-01-06 22:54:37-05:00", "2026-03-06 00:28:01-05:00"],
            ["WS", "site_ws1", 48, "2026-01-07 01:27:46-05:00", "2026-03-06 14:06:35-05:00"],
            ["WS", "site_ws2", 44, "2026-01-08 01:27:46-05:00", "2026-03-05 14:06:35-05:00"],
        ],
    )

    # sent_to_udm_recent_detail_30d — empty (no activity in 30d window at report_ts)
    recent_result = _df_result(
        ["region", "site", "ccd_count", "first_seen_30d", "last_seen_30d"], []
    )

    # Results returned in the order main.py calls them for sent_to_udm:
    #   1. sent_to_udm_summary
    #   2. sent_to_udm_region_summary
    #   3. sent_to_udm_trend_30d
    #   4. sent_to_udm_lifetime_detail
    #   5. sent_to_udm_recent_detail_30d
    mock.run_query.side_effect = [
        summary_result,
        region_result,
        trend_result,
        lifetime_result,
        recent_result,
    ]
    return mock


def _run_sent_to_udm_aws(artifacts_base_dir):
    """Run the sent_to_udm publisher in aws mode with a mocked AthenaExecutor.

    Returns the directory containing written artifacts.
    """
    report_ts = "2026-04-14T15:00:00Z"
    env_vars = {
        "ATHENA_DATABASE":        "test_db",
        "ATHENA_OUTPUT_LOCATION": "s3://test-bucket/results/",
    }

    mock_executor = _make_mock_executor()

    with patch.dict(os.environ, env_vars):
        with patch("main.ARTIFACTS_BASE_DIR", artifacts_base_dir):
            with patch("main.AthenaExecutor", return_value=mock_executor):
                publisher_main.run(
                    report_ts,
                    env="prod",
                    dashboard="sent_to_udm",
                    client="contexture",
                    mode="aws",
                )

    current_dir = os.path.join(
        artifacts_base_dir, "contexture", "prod", "current", "sent_to_udm"
    )
    return current_dir


# ---------------------------------------------------------------------------
# Test: AWS mode execution
# ---------------------------------------------------------------------------

class TestSentToUdmAwsExecution(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_aws_mode_run_succeeds(self):
        """sent_to_udm completes without exception in aws mode."""
        _run_sent_to_udm_aws(self.tmp)  # raises if it fails

    def test_expected_artifact_files_written(self):
        """All five artifact files plus manifest.json are written."""
        current_dir = _run_sent_to_udm_aws(self.tmp)
        expected = {
            "summary.json", "region_summary.json", "trend_30d.json",
            "lifetime_detail.json", "recent_detail_30d.json", "manifest.json",
        }
        written = set(os.listdir(current_dir))
        self.assertEqual(written, expected)

    def test_all_artifacts_are_valid_json(self):
        """Every written artifact file is valid JSON."""
        current_dir = _run_sent_to_udm_aws(self.tmp)
        for filename in os.listdir(current_dir):
            with open(os.path.join(current_dir, filename)) as f:
                json.load(f)  # raises if invalid


# ---------------------------------------------------------------------------
# Test: Schema parity — AWS artifacts pass same validators as local
# ---------------------------------------------------------------------------

class TestSentToUdmAwsSchemaParity(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_sent_to_udm_aws(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _load(self, filename):
        with open(os.path.join(self.current_dir, filename)) as f:
            return json.load(f)

    def test_summary_passes_schema_validator(self):
        from validators import sent_to_udm_summary_schema
        sent_to_udm_summary_schema.validate(self._load("summary.json"))

    def test_region_summary_passes_schema_validator(self):
        from validators import sent_to_udm_region_summary_schema
        sent_to_udm_region_summary_schema.validate(self._load("region_summary.json"))

    def test_trend_30d_passes_schema_validator(self):
        from validators import sent_to_udm_trend_30d_schema
        sent_to_udm_trend_30d_schema.validate(self._load("trend_30d.json"))

    def test_lifetime_detail_passes_schema_validator(self):
        from validators import sent_to_udm_lifetime_detail_schema
        sent_to_udm_lifetime_detail_schema.validate(self._load("lifetime_detail.json"))

    def test_recent_detail_30d_passes_schema_validator(self):
        from validators import sent_to_udm_recent_detail_30d_schema
        sent_to_udm_recent_detail_30d_schema.validate(self._load("recent_detail_30d.json"))

    def test_manifest_passes_schema_validator(self):
        from validators import manifest_schema
        manifest_schema.validate(self._load("manifest.json"))

    def test_artifact_file_names_match_local_contract(self):
        """Artifact filenames are identical to local mode output."""
        expected = {
            "summary.json", "region_summary.json", "trend_30d.json",
            "lifetime_detail.json", "recent_detail_30d.json", "manifest.json",
        }
        self.assertEqual(set(os.listdir(self.current_dir)), expected)


# ---------------------------------------------------------------------------
# Test: Reconciliation — key metric values match benchmark
# ---------------------------------------------------------------------------

class TestSentToUdmAwsReconciliation(unittest.TestCase):
    """
    Benchmark: local fixture run (contexture/prod, 2026-04-14).
    Mocked Athena responses return equivalent data.
    Verifies that publisher assembles identical metric values.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_sent_to_udm_aws(self.tmp)
        with open(os.path.join(self.current_dir, "summary.json")) as f:
            self.summary = json.load(f)
        with open(os.path.join(self.current_dir, "region_summary.json")) as f:
            self.region_summary = json.load(f)
        with open(os.path.join(self.current_dir, "trend_30d.json")) as f:
            self.trend = json.load(f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_summary_total_regions_active(self):
        self.assertEqual(self.summary["total_regions_active"], BENCHMARK["total_regions_active"])

    def test_summary_total_sites_active(self):
        self.assertEqual(self.summary["total_sites_active"], BENCHMARK["total_sites_active"])

    def test_summary_total_ccds_sent(self):
        self.assertEqual(self.summary["total_ccds_sent"], BENCHMARK["total_ccds_sent"])

    def test_summary_regions_active_30d(self):
        self.assertEqual(self.summary["regions_active_30d"], BENCHMARK["regions_active_30d"])

    def test_summary_sites_active_30d(self):
        self.assertEqual(self.summary["sites_active_30d"], BENCHMARK["sites_active_30d"])

    def test_summary_fields_are_integers(self):
        """Numeric summary fields must be integers, not strings (coercion verified)."""
        for field in ("total_regions_active", "total_sites_active", "total_ccds_sent",
                      "regions_active_30d", "sites_active_30d"):
            self.assertIsInstance(self.summary[field], int, f"{field} must be int")

    def test_region_count_matches_benchmark(self):
        self.assertEqual(len(self.region_summary["regions"]), len(BENCHMARK["regions"]))

    def test_region_ccd_counts_match_benchmark(self):
        actual = {r["region"]: r["ccd_count"] for r in self.region_summary["regions"]}
        for expected_region in BENCHMARK["regions"]:
            self.assertEqual(
                actual[expected_region["region"]],
                expected_region["ccd_count"],
                f"ccd_count mismatch for region {expected_region['region']}",
            )

    def test_region_ccd_counts_are_integers(self):
        for region in self.region_summary["regions"]:
            self.assertIsInstance(region["ccd_count"], int)
            self.assertIsInstance(region["site_count"], int)

    def test_trend_ccd_counts_are_integers(self):
        for day in self.trend["days"]:
            self.assertIsInstance(day["ccd_count"], int)

    def test_trend_total_matches_expected(self):
        total = sum(day["ccd_count"] for day in self.trend["days"])
        self.assertEqual(total, BENCHMARK["trend_total_ccd_count"])


# ---------------------------------------------------------------------------
# Test: Configuration — missing env vars produce clear error
# ---------------------------------------------------------------------------

class TestSentToUdmAwsConfiguration(unittest.TestCase):

    def test_missing_both_env_vars_exits(self):
        """Missing ATHENA_DATABASE and ATHENA_OUTPUT_LOCATION causes sys.exit(1)."""
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ("ATHENA_DATABASE", "ATHENA_OUTPUT_LOCATION")}
        with patch.dict(os.environ, clean_env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                publisher_main.run(
                    "2026-04-14T15:00:00Z",
                    env="prod",
                    dashboard="sent_to_udm",
                    client="contexture",
                    mode="aws",
                )
        self.assertEqual(ctx.exception.code, 1)

    def test_missing_output_location_exits(self):
        env = {"ATHENA_DATABASE": "test_db"}
        clean_env = {k: v for k, v in os.environ.items() if k != "ATHENA_OUTPUT_LOCATION"}
        clean_env["ATHENA_DATABASE"] = "test_db"
        with patch.dict(os.environ, clean_env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                publisher_main.run(
                    "2026-04-14T15:00:00Z",
                    env="prod",
                    dashboard="sent_to_udm",
                    client="contexture",
                    mode="aws",
                )
        self.assertEqual(ctx.exception.code, 1)

    def test_missing_database_exits(self):
        clean_env = {k: v for k, v in os.environ.items() if k != "ATHENA_DATABASE"}
        clean_env["ATHENA_OUTPUT_LOCATION"] = "s3://b/r/"
        with patch.dict(os.environ, clean_env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                publisher_main.run(
                    "2026-04-14T15:00:00Z",
                    env="prod",
                    dashboard="sent_to_udm",
                    client="contexture",
                    mode="aws",
                )
        self.assertEqual(ctx.exception.code, 1)


# ---------------------------------------------------------------------------
# Test: Regression — local mode for sent_to_udm still works
# ---------------------------------------------------------------------------

class TestSentToUdmLocalRegression(unittest.TestCase):
    """Confirm --mode local is unaffected by M2.2 changes."""

    def test_local_mode_is_still_default(self):
        import inspect
        sig = inspect.signature(publisher_main.run)
        self.assertEqual(sig.parameters["mode"].default, "local")

    def test_local_mode_uses_duckdb_executor(self):
        with patch("main.DuckDBExecutor") as mock_cls:
            mock_executor = MagicMock()
            mock_executor.run_query.return_value = MagicMock(
                fetchone=MagicMock(return_value=(0,)),
                fetchall=MagicMock(return_value=[]),
            )
            mock_cls.return_value = mock_executor
            try:
                publisher_main.run(
                    "2026-04-14T15:00:00Z",
                    env="local",
                    dashboard="dlq_operations",
                    client="default",
                    mode="local",
                )
            except SystemExit:
                pass
        mock_cls.assert_called_once()


if __name__ == "__main__":
    unittest.main()
