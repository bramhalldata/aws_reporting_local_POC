"""
duckdb_executor.py — DuckDB implementation of QueryExecutor.

Wraps an in-memory DuckDB connection. Used for local development and the
local POC stack (DuckDB + local Parquet files as a stand-in for Athena).
"""

import duckdb

from .base import QueryExecutor


class DuckDBExecutor(QueryExecutor):
    """Executes SQL queries against an in-memory DuckDB instance."""

    def __init__(self) -> None:
        self._con = duckdb.connect(database=":memory:")

    def run_query(self, sql: str, params: dict | None = None):
        """Execute a SQL statement and return the DuckDB relation result.

        The returned object supports .fetchone() and .fetchall().
        """
        return self._con.execute(sql)

    def close(self) -> None:
        """Close the underlying DuckDB connection."""
        self._con.close()
