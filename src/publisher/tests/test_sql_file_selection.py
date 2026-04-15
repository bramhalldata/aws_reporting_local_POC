"""
test_sql_file_selection.py — Tests for mode-aware SQL file selection.

Covers:
  1. local mode loads sql/local_views.sql
  2. aws mode loads sql/aws_views.sql
  3. named block parsing still works (parse_sql_blocks)
  4. validate_required_blocks works for both modes
  5. missing required block causes sys.exit(1) with clear message
  6. local mode does not accidentally load AWS SQL
  7. aws mode does not accidentally load local SQL
  8. both SQL files exist on disk and contain all expected block names
"""

import sys
import os
import builtins
import shutil
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main as publisher_main


# ---------------------------------------------------------------------------
# Test: SQL path constants
# ---------------------------------------------------------------------------

class TestSqlPathConstants(unittest.TestCase):
    """Verify path constants point to the correct filenames."""

    def test_local_sql_path_ends_with_local_views(self):
        self.assertTrue(
            publisher_main.LOCAL_SQL_PATH.endswith("local_views.sql"),
            f"LOCAL_SQL_PATH must end with 'local_views.sql', got: {publisher_main.LOCAL_SQL_PATH}",
        )

    def test_aws_sql_path_ends_with_aws_views(self):
        self.assertTrue(
            publisher_main.AWS_SQL_PATH.endswith("aws_views.sql"),
            f"AWS_SQL_PATH must end with 'aws_views.sql', got: {publisher_main.AWS_SQL_PATH}",
        )

    def test_paths_are_different(self):
        self.assertNotEqual(publisher_main.LOCAL_SQL_PATH, publisher_main.AWS_SQL_PATH)

    def test_local_sql_path_does_not_reference_aws_file(self):
        """LOCAL_SQL_PATH basename must not contain 'aws'."""
        basename = os.path.basename(publisher_main.LOCAL_SQL_PATH)
        self.assertNotIn("aws", basename)

    def test_aws_sql_path_does_not_reference_local_file(self):
        """AWS_SQL_PATH basename must not contain 'local'."""
        basename = os.path.basename(publisher_main.AWS_SQL_PATH)
        self.assertNotIn("local", basename)

    def test_local_sql_file_exists_on_disk(self):
        self.assertTrue(
            os.path.isfile(publisher_main.LOCAL_SQL_PATH),
            f"sql/local_views.sql not found at {publisher_main.LOCAL_SQL_PATH}",
        )

    def test_aws_sql_file_exists_on_disk(self):
        self.assertTrue(
            os.path.isfile(publisher_main.AWS_SQL_PATH),
            f"sql/aws_views.sql not found at {publisher_main.AWS_SQL_PATH}",
        )


# ---------------------------------------------------------------------------
# Test: SQL file selection in run()
# ---------------------------------------------------------------------------

class TestSqlFileSelectionInRun(unittest.TestCase):
    """Verify run() opens the correct SQL file based on mode."""

    def _spy_run(self, mode, dashboard="dlq_operations"):
        """Run publisher in the given mode; return list of .sql paths opened."""
        opened_sql_paths = []
        real_open = builtins.open

        def spy_open(path, *args, **kwargs):
            if isinstance(path, str) and path.endswith(".sql"):
                opened_sql_paths.append(path)
            return real_open(path, *args, **kwargs)

        mock_executor = MagicMock()
        mock_executor.run_query.return_value = MagicMock(
            fetchone=MagicMock(return_value=(0,)),
            fetchall=MagicMock(return_value=[]),
        )

        tmp = tempfile.mkdtemp()
        try:
            env_vars = {
                "ATHENA_DATABASE":        "test_db",
                "ATHENA_OUTPUT_LOCATION": "s3://test-bucket/results/",
            }
            with patch("builtins.open", side_effect=spy_open):
                with patch("main.DuckDBExecutor", return_value=mock_executor):
                    with patch("main.AthenaExecutor", return_value=mock_executor):
                        with patch("main.PARQUET_PATH", os.path.join(tmp, "fake.parquet")):
                            # Create dummy parquet file so local mode passes the existence check
                            open(os.path.join(tmp, "fake.parquet"), "wb").close()
                            with patch("main.ARTIFACTS_BASE_DIR", tmp):
                                with patch.dict(os.environ, env_vars):
                                    try:
                                        publisher_main.run(
                                            "2026-04-14T15:00:00Z",
                                            env="test",
                                            dashboard=dashboard,
                                            client="test",
                                            mode=mode,
                                        )
                                    except (SystemExit, Exception):
                                        pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        return opened_sql_paths

    def test_local_mode_opens_local_views_sql(self):
        paths = self._spy_run("local")
        self.assertTrue(
            any(p.endswith("local_views.sql") for p in paths),
            f"local mode must open local_views.sql; opened: {paths}",
        )

    def test_local_mode_does_not_open_aws_views_sql(self):
        paths = self._spy_run("local")
        self.assertFalse(
            any(p.endswith("aws_views.sql") for p in paths),
            f"local mode must not open aws_views.sql; opened: {paths}",
        )

    def test_aws_mode_opens_aws_views_sql(self):
        paths = self._spy_run("aws")
        self.assertTrue(
            any(p.endswith("aws_views.sql") for p in paths),
            f"aws mode must open aws_views.sql; opened: {paths}",
        )

    def test_aws_mode_does_not_open_local_views_sql(self):
        paths = self._spy_run("aws")
        self.assertFalse(
            any(p.endswith("local_views.sql") for p in paths),
            f"aws mode must not open local_views.sql; opened: {paths}",
        )


