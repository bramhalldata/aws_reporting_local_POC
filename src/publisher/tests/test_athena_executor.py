"""
test_athena_executor.py — Tests for AthenaExecutor and DataFrameResult (Milestone 2.1).

All AWS calls are mocked — no real Athena connection required.

Covers:
  - Successful query returns DataFrameResult with correct values
  - .fetchone() returns first row as tuple
  - .fetchall() returns all rows as list of tuples
  - Empty result set returns empty DataFrameResult (no exception)
  - Failed query raises RuntimeError with Athena error message
  - Cancelled query raises RuntimeError
  - Timeout raises TimeoutError
  - Log output includes query_execution_id, elapsed, row count
"""

import sys
import os
import logging
import unittest
from unittest.mock import MagicMock, patch, call

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from execution.athena_executor import AthenaExecutor, DataFrameResult


# ---------------------------------------------------------------------------
# Helpers — build boto3 response shapes
# ---------------------------------------------------------------------------

def _execution_response(query_execution_id: str = "test-qeid-001"):
    return {"QueryExecutionId": query_execution_id}


def _status_response(state: str, reason: str = "", query_execution_id: str = "test-qeid-001"):
    status = {"State": state}
    if reason:
        status["StateChangeReason"] = reason
    return {
        "QueryExecution": {
            "QueryExecutionId": query_execution_id,
            "Status": status,
        }
    }


def _results_response(columns: list[str], rows: list[list[str]], next_token: str | None = None):
    """Build a get_query_results response with header row included."""
    column_info = [{"Label": col} for col in columns]
    # First Rows entry is the header
    header_row = {"Data": [{"VarCharValue": col} for col in columns]}
    data_rows = [
        {"Data": [{"VarCharValue": v} if v is not None else {} for v in row]}
        for row in rows
    ]
    response = {
        "ResultSet": {
            "ResultSetMetadata": {"ColumnInfo": column_info},
            "Rows": [header_row] + data_rows,
        }
    }
    if next_token:
        response["NextToken"] = next_token
    return response


def _make_executor(mock_client) -> AthenaExecutor:
    """Return an AthenaExecutor wired to a mock boto3 client."""
    executor = AthenaExecutor(
        database="test_db",
        output_location="s3://test-bucket/results/",
        poll_interval=0,   # no sleep in tests
        timeout=10.0,
    )
    executor._client = mock_client
    return executor


# ---------------------------------------------------------------------------
# DataFrameResult unit tests
# ---------------------------------------------------------------------------

class TestDataFrameResult(unittest.TestCase):

    def _result(self, columns, rows):
        import pandas as pd
        df = pd.DataFrame(rows, columns=columns)
        return DataFrameResult(df)

    def test_fetchone_returns_first_row_as_tuple(self):
        result = self._result(["a", "b"], [["1", "2"], ["3", "4"]])
        self.assertEqual(result.fetchone(), ("1", "2"))

    def test_fetchone_returns_none_when_empty(self):
        result = self._result(["a"], [])
        self.assertIsNone(result.fetchone())

    def test_fetchall_returns_all_rows(self):
        result = self._result(["x", "y"], [["10", "20"], ["30", "40"]])
        self.assertEqual(result.fetchall(), [("10", "20"), ("30", "40")])

    def test_fetchall_empty_returns_empty_list(self):
        result = self._result(["x"], [])
        self.assertEqual(result.fetchall(), [])

    def test_dataframe_property_accessible(self):
        import pandas as pd
        result = self._result(["col"], [["val"]])
        self.assertIsInstance(result.dataframe, pd.DataFrame)


# ---------------------------------------------------------------------------
# AthenaExecutor integration tests (mocked boto3)
# ---------------------------------------------------------------------------

