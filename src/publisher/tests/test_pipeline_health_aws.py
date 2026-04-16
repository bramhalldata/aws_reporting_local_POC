"""
test_pipeline_health_aws.py — Tests for pipeline_health in AWS mode.

All Athena calls are mocked. No real AWS connection required.

Test categories:
  1. SQL syntax      — aws_views.sql blocks reference correct table, no DuckDB syntax
  2. AWS mode execution — pipeline_health runs end-to-end with mocked AthenaExecutor
  3. Schema parity   — AWS artifacts pass the same validators as local artifacts
  4. Reconciliation  — key metric values match benchmark, correct types
  5. Regression      — local mode, sent_to_udm, dlq_operations remain unchanged
"""

import sys
import os
import json
import unittest
import tempfile
import shutil
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main as publisher_main
from execution.athena_executor import DataFrameResult
import pandas as pd


# ---------------------------------------------------------------------------
# Benchmark values used as the reconciliation reference for mocked responses.
# ---------------------------------------------------------------------------

BENCHMARK = {
    "total_documents_last_24h": 142,
    "active_sites_last_24h":    8,
    "latest_event_timestamp":   "2026-04-15 14:30:00.000",
    "failure_types": [
        {"failure_type": "TIMEOUT",      "count": 45},
        {"failure_type": "PARSE_ERROR",  "count": 37},
    ],
}


# ---------------------------------------------------------------------------
# Helpers — build DataFrameResult objects that mimic AthenaExecutor output
# ---------------------------------------------------------------------------

def _df_result(columns, rows):
    """Build a DataFrameResult from column names and rows.

    All values are converted to strings, matching real Athena output.
    """
    df = pd.DataFrame([[str(v) for v in row] for row in rows], columns=columns)
    return DataFrameResult(df)


def _make_mock_executor():
    """Return a MagicMock that mimics AthenaExecutor responses for pipeline_health.

    Results are returned in the order main.py calls them:
      1. pipeline_docs_24h
      2. pipeline_active_sites_24h
      3. pipeline_latest_event
      4. pipeline_failures_by_type_24h
    """
    mock = MagicMock()

    docs_result = _df_result(["total_documents"], [[142]])
    sites_result = _df_result(["active_sites"], [[8]])
    latest_result = _df_result(["latest_event_timestamp"], [["2026-04-15 14:30:00.000"]])
    ft_result = _df_result(
        ["failure_type", "count"],
        [["TIMEOUT", 45], ["PARSE_ERROR", 37]],
    )

    mock.run_query.side_effect = [
        docs_result,
        sites_result,
        latest_result,
        ft_result,
    ]
    return mock