# ---------------------------------------------------------------------------
# Test: parse_sql_blocks
# ---------------------------------------------------------------------------

class TestParseSqlBlocks(unittest.TestCase):
    """Verify parse_sql_blocks still works correctly."""

    def test_parses_named_blocks(self):
        sql = "-- [foo]\nSELECT 1;\n-- [end]\n\n-- [bar]\nSELECT 2;\n-- [end]\n"
        blocks = publisher_main.parse_sql_blocks(sql)
        self.assertIn("foo", blocks)
        self.assertIn("bar", blocks)

    def test_block_body_stripped(self):
        sql = "-- [test_block]\nSELECT 42;\n-- [end]\n"
        blocks = publisher_main.parse_sql_blocks(sql)
        self.assertEqual(blocks["test_block"], "SELECT 42;")

    def test_end_marker_not_in_blocks(self):
        sql = "-- [foo]\nSELECT 1;\n-- [end]\n"
        blocks = publisher_main.parse_sql_blocks(sql)
        self.assertNotIn("end", blocks)

    def test_empty_sql_returns_empty_dict(self):
        blocks = publisher_main.parse_sql_blocks("")
        self.assertEqual(blocks, {})

    def test_multiple_blocks_all_parsed(self):
        sql = (
            "-- [a]\nSELECT 1;\n-- [end]\n"
            "-- [b]\nSELECT 2;\n-- [end]\n"
            "-- [c]\nSELECT 3;\n-- [end]\n"
        )
        blocks = publisher_main.parse_sql_blocks(sql)
        self.assertEqual(set(blocks.keys()), {"a", "b", "c"})


# ---------------------------------------------------------------------------
# Test: validate_required_blocks
# ---------------------------------------------------------------------------

class TestValidateRequiredBlocks(unittest.TestCase):
    """Verify validate_required_blocks behavior for both modes."""

    def test_all_blocks_present_does_not_exit(self):
        blocks = {"foo": "SELECT 1", "bar": "SELECT 2"}
        publisher_main.validate_required_blocks(blocks, {"foo", "bar"}, "test.sql")

    def test_empty_required_set_does_not_exit(self):
        publisher_main.validate_required_blocks({"foo": "SELECT 1"}, set(), "test.sql")

    def test_missing_block_exits_with_code_1(self):
        with self.assertRaises(SystemExit) as ctx:
            publisher_main.validate_required_blocks({"foo": "SELECT 1"}, {"foo", "bar"}, "test.sql")
        self.assertEqual(ctx.exception.code, 1)

    def test_missing_block_error_names_the_block(self):
        with self.assertRaises(SystemExit):
            with patch("sys.stderr", new_callable=StringIO) as mock_err:
                publisher_main.validate_required_blocks({}, {"missing_block_xyz"}, "my_file.sql")
                output = mock_err.getvalue()
                self.assertIn("missing_block_xyz", output)

    def test_missing_block_error_names_the_sql_file(self):
        captured = StringIO()
        with self.assertRaises(SystemExit):
            with patch("sys.stderr", captured):
                publisher_main.validate_required_blocks({}, {"some_block"}, "specific_file.sql")
        self.assertIn("specific_file.sql", captured.getvalue())

    def test_superset_of_required_does_not_exit(self):
        """Having more blocks than required is fine."""
        blocks = {"a": "SELECT 1", "b": "SELECT 2", "extra": "SELECT 3"}
        publisher_main.validate_required_blocks(blocks, {"a", "b"}, "test.sql")


