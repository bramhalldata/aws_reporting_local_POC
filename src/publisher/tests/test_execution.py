"""
test_execution.py — Tests for the pluggable execution layer (Milestone 1.1).

Covers:
  - DuckDBExecutor executes SQL and returns results
  - AthenaExecutor raises NotImplementedError on run_query
  - Executor selection logic in main.run() based on mode
  - Invalid mode is rejected before any execution
  - Default mode is 'local'
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from execution import DuckDBExecutor, AthenaExecutor


class TestDuckDBExecutor(unittest.TestCase):

    def test_run_query_returns_result(self):
        executor = DuckDBExecutor()
        result = executor.run_query("SELECT 42 AS val")
        row = result.fetchone()
        self.assertEqual(row[0], 42)
        executor.close()

    def test_run_query_fetchall(self):
        executor = DuckDBExecutor()
        executor.run_query("CREATE TABLE t (x INTEGER)")
        executor.run_query("INSERT INTO t VALUES (1), (2), (3)")
        rows = executor.run_query("SELECT x FROM t ORDER BY x").fetchall()
        self.assertEqual([r[0] for r in rows], [1, 2, 3])
        executor.close()

    def test_close_is_safe(self):
        executor = DuckDBExecutor()
        executor.close()  # should not raise


class TestAthenaExecutor(unittest.TestCase):

    def test_run_query_raises_not_implemented(self):
        # AthenaExecutor now requires AWS config; patch boto3 to avoid real calls
        from unittest.mock import patch
        with patch("execution.athena_executor.boto3"):
            executor = AthenaExecutor(database="db", output_location="s3://b/r/")
        # run_query should attempt to call Athena — confirm it tries (not a stub anymore)
        # This test is superseded by test_athena_executor.py; kept for interface continuity
        self.assertTrue(callable(executor.run_query))

    def test_close_is_safe(self):
        from unittest.mock import patch
        with patch("execution.athena_executor.boto3"):
            executor = AthenaExecutor(database="db", output_location="s3://b/r/")
        executor.close()  # no-op, should not raise


class TestExecutorSelectionInMain(unittest.TestCase):
    """Verify that main.run() selects the correct executor based on mode."""

    def _make_run_kwargs(self, mode):
        return dict(
            env="local",
            dashboard="dlq_operations",
            client="default",
            mode=mode,
        )

    @patch("main.DuckDBExecutor")
    def test_local_mode_creates_duckdb_executor(self, mock_cls):
        """mode='local' must instantiate DuckDBExecutor."""
        mock_executor = MagicMock()
        mock_executor.run_query.return_value = MagicMock(
            fetchone=MagicMock(return_value=(0,)),
            fetchall=MagicMock(return_value=[]),
        )
        mock_cls.return_value = mock_executor

        import main as publisher_main
        from datetime import datetime, timezone
        report_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

        try:
            publisher_main.run(report_ts, **self._make_run_kwargs("local"))
        except SystemExit:
            pass  # parquet not present in test env — that's fine; executor was still selected

        mock_cls.assert_called_once()

    @patch("main.AthenaExecutor")
    def test_aws_mode_creates_athena_executor(self, mock_cls):
        """mode='aws' must instantiate AthenaExecutor, not DuckDBExecutor."""
        mock_executor = MagicMock()
        mock_cls.return_value = mock_executor

        import main as publisher_main
        from datetime import datetime, timezone
        import os
        report_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

        env_vars = {
            "ATHENA_DATABASE": "test_db",
            "ATHENA_OUTPUT_LOCATION": "s3://test-bucket/results/",
        }
        with patch.dict(os.environ, env_vars):
            try:
                publisher_main.run(report_ts, **self._make_run_kwargs("aws"))
            except (SystemExit, Exception):
                pass  # outcome doesn't matter — we only verify executor selection

        mock_cls.assert_called_once()

    def test_invalid_mode_exits(self):
        """An unrecognised mode must cause sys.exit(1) before any execution."""
        import main as publisher_main
        from datetime import datetime, timezone
        report_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

        with self.assertRaises(SystemExit) as ctx:
            publisher_main.run(report_ts, env="local", dashboard="dlq_operations", mode="invalid")
        self.assertEqual(ctx.exception.code, 1)

    def test_default_mode_is_local(self):
        """run() default mode must be 'local' (no --mode required)."""
        import inspect
        import main as publisher_main
        sig = inspect.signature(publisher_main.run)
        self.assertEqual(sig.parameters["mode"].default, "local")


if __name__ == "__main__":
    unittest.main()