class TestAthenaExecutorSuccess(unittest.TestCase):

    def setUp(self):
        self.mock_client = MagicMock()
        self.executor = _make_executor(self.mock_client)

    def test_successful_query_returns_dataframe_result(self):
        self.mock_client.start_query_execution.return_value = _execution_response()
        self.mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        self.mock_client.get_query_results.return_value = _results_response(
            ["val"], [["42"]]
        )

        result = self.executor.run_query("SELECT 42 AS val")

        self.assertIsInstance(result, DataFrameResult)
        self.assertEqual(result.fetchone(), ("42",))

    def test_fetchone_scalar_value(self):
        self.mock_client.start_query_execution.return_value = _execution_response()
        self.mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        self.mock_client.get_query_results.return_value = _results_response(
            ["count"], [["99"]]
        )

        result = self.executor.run_query("SELECT COUNT(*) AS count FROM t")
        self.assertEqual(result.fetchone()[0], "99")

    def test_fetchall_multiple_rows(self):
        self.mock_client.start_query_execution.return_value = _execution_response()
        self.mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        self.mock_client.get_query_results.return_value = _results_response(
            ["site", "failures"],
            [["site_a", "10"], ["site_b", "5"]],
        )

        rows = self.executor.run_query("SELECT site, failures FROM t").fetchall()
        self.assertEqual(rows, [("site_a", "10"), ("site_b", "5")])

    def test_empty_result_returns_empty_dataframe_result(self):
        self.mock_client.start_query_execution.return_value = _execution_response()
        self.mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        self.mock_client.get_query_results.return_value = _results_response(
            ["col"], []  # no data rows
        )

        result = self.executor.run_query("SELECT col FROM t WHERE 1=0")
        self.assertEqual(result.fetchall(), [])
        self.assertIsNone(result.fetchone())

    def test_paginated_results_merged(self):
        """Results spanning multiple pages are combined into one DataFrameResult."""
        self.mock_client.start_query_execution.return_value = _execution_response()
        self.mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        # Page 1 has NextToken; page 2 does not
        page1 = _results_response(["n"], [["1"], ["2"]], next_token="tok")
        # Second page has no header row (first_page=False path)
        page2 = {
            "ResultSet": {
                "ResultSetMetadata": {"ColumnInfo": [{"Label": "n"}]},
                "Rows": [{"Data": [{"VarCharValue": "3"}]}],
            }
        }
        self.mock_client.get_query_results.side_effect = [page1, page2]

        rows = self.executor.run_query("SELECT n FROM t").fetchall()
        self.assertEqual(rows, [("1",), ("2",), ("3",)])


class TestAthenaExecutorErrors(unittest.TestCase):

    def setUp(self):
        self.mock_client = MagicMock()
        self.executor = _make_executor(self.mock_client)

    def test_failed_query_raises_runtime_error(self):
        self.mock_client.start_query_execution.return_value = _execution_response("qid-fail")
        self.mock_client.get_query_execution.return_value = _status_response(
            "FAILED", reason="Syntax error", query_execution_id="qid-fail"
        )

        with self.assertRaises(RuntimeError) as ctx:
            self.executor.run_query("SELECT bad syntax %%")

        self.assertIn("FAILED", str(ctx.exception))
        self.assertIn("Syntax error", str(ctx.exception))
        self.assertIn("qid-fail", str(ctx.exception))

    def test_cancelled_query_raises_runtime_error(self):
        self.mock_client.start_query_execution.return_value = _execution_response("qid-cancel")
        self.mock_client.get_query_execution.return_value = _status_response(
            "CANCELLED", query_execution_id="qid-cancel"
        )

        with self.assertRaises(RuntimeError) as ctx:
            self.executor.run_query("SELECT 1")

        self.assertIn("CANCELLED", str(ctx.exception))

    def test_timeout_raises_timeout_error(self):
        """Executor with zero timeout should raise TimeoutError immediately."""
        executor = AthenaExecutor(
            database="db",
            output_location="s3://b/r/",
            poll_interval=0,
            timeout=0.0,   # expires immediately
        )
        executor._client = self.mock_client
        self.mock_client.start_query_execution.return_value = _execution_response("qid-timeout")
        # Return RUNNING so we never naturally exit the loop
        self.mock_client.get_query_execution.return_value = _status_response("RUNNING")

        with self.assertRaises(TimeoutError) as ctx:
            executor.run_query("SELECT 1")

        self.assertIn("timed out", str(ctx.exception))
        self.assertIn("qid-timeout", str(ctx.exception))


class TestAthenaExecutorLogging(unittest.TestCase):

    def test_log_includes_query_id_elapsed_and_row_count(self):
        mock_client = MagicMock()
        mock_client.start_query_execution.return_value = _execution_response("log-qid-001")
        mock_client.get_query_execution.return_value = _status_response("SUCCEEDED")
        mock_client.get_query_results.return_value = _results_response(
            ["x"], [["1"], ["2"], ["3"]]
        )

        executor = _make_executor(mock_client)

        with self.assertLogs("execution.athena_executor", level="INFO") as log_ctx:
            executor.run_query("SELECT x FROM t")

        log_output = "\n".join(log_ctx.output)
        self.assertIn("log-qid-001", log_output)
        self.assertIn("rows=3", log_output)
        # elapsed= should appear (value varies)
        self.assertIn("elapsed=", log_output)


if __name__ == "__main__":
    unittest.main()