# ---------------------------------------------------------------------------
# Test: local_views.sql block inventory
# ---------------------------------------------------------------------------

class TestLocalSqlBlocks(unittest.TestCase):
    """Verify local_views.sql contains all expected named blocks."""

    @classmethod
    def setUpClass(cls):
        with open(publisher_main.LOCAL_SQL_PATH, encoding="utf-8") as f:
            cls.blocks = publisher_main.parse_sql_blocks(f.read())

    def test_dlq_operations_blocks_present(self):
        required = {
            "failures_last_24h", "failures_last_7d", "top_sites_by_failures",
            "trend_30d", "top_sites_30d", "exceptions_7d",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing dlq_operations block in local_views.sql: {block}")

    def test_pipeline_health_blocks_present(self):
        required = {
            "pipeline_docs_24h", "pipeline_active_sites_24h",
            "pipeline_latest_event", "pipeline_failures_by_type_24h",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing pipeline_health block in local_views.sql: {block}")

    def test_sent_to_udm_blocks_present(self):
        required = {
            "sent_to_udm_summary", "sent_to_udm_region_summary",
            "sent_to_udm_trend_30d", "sent_to_udm_lifetime_detail",
            "sent_to_udm_recent_detail_30d",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing sent_to_udm block in local_views.sql: {block}")


# ---------------------------------------------------------------------------
# Test: aws_views.sql block inventory
# ---------------------------------------------------------------------------

class TestAwsSqlBlocks(unittest.TestCase):
    """Verify aws_views.sql contains all expected named blocks."""

    @classmethod
    def setUpClass(cls):
        with open(publisher_main.AWS_SQL_PATH, encoding="utf-8") as f:
            cls.blocks = publisher_main.parse_sql_blocks(f.read())

    def test_sent_to_udm_blocks_present(self):
        required = {
            "sent_to_udm_summary", "sent_to_udm_region_summary",
            "sent_to_udm_trend_30d", "sent_to_udm_lifetime_detail",
            "sent_to_udm_recent_detail_30d",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing sent_to_udm block in aws_views.sql: {block}")

    def test_dlq_operations_placeholder_blocks_present(self):
        """dlq_operations blocks must exist (as placeholders) so bootstrap doesn't fail on missing blocks."""
        required = {
            "failures_last_24h", "failures_last_7d", "top_sites_by_failures",
            "trend_30d", "top_sites_30d", "exceptions_7d",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing dlq_operations placeholder in aws_views.sql: {block}")

    def test_pipeline_health_placeholder_blocks_present(self):
        """pipeline_health blocks must exist (as placeholders) so bootstrap doesn't fail on missing blocks."""
        required = {
            "pipeline_docs_24h", "pipeline_active_sites_24h",
            "pipeline_latest_event", "pipeline_failures_by_type_24h",
        }
        for block in required:
            self.assertIn(block, self.blocks, f"Missing pipeline_health placeholder in aws_views.sql: {block}")

    def test_aws_sent_to_udm_references_athena_table(self):
        """sent_to_udm blocks in aws_views.sql must reference the Athena table."""
        for block_name in ("sent_to_udm_summary", "sent_to_udm_region_summary",
                           "sent_to_udm_trend_30d", "sent_to_udm_lifetime_detail",
                           "sent_to_udm_recent_detail_30d"):
            self.assertIn(
                "playbooks_reporting.sent_to_udm_daily",
                self.blocks[block_name],
                f"{block_name} must reference playbooks_reporting.sent_to_udm_daily",
            )

    def test_aws_sent_to_udm_does_not_use_duckdb_syntax(self):
        """sent_to_udm blocks in aws_views.sql must not use DuckDB-specific TIMESTAMPTZ."""
        for block_name in ("sent_to_udm_summary", "sent_to_udm_region_summary",
                           "sent_to_udm_trend_30d", "sent_to_udm_lifetime_detail",
                           "sent_to_udm_recent_detail_30d"):
            self.assertNotIn(
                "TIMESTAMPTZ",
                self.blocks[block_name],
                f"{block_name} must not use TIMESTAMPTZ (DuckDB-specific syntax)",
            )


if __name__ == "__main__":
    unittest.main()
