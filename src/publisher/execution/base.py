"""
base.py — Abstract query executor interface.

All execution backends (DuckDB, Athena) must implement this interface.
Publisher code depends only on QueryExecutor — never on a concrete backend.
"""


class QueryExecutor:
    """Base class for query execution backends."""

    def run_query(self, sql: str, params: dict | None = None):
        """Execute a SQL statement and return a result object.

        The result object must support .fetchone() and .fetchall().
        Setup statements (e.g. CREATE TABLE) may return None.

        Args:
            sql:    SQL statement to execute.
            params: Optional parameter bindings (reserved for future use).

        Raises:
            NotImplementedError: If the subclass does not implement this method.
        """
        raise NotImplementedError

    def close(self) -> None:
        """Release any resources held by the executor. Safe to call multiple times."""
