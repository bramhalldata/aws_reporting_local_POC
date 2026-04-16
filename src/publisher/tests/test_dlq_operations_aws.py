"""
test_dlq_operations_aws.py — Tests for dlq_operations in AWS mode.

All Athena calls are mocked. No real AWS connection required.

Test categories:
  1. SQL syntax      — aws_views.sql blocks reference correct table, no DuckDB syntax
  2. AWS mode execution — dlq_operations runs end-to-end with mocked AthenaExecutor
  3. Schema parity   — AWS artifacts pass the same validators as local artifacts
  4. Reconciliation  — key metric values match benchmark
  5. Regression      — local mode and sent_to_udm remain unchanged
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
# Benchmark values used as the reconciliation reference for mocked responses.
# ---------------------------------------------------------------------------

BENCHMARK = {
    "failures_last_24h": 15,
    "failures_last_7d":  72,
    "top_sites_7d": [
        {"site": "site_a", "failures": 30},
        {"site": "site_b", "failures": 25},
        {"site": "site_c", "failures": 17},
    ],
    "trend_total_failures": 150,   # 30 days × 5 failures
    "top_sites_30d": [
        {"site": "site_a", "failures": 80},
        {"site": "site_b", "failures": 70},
    ],
    "exceptions": [
        {"failure_type": "TIMEOUT",      "count": 40},
        {"failure_type": "PARSE_ERROR",  "count": 32},
    ],
}


# ---------------------------------------------------------------------------
# Helpers — build DataFrameResult objects that mimic AthenaExecutor output
# ---------------------------------------------------------------------------

def _df_result(columns, rows):
    """Build a DataFrameResult from column names and rows.

    All values are converted to strings, matching real Athena output
    (Athena returns all column values as VarCharValue strings).
    """
    df = pd.DataFrame([[str(v) for v in row] for row in rows], columns=columns)
    return DataFrameResult(df)


def _make_mock_executor():
    """Return a MagicMock that mimics AthenaExecutor responses for dlq_operations.

    Results are returned in the order main.py calls them:
      1. failures_last_24h
      2. failures_last_7d
      3. top_sites_by_failures
      4. trend_30d
      5. top_sites_30d
      6. exceptions_7d
    """
    mock = MagicMock()

    # failures_last_24h — scalar
    failures_24h_result = _df_result(["failures_last_24h"], [[15]])

    # failures_last_7d — scalar
    failures_7d_result = _df_result(["failures_last_7d"], [[72]])

    # top_sites_by_failures — top sites over 7d
    top_sites_7d_result = _df_result(
        ["site", "failures"],
        [["site_a", 30], ["site_b", 25], ["site_c", 17]],
    )

    # trend_30d — 30 daily rows summing to 150
    trend_rows = [["2026-03-{:02d}".format(d), 5] for d in range(1, 31)]
    trend_result = _df_result(["date", "failures"], trend_rows)

    # top_sites_30d — top sites over 30d
    top_sites_30d_result = _df_result(
        ["site", "failures"],
        [["site_a", 80], ["site_b", 70]],
    )

    # exceptions_7d — failure types over 7d
    exceptions_result = _df_result(
        ["failure_type", "count"],
        [["TIMEOUT", 40], ["PARSE_ERROR", 32]],
    )

    mock.run_query.side_effect = [
        failures_24h_result,
        failures_7d_result,
        top_sites_7d_result,
        trend_result,
        top_sites_30d_result,
        exceptions_result,
    ]
    return mock


def _run_dlq_operations_aws(artifacts_base_dir):
    """Run the dlq_operations publisher in aws mode with a mocked AthenaExecutor.

    Returns the directory containing written artifacts.
    """
    report_ts = "2026-04-15T15:00:00Z"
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
                    dashboard="dlq_operations",
                    client="test",
                    mode="aws",
                )

    current_dir = os.path.join(
        artifacts_base_dir, "test", "prod", "current", "dlq_operations"
    )
    return current_dir


# ---------------------------------------------------------------------------
# Test: SQL syntax — aws_views.sql blocks
# ---------------------------------------------------------------------------

class TestDlqOperationsAwsSqlBlocks(unittest.TestCase):
    """Verify the dlq_operations blocks in aws_views.sql are correctly ported."""

    @classmethod
    def setUpClass(cls):
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            cls.blocks = publisher_main.parse_sql_blocks(f.read())

    DLQ_BLOCKS = {
        "failures_last_24h", "failures_last_7d", "top_sites_by_failures",
        "trend_30d", "top_sites_30d", "exceptions_7d",
    }

    def test_all_dlq_blocks_present(self):
        for block in self.DLQ_BLOCKS:
            self.assertIn(block, self.blocks, f"Missing dlq_operations block: {block}")

    def test_all_dlq_blocks_reference_athena_table(self):
        for block in self.DLQ_BLOCKS:
            self.assertIn(
                "playbooks_reporting.ccd_failures_daily",
                self.blocks[block],
                f"{block} must reference playbooks_reporting.ccd_failures_daily",
            )

    def test_no_dlq_block_uses_duckdb_timestamptz(self):
        for block in self.DLQ_BLOCKS:
            self.assertNotIn(
                "TIMESTAMPTZ",
                self.blocks[block],
                f"{block} must not use TIMESTAMPTZ (DuckDB-specific syntax)",
            )

    def test_no_dlq_block_uses_generate_series(self):
        for block in self.DLQ_BLOCKS:
            self.assertNotIn(
                "GENERATE_SERIES",
                self.blocks[block],
                f"{block} must not use GENERATE_SERIES (DuckDB-specific syntax)",
            )

    def test_dlq_blocks_use_from_iso8601_timestamp(self):
        for block in self.DLQ_BLOCKS:
            self.assertIn(
                "from_iso8601_timestamp",
                self.blocks[block],
                f"{block} must use from_iso8601_timestamp for timestamp parsing",
            )

    def test_trend_30d_uses_sequence_for_date_spine(self):
        self.assertIn(
            "sequence(",
            self.blocks["trend_30d"],
            "trend_30d must use sequence() for the date spine",
        )

    def test_trend_30d_uses_unnest(self):
        self.assertIn(
            "UNNEST",
            self.blocks["trend_30d"],
            "trend_30d must use UNNEST to expand the sequence",
        )

    def test_trend_30d_uses_coalesce_for_zero_fill(self):
        self.assertIn(
            "COALESCE",
            self.blocks["trend_30d"],
            "trend_30d must use COALESCE to fill zero-failure days",
        )


# ---------------------------------------------------------------------------
# Test: AWS mode execution
# ---------------------------------------------------------------------------

class TestDlqOperationsAwsExecution(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_aws_mode_run_succeeds(self):
        """dlq_operations completes without exception in aws mode."""
        _run_dlq_operations_aws(self.tmp)

    def test_expected_artifact_files_written(self):
        """All four artifact files plus manifest.json are written."""
        current_dir = _run_dlq_operations_aws(self.tmp)
        expected = {
            "summary.json", "trend_30d.json", "top_sites.json",
            "exceptions.json", "manifest.json",
        }
        written = set(os.listdir(current_dir))
        self.assertEqual(written, expected)

    def test_all_artifacts_are_valid_json(self):
        """Every written artifact file is valid JSON."""
        current_dir = _run_dlq_operations_aws(self.tmp)
        for filename in os.listdir(current_dir):
            with open(os.path.join(current_dir, filename)) as f:
                json.load(f)


# ---------------------------------------------------------------------------
# Test: Schema parity — AWS artifacts pass same validators as local
# ---------------------------------------------------------------------------

class TestDlqOperationsAwsSchemaParity(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_dlq_operations_aws(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _load(self, filename):
        with open(os.path.join(self.current_dir, filename)) as f:
            return json.load(f)

    def test_summary_passes_schema_validator(self):
        from validators import summary_schema
        summary_schema.validate(self._load("summary.json"))

    def test_trend_30d_passes_schema_validator(self):
        from validators import trend_30d_schema
        trend_30d_schema.validate(self._load("trend_30d.json"))

    def test_top_sites_passes_schema_validator(self):
        from validators import top_sites_schema
        top_sites_schema.validate(self._load("top_sites.json"))

    def test_exceptions_passes_schema_validator(self):
        from validators import exceptions_schema
        exceptions_schema.validate(self._load("exceptions.json"))

    def test_manifest_passes_schema_validator(self):
        from validators import manifest_schema
        manifest_schema.validate(self._load("manifest.json"))

    def test_artifact_file_names_match_local_contract(self):
        """Artifact filenames are identical to local mode output."""
        expected = {
            "summary.json", "trend_30d.json", "top_sites.json",
            "exceptions.json", "manifest.json",
        }
        self.assertEqual(set(os.listdir(self.current_dir)), expected)


# ---------------------------------------------------------------------------
# Test: Reconciliation — key metric values match benchmark
# ---------------------------------------------------------------------------

class TestDlqOperationsAwsReconciliation(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_dlq_operations_aws(self.tmp)
        with open(os.path.join(self.current_dir, "summary.json")) as f:
            self.summary = json.load(f)
        with open(os.path.join(self.current_dir, "trend_30d.json")) as f:
            self.trend = json.load(f)
        with open(os.path.join(self.current_dir, "top_sites.json")) as f:
            self.top_sites = json.load(f)
        with open(os.path.join(self.current_dir, "exceptions.json")) as f:
            self.exceptions = json.load(f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_summary_failures_last_24h(self):
        self.assertEqual(self.summary["failures_last_24h"], BENCHMARK["failures_last_24h"])

    def test_summary_failures_last_7d(self):
        self.assertEqual(self.summary["failures_last_7d"], BENCHMARK["failures_last_7d"])

    def test_summary_failures_are_integers(self):
        self.assertIsInstance(self.summary["failures_last_24h"], int)
        self.assertIsInstance(self.summary["failures_last_7d"], int)

    def test_summary_top_sites_count(self):
        self.assertEqual(len(self.summary["top_sites"]), len(BENCHMARK["top_sites_7d"]))

    def test_summary_top_sites_failures_are_integers(self):
        for site in self.summary["top_sites"]:
            self.assertIsInstance(site["failures"], int, f"failures must be int for {site['site']}")

    def test_summary_top_sites_values_match_benchmark(self):
        actual = {s["site"]: s["failures"] for s in self.summary["top_sites"]}
        for expected in BENCHMARK["top_sites_7d"]:
            self.assertEqual(
                actual[expected["site"]],
                expected["failures"],
                f"failures mismatch for {expected['site']}",
            )

    def test_trend_has_30_days(self):
        self.assertEqual(len(self.trend["days"]), 30)

    def test_trend_failures_are_integers(self):
        for day in self.trend["days"]:
            self.assertIsInstance(day["failures"], int)

    def test_trend_total_failures_matches_benchmark(self):
        total = sum(day["failures"] for day in self.trend["days"])
        self.assertEqual(total, BENCHMARK["trend_total_failures"])

    def test_top_sites_failures_are_integers(self):
        for site in self.top_sites["sites"]:
            self.assertIsInstance(site["failures"], int)

    def test_top_sites_values_match_benchmark(self):
        actual = {s["site"]: s["failures"] for s in self.top_sites["sites"]}
        for expected in BENCHMARK["top_sites_30d"]:
            self.assertEqual(actual[expected["site"]], expected["failures"])

    def test_exceptions_count_are_integers(self):
        for exc in self.exceptions["exceptions"]:
            self.assertIsInstance(exc["count"], int)

    def test_exceptions_values_match_benchmark(self):
        actual = {e["failure_type"]: e["count"] for e in self.exceptions["exceptions"]}
        for expected in BENCHMARK["exceptions"]:
            self.assertEqual(
                actual[expected["failure_type"]],
                expected["count"],
                f"count mismatch for {expected['failure_type']}",
            )

    def test_summary_window_days_not_present(self):
        """summary.json has no window_days field per schema contract."""
        self.assertNotIn("window_days", self.summary)

    def test_top_sites_window_is_30(self):
        self.assertEqual(self.top_sites["window_days"], 30)

    def test_exceptions_window_is_7(self):
        self.assertEqual(self.exceptions["window_days"], 7)


# ---------------------------------------------------------------------------
# Test: Regression — local mode and sent_to_udm unaffected
# ---------------------------------------------------------------------------

class TestDlqOperationsLocalRegression(unittest.TestCase):
    """Confirm --mode local is unaffected by AWS porting changes."""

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
                    "2026-04-15T15:00:00Z",
                    env="local",
                    dashboard="dlq_operations",
                    client="default",
                    mode="local",
                )
            except SystemExit:
                pass
        mock_cls.assert_called_once()

    def test_aws_sql_blocks_do_not_affect_local_sql(self):
        """local_views.sql still contains all required dlq_operations blocks."""
        with open(publisher_main.LOCAL_SQL_PATH, encoding="utf-8") as f:
            local_blocks = publisher_main.parse_sql_blocks(f.read())
        for block in ("failures_last_24h", "failures_last_7d", "top_sites_by_failures",
                      "trend_30d", "top_sites_30d", "exceptions_7d"):
            self.assertIn(block, local_blocks)

    def test_sent_to_udm_aws_blocks_still_present(self):
        """sent_to_udm blocks in aws_views.sql are unchanged."""
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            aws_blocks = publisher_main.parse_sql_blocks(f.read())
        for block in ("sent_to_udm_summary", "sent_to_udm_region_summary",
                      "sent_to_udm_trend_30d", "sent_to_udm_lifetime_detail",
                      "sent_to_udm_recent_detail_30d"):
            self.assertIn(aws_blocks[block], aws_blocks.values())

    def test_sent_to_udm_aws_table_reference_unchanged(self):
        """sent_to_udm blocks still reference playbooks_reporting.sent_to_udm_daily."""
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            aws_blocks = publisher_main.parse_sql_blocks(f.read())
        self.assertIn(
            "playbooks_reporting.sent_to_udm_daily",
            aws_blocks["sent_to_udm_summary"],
        )


if __name__ == "__main__":
    unittest.main()