def _run_pipeline_health_aws(artifacts_base_dir):
    """Run the pipeline_health publisher in aws mode with a mocked AthenaExecutor.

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
                    dashboard="pipeline_health",
                    client="test",
                    mode="aws",
                )

    current_dir = os.path.join(
        artifacts_base_dir, "test", "prod", "current", "pipeline_health"
    )
    return current_dir


# ---------------------------------------------------------------------------
# Test: SQL syntax — aws_views.sql blocks
# ---------------------------------------------------------------------------

class TestPipelineHealthAwsSqlBlocks(unittest.TestCase):
    """Verify the pipeline_health blocks in aws_views.sql are correctly ported."""

    @classmethod
    def setUpClass(cls):
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            cls.blocks = publisher_main.parse_sql_blocks(f.read())

    PH_BLOCKS = {
        "pipeline_docs_24h", "pipeline_active_sites_24h",
        "pipeline_latest_event", "pipeline_failures_by_type_24h",
    }

    def test_all_pipeline_health_blocks_present(self):
        for block in self.PH_BLOCKS:
            self.assertIn(block, self.blocks, f"Missing pipeline_health block: {block}")

    def test_all_blocks_present_individually(self):
        for block in self.PH_BLOCKS:
            self.assertIn(block, self.blocks, f"Missing block: {block}")

    def test_all_blocks_reference_athena_table(self):
        for block in self.PH_BLOCKS:
            self.assertIn(
                "playbooks_reporting.ccd_failures_daily",
                self.blocks[block],
                f"{block} must reference playbooks_reporting.ccd_failures_daily",
            )

    def test_no_block_uses_duckdb_timestamptz(self):
        for block in self.PH_BLOCKS:
            self.assertNotIn(
                "TIMESTAMPTZ",
                self.blocks[block],
                f"{block} must not use TIMESTAMPTZ (DuckDB-specific syntax)",
            )

    def test_no_block_uses_generate_series(self):
        for block in self.PH_BLOCKS:
            self.assertNotIn(
                "GENERATE_SERIES",
                self.blocks[block],
                f"{block} must not use GENERATE_SERIES (DuckDB-specific syntax)",
            )

    def test_all_blocks_use_from_iso8601_timestamp(self):
        for block in self.PH_BLOCKS:
            self.assertIn(
                "from_iso8601_timestamp",
                self.blocks[block],
                f"{block} must use from_iso8601_timestamp for timestamp parsing",
            )

    def test_docs_24h_uses_count_distinct_document_id(self):
        self.assertIn(
            "document_id",
            self.blocks["pipeline_docs_24h"],
            "pipeline_docs_24h must count distinct document_id",
        )

    def test_active_sites_uses_count_distinct_site(self):
        self.assertIn(
            "site",
            self.blocks["pipeline_active_sites_24h"],
            "pipeline_active_sites_24h must count distinct site",
        )

    def test_latest_event_uses_max(self):
        self.assertIn(
            "MAX",
            self.blocks["pipeline_latest_event"],
            "pipeline_latest_event must use MAX to find the latest event",
        )

    def test_24h_blocks_use_date_add_hour(self):
        """Blocks with 24h windows must use date_add with 'hour'."""
        for block in ("pipeline_docs_24h", "pipeline_active_sites_24h",
                      "pipeline_failures_by_type_24h"):
            self.assertIn(
                "date_add('hour', -24",
                self.blocks[block],
                f"{block} must use date_add('hour', -24, ...) for 24h window",
            )


# ---------------------------------------------------------------------------
# Test: AWS mode execution
# ---------------------------------------------------------------------------

class TestPipelineHealthAwsExecution(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_aws_mode_run_succeeds(self):
        """pipeline_health completes without exception in aws mode."""
        _run_pipeline_health_aws(self.tmp)

    def test_expected_artifact_files_written(self):
        """summary.json, failure_types.json, and manifest.json are written."""
        current_dir = _run_pipeline_health_aws(self.tmp)
        expected = {"summary.json", "failure_types.json", "manifest.json"}
        written = set(os.listdir(current_dir))
        self.assertEqual(written, expected)

    def test_all_artifacts_are_valid_json(self):
        """Every written artifact file is valid JSON."""
        current_dir = _run_pipeline_health_aws(self.tmp)
        for filename in os.listdir(current_dir):
            with open(os.path.join(current_dir, filename)) as f:
                json.load(f)


# ---------------------------------------------------------------------------
# Test: Schema parity — AWS artifacts pass same validators as local
# ---------------------------------------------------------------------------

class TestPipelineHealthAwsSchemaParity(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_pipeline_health_aws(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _load(self, filename):
        with open(os.path.join(self.current_dir, filename)) as f:
            return json.load(f)

    def test_summary_passes_schema_validator(self):
        from validators import pipeline_health_summary_schema
        pipeline_health_summary_schema.validate(self._load("summary.json"))

    def test_failure_types_passes_schema_validator(self):
        from validators import pipeline_health_failure_types_schema
        pipeline_health_failure_types_schema.validate(self._load("failure_types.json"))

    def test_manifest_passes_schema_validator(self):
        from validators import manifest_schema
        manifest_schema.validate(self._load("manifest.json"))

    def test_artifact_file_names_match_local_contract(self):
        expected = {"summary.json", "failure_types.json", "manifest.json"}
        self.assertEqual(set(os.listdir(self.current_dir)), expected)


# ---------------------------------------------------------------------------
# Test: Reconciliation — key metric values match benchmark
# ---------------------------------------------------------------------------

class TestPipelineHealthAwsReconciliation(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.current_dir = _run_pipeline_health_aws(self.tmp)
        with open(os.path.join(self.current_dir, "summary.json")) as f:
            self.summary = json.load(f)
        with open(os.path.join(self.current_dir, "failure_types.json")) as f:
            self.failure_types = json.load(f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_total_documents_matches_benchmark(self):
        self.assertEqual(
            self.summary["total_documents_last_24h"],
            BENCHMARK["total_documents_last_24h"],
        )

    def test_active_sites_matches_benchmark(self):
        self.assertEqual(
            self.summary["active_sites_last_24h"],
            BENCHMARK["active_sites_last_24h"],
        )

    def test_total_documents_is_integer(self):
        self.assertIsInstance(self.summary["total_documents_last_24h"], int)

    def test_active_sites_is_integer(self):
        self.assertIsInstance(self.summary["active_sites_last_24h"], int)

    def test_latest_event_timestamp_is_string(self):
        self.assertIsInstance(self.summary["latest_event_timestamp"], str)

    def test_latest_event_timestamp_is_non_empty(self):
        self.assertTrue(len(self.summary["latest_event_timestamp"]) > 0)

    def test_latest_event_timestamp_matches_benchmark(self):
        self.assertEqual(
            self.summary["latest_event_timestamp"],
            BENCHMARK["latest_event_timestamp"],
        )

    def test_failure_types_count_matches_benchmark(self):
        self.assertEqual(
            len(self.failure_types["failure_types"]),
            len(BENCHMARK["failure_types"]),
        )

    def test_failure_types_counts_are_integers(self):
        for ft in self.failure_types["failure_types"]:
            self.assertIsInstance(ft["count"], int, f"count must be int for {ft['failure_type']}")

    def test_failure_types_values_match_benchmark(self):
        actual = {ft["failure_type"]: ft["count"] for ft in self.failure_types["failure_types"]}
        for expected in BENCHMARK["failure_types"]:
            self.assertEqual(
                actual[expected["failure_type"]],
                expected["count"],
                f"count mismatch for {expected['failure_type']}",
            )

    def test_failure_types_window_days_is_1(self):
        self.assertEqual(self.failure_types["window_days"], 1)


# ---------------------------------------------------------------------------
# Test: Regression — existing dashboards unaffected
# ---------------------------------------------------------------------------

class TestPipelineHealthRegressions(unittest.TestCase):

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
                    dashboard="pipeline_health",
                    client="default",
                    mode="local",
                )
            except SystemExit:
                pass
        mock_cls.assert_called_once()

    def test_local_sql_blocks_unchanged(self):
        """local_views.sql still contains all pipeline_health blocks."""
        with open(publisher_main.LOCAL_SQL_PATH, encoding="utf-8") as f:
            local_blocks = publisher_main.parse_sql_blocks(f.read())
        for block in ("pipeline_docs_24h", "pipeline_active_sites_24h",
                      "pipeline_latest_event", "pipeline_failures_by_type_24h"):
            self.assertIn(block, local_blocks)

    def test_sent_to_udm_aws_table_reference_unchanged(self):
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            aws_blocks = publisher_main.parse_sql_blocks(f.read())
        self.assertIn(
            "playbooks_reporting.sent_to_udm_daily",
            aws_blocks["sent_to_udm_summary"],
        )

    def test_dlq_operations_aws_table_reference_unchanged(self):
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            aws_blocks = publisher_main.parse_sql_blocks(f.read())
        self.assertIn(
            "playbooks_reporting.ccd_failures_daily",
            aws_blocks["failures_last_24h"],
        )


if __name__ == "__main__":
    unittest.main()
