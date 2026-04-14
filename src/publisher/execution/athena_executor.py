"""
athena_executor.py — AWS Athena implementation of QueryExecutor.

Submits SQL to Athena, polls for completion, retrieves paginated results,
and returns them as a DataFrameResult — preserving the .fetchone()/.fetchall()
interface established in Milestone 1.1.

Milestone 2.1: full implementation.
Milestone 2.2: wired into publisher dashboards (sent_to_udm first).
"""

import logging
import time

import boto3
import pandas as pd

from .base import QueryExecutor

logger = logging.getLogger(__name__)


class DataFrameResult:
    """Adapts a pandas DataFrame to the .fetchone() / .fetchall() interface.

    Allows AthenaExecutor results to be consumed by the same publisher code
    that calls executor.run_query(...).fetchone()[0] or .fetchall().
    """

    def __init__(self, df: pd.DataFrame) -> None:
        self._df = df

    def fetchone(self):
        """Return the first row as a tuple, or None if the result is empty."""
        if self._df.empty:
            return None
        return tuple(self._df.iloc[0])

    def fetchall(self) -> list[tuple]:
        """Return all rows as a list of tuples."""
        return [tuple(row) for row in self._df.itertuples(index=False)]

    @property
    def dataframe(self) -> pd.DataFrame:
        """Direct access to the underlying DataFrame (for diagnostics / M2.2 use)."""
        return self._df


class AthenaExecutor(QueryExecutor):
    """Executes SQL queries against AWS Athena.

    Args:
        database:        Athena database (catalog schema) to query against.
        output_location: S3 URI where Athena writes result files,
                         e.g. "s3://my-bucket/athena-results/".
        region_name:     AWS region (default: "us-east-1").
        poll_interval:   Seconds between completion-status polls (default: 1.5).
        timeout:         Max seconds to wait before raising TimeoutError (default: 300).
    """

    def __init__(
        self,
        database: str,
        output_location: str,
        region_name: str = "us-east-1",
        poll_interval: float = 1.5,
        timeout: float = 300.0,
    ) -> None:
        self._client = boto3.client("athena", region_name=region_name)
        self._database = database
        self._output_location = output_location
        self._poll_interval = poll_interval
        self._timeout = timeout

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def run_query(self, sql: str, params: dict | None = None) -> DataFrameResult:
        """Submit SQL to Athena, wait for completion, and return a DataFrameResult.

        Args:
            sql:    SQL statement to execute.
            params: Reserved for future parameterised query support; unused now.

        Returns:
            DataFrameResult wrapping a pandas DataFrame of the query results.
            An empty result set returns an empty DataFrameResult (no exception).

        Raises:
            RuntimeError:  Query FAILED or was CANCELLED (includes Athena reason).
            TimeoutError:  Query did not complete within self._timeout seconds.
        """
        query_execution_id = self._submit(sql)
        elapsed = self._poll(query_execution_id)
        df = self._fetch_results(query_execution_id)

        logger.info(
            "Athena query completed: id=%s elapsed=%.2fs rows=%d",
            query_execution_id,
            elapsed,
            len(df),
        )

        return DataFrameResult(df)

    def close(self) -> None:
        """No persistent connection to close for Athena."""

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _submit(self, sql: str) -> str:
        """Submit the query and return the QueryExecutionId."""
        response = self._client.start_query_execution(
            QueryString=sql,
            QueryExecutionContext={"Database": self._database},
            ResultConfiguration={"OutputLocation": self._output_location},
        )
        return response["QueryExecutionId"]

    def _poll(self, query_execution_id: str) -> float:
        """Poll until terminal state. Returns elapsed seconds.

        Raises RuntimeError on FAILED/CANCELLED; TimeoutError on timeout.
        """
        start = time.monotonic()

        while True:
            elapsed = time.monotonic() - start
            if elapsed > self._timeout:
                raise TimeoutError(
                    f"Athena query {query_execution_id} timed out after {self._timeout:.0f}s"
                )

            response = self._client.get_query_execution(
                QueryExecutionId=query_execution_id
            )
            status = response["QueryExecution"]["Status"]
            state = status["State"]

            if state == "SUCCEEDED":
                return elapsed

            if state in ("FAILED", "CANCELLED"):
                reason = status.get("StateChangeReason", "no reason provided")
                raise RuntimeError(
                    f"Athena query {query_execution_id} {state}: {reason}"
                )

            time.sleep(self._poll_interval)

    def _fetch_results(self, query_execution_id: str) -> pd.DataFrame:
        """Retrieve all result pages and build a DataFrame.

        Athena returns all values as strings (VarCharValue). The publisher
        wraps scalar results in int() / str() so this is sufficient for M2.1.
        """
        columns: list[str] = []
        rows: list[list] = []
        first_page = True
        next_token: str | None = None

        while True:
            kwargs: dict = {"QueryExecutionId": query_execution_id}
            if next_token:
                kwargs["NextToken"] = next_token

            response = self._client.get_query_results(**kwargs)
            result_set = response["ResultSet"]

            if first_page:
                columns = [
                    col["Label"]
                    for col in result_set["ResultSetMetadata"]["ColumnInfo"]
                ]
                # First row in Rows is the header — skip it.
                data_rows = result_set["Rows"][1:]
                first_page = False
            else:
                data_rows = result_set["Rows"]

            for row in data_rows:
                rows.append([item.get("VarCharValue", None) for item in row["Data"]])

            next_token = response.get("NextToken")
            if not next_token:
                break

        return pd.DataFrame(rows, columns=columns)
