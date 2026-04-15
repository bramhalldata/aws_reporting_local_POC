"""
test_bootstrap.py — Tests for bootstrap() and _write_bootstrap_metadata().

Covers:
  1. _bootstrap.json is written to the correct scoped path
  2. _bootstrap.json content matches the portal contract exactly
  3. Works for local publisher (LocalArtifactPublisher)
  4. Works for s3 publisher (S3ArtifactPublisher via mocks)
  5. Partial bootstrap success still writes _bootstrap.json
  6. All dashboards failing does NOT write _bootstrap.json
  7. bootstrap() passes mode through to run()
  8. Default mode for bootstrap() is 'local'
  9. bootstrap --mode aws is accepted by CLI
 10. bootstrap --metadata-only is accepted by CLI
 11. metadata-only mode writes _bootstrap.json without calling run()
 12. metadata-only mode rebuilds run_history.json and platform-manifest.json
 13. metadata-only mode works for local and s3 output
 14. existing bootstrap behavior unchanged when metadata_only=False
"""

import sys
import os
import json
import inspect
import tempfile
import shutil
import unittest
from unittest.mock import patch, MagicMock, call

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import main as publisher_main
from output import LocalArtifactPublisher, S3ArtifactPublisher


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_s3_publisher(bucket="test-bucket", prefix=""):
    """Return an S3ArtifactPublisher with a mocked boto3 client."""
    with patch("output.s3_publisher.boto3") as mock_boto3:
        mock_client = MagicMock()
        mock_boto3.client.return_value = mock_client
        pub = S3ArtifactPublisher(bucket=bucket, prefix=prefix)
        pub._client = mock_client
    return pub


# ---------------------------------------------------------------------------
# Test: _write_bootstrap_metadata — shape and path
# ---------------------------------------------------------------------------

class TestWriteBootstrapMetadata(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pub = LocalArtifactPublisher(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_file_written_to_correct_path(self):
        publisher_main._write_bootstrap_metadata(
            self.pub, client_id="contexture", env_id="prod"
        )
        expected = os.path.join(self.tmp, "contexture", "prod", "_bootstrap.json")
        self.assertTrue(os.path.exists(expected))

    def test_content_matches_portal_contract(self):
        publisher_main._write_bootstrap_metadata(
            self.pub, client_id="contexture", env_id="prod"
        )
        result = self.pub.read_json("contexture/prod/_bootstrap.json")
        self.assertEqual(result, {
            "scopes": {
                "contexture": {
                    "prod": {
                        "bootstrapped": True,
                    }
                }
            }
        })

    def test_bootstrapped_value_is_true(self):
        publisher_main._write_bootstrap_metadata(
            self.pub, client_id="acme", env_id="staging"
        )
        result = self.pub.read_json("acme/staging/_bootstrap.json")
        self.assertIs(result["scopes"]["acme"]["staging"]["bootstrapped"], True)

    def test_client_and_env_reflected_in_content(self):
        publisher_main._write_bootstrap_metadata(
            self.pub, client_id="myco", env_id="dev"
        )
        result = self.pub.read_json("myco/dev/_bootstrap.json")
        self.assertIn("myco", result["scopes"])
        self.assertIn("dev", result["scopes"]["myco"])


# ---------------------------------------------------------------------------
# Test: _write_bootstrap_metadata — S3 publisher
# ---------------------------------------------------------------------------

class TestWriteBootstrapMetadataS3(unittest.TestCase):

    def test_s3_write_json_called_with_correct_key(self):
        pub = _make_s3_publisher(bucket="my-bucket", prefix="reports")
        publisher_main._write_bootstrap_metadata(
            pub, client_id="contexture", env_id="prod"
        )
        pub._client.put_object.assert_called_once()
        call_kwargs = pub._client.put_object.call_args[1]
        self.assertEqual(call_kwargs["Key"], "reports/contexture/prod/_bootstrap.json")

    def test_s3_content_matches_portal_contract(self):
        pub = _make_s3_publisher(bucket="my-bucket", prefix="")
        publisher_main._write_bootstrap_metadata(
            pub, client_id="contexture", env_id="prod"
        )
        call_kwargs = pub._client.put_object.call_args[1]
        body = json.loads(call_kwargs["Body"].decode("utf-8"))
        self.assertEqual(body, {
            "scopes": {
                "contexture": {
                    "prod": {
                        "bootstrapped": True,
                    }
                }
            }
        })


# ---------------------------------------------------------------------------
# Test: bootstrap() writes _bootstrap.json on success
# ---------------------------------------------------------------------------

class TestBootstrapWritesBootstrapJson(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _run_bootstrap_with_mock_run(self, run_side_effect=None):
        """Run bootstrap() with run() mocked to succeed or fail as specified."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.DASHBOARDS_DIR", self.tmp):
                # Create one fake dashboard so discover_dashboards() returns something
                dash_dir = os.path.join(self.tmp, "fake_dashboard")
                os.makedirs(dash_dir, exist_ok=True)
                with open(os.path.join(dash_dir, "dashboard.json"), "w") as f:
                    json.dump({"sql_blocks": [], "artifacts": []}, f)

                with patch("main.run", side_effect=run_side_effect) as mock_run:
                    try:
                        publisher_main.bootstrap(
                            env="prod",
                            client="contexture",
                            mode="local",
                            output="local",
                        )
                    except SystemExit:
                        pass
                    return mock_run

    def test_bootstrap_json_written_on_full_success(self):
        self._run_bootstrap_with_mock_run(run_side_effect=None)  # succeeds
        bootstrap_path = os.path.join(self.tmp, "contexture", "prod", "_bootstrap.json")
        self.assertTrue(os.path.exists(bootstrap_path))

    def test_bootstrap_json_content_on_success(self):
        self._run_bootstrap_with_mock_run(run_side_effect=None)
        pub = LocalArtifactPublisher(self.tmp)
        result = pub.read_json("contexture/prod/_bootstrap.json")
        self.assertEqual(result, {
            "scopes": {
                "contexture": {
                    "prod": {
                        "bootstrapped": True,
                    }
                }
            }
        })

    def test_bootstrap_json_not_written_when_all_fail(self):
        self._run_bootstrap_with_mock_run(run_side_effect=SystemExit(1))
        bootstrap_path = os.path.join(self.tmp, "contexture", "prod", "_bootstrap.json")
        self.assertFalse(os.path.exists(bootstrap_path))


# ---------------------------------------------------------------------------
# Test: bootstrap() partial success still writes _bootstrap.json
# ---------------------------------------------------------------------------

class TestBootstrapPartialSuccess(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_partial_success_writes_bootstrap_json(self):
        """If at least one dashboard succeeds, _bootstrap.json must be written."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.DASHBOARDS_DIR", self.tmp):
                # Create two fake dashboards
                for name in ("dash_ok", "dash_fail"):
                    dash_dir = os.path.join(self.tmp, name)
                    os.makedirs(dash_dir, exist_ok=True)
                    with open(os.path.join(dash_dir, "dashboard.json"), "w") as f:
                        json.dump({"sql_blocks": [], "artifacts": []}, f)

                call_count = {"n": 0}

                def run_side_effect(*args, **kwargs):
                    call_count["n"] += 1
                    if call_count["n"] == 2:
                        raise SystemExit(1)  # second dashboard fails

                with patch("main.run", side_effect=run_side_effect):
                    try:
                        publisher_main.bootstrap(
                            env="prod",
                            client="contexture",
                            output="local",
                        )
                    except SystemExit:
                        pass

        bootstrap_path = os.path.join(self.tmp, "contexture", "prod", "_bootstrap.json")
        self.assertTrue(os.path.exists(bootstrap_path))


# ---------------------------------------------------------------------------
# Test: bootstrap() passes mode through to run()
# ---------------------------------------------------------------------------

class TestBootstrapModePassthrough(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _run_with_mode(self, mode):
        captured = []

        def run_side_effect(*args, **kwargs):
            captured.append(kwargs.get("mode"))

        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.DASHBOARDS_DIR", self.tmp):
                dash_dir = os.path.join(self.tmp, "fake_dashboard")
                os.makedirs(dash_dir, exist_ok=True)
                with open(os.path.join(dash_dir, "dashboard.json"), "w") as f:
                    json.dump({"sql_blocks": [], "artifacts": []}, f)

                with patch("main.run", side_effect=run_side_effect):
                    try:
                        publisher_main.bootstrap(
                            env="prod",
                            client="contexture",
                            mode=mode,
                            output="local",
                        )
                    except SystemExit:
                        pass

        return captured

    def test_mode_local_passed_to_run(self):
        modes = self._run_with_mode("local")
        self.assertTrue(all(m == "local" for m in modes))

    def test_mode_aws_passed_to_run(self):
        modes = self._run_with_mode("aws")
        self.assertTrue(all(m == "aws" for m in modes))


# ---------------------------------------------------------------------------
# Test: bootstrap() default mode is 'local'
# ---------------------------------------------------------------------------

class TestBootstrapDefaultMode(unittest.TestCase):

    def test_default_mode_is_local(self):
        sig = inspect.signature(publisher_main.bootstrap)
        self.assertEqual(sig.parameters["mode"].default, "local")


# ---------------------------------------------------------------------------
# Test: CLI accepts --mode for bootstrap
# ---------------------------------------------------------------------------

class TestBootstrapCLIMode(unittest.TestCase):

    def test_cli_bootstrap_mode_aws_accepted(self):
        import cli as publisher_cli
        with patch("publisher.main.bootstrap") as mock_bootstrap:
            with patch("sys.argv", [
                "publisher", "bootstrap",
                "--client", "contexture",
                "--env", "prod",
                "--mode", "aws",
                "--output", "s3",
            ]):
                with patch.dict(os.environ, {"ARTIFACT_BUCKET": "my-bucket"}):
                    try:
                        publisher_cli.main()
                    except SystemExit:
                        pass
            mock_bootstrap.assert_called_once_with(
                env="prod",
                client="contexture",
                mode="aws",
                output="s3",
                metadata_only=False,
            )

    def test_cli_bootstrap_default_mode_is_local(self):
        import cli as publisher_cli
        with patch("publisher.main.bootstrap") as mock_bootstrap:
            with patch("sys.argv", [
                "publisher", "bootstrap",
                "--client", "contexture",
                "--env", "prod",
            ]):
                try:
                    publisher_cli.main()
                except SystemExit:
                    pass
            mock_bootstrap.assert_called_once_with(
                env="prod",
                client="contexture",
                mode="local",
                output="local",
                metadata_only=False,
            )


# ---------------------------------------------------------------------------
# Test: CLI accepts --metadata-only flag
# ---------------------------------------------------------------------------

class TestBootstrapCLIMetadataOnly(unittest.TestCase):

    def test_cli_metadata_only_flag_accepted(self):
        """--metadata-only is passed as metadata_only=True to bootstrap()."""
        import cli as publisher_cli
        with patch("publisher.main.bootstrap") as mock_bootstrap:
            with patch("sys.argv", [
                "publisher", "bootstrap",
                "--client", "contexture",
                "--env", "prod",
                "--output", "s3",
                "--metadata-only",
            ]):
                with patch.dict(os.environ, {"ARTIFACT_BUCKET": "my-bucket"}):
                    try:
                        publisher_cli.main()
                    except SystemExit:
                        pass
            mock_bootstrap.assert_called_once_with(
                env="prod",
                client="contexture",
                mode="local",
                output="s3",
                metadata_only=True,
            )

    def test_cli_metadata_only_default_is_false(self):
        """Omitting --metadata-only passes metadata_only=False."""
        import cli as publisher_cli
        with patch("publisher.main.bootstrap") as mock_bootstrap:
            with patch("sys.argv", [
                "publisher", "bootstrap",
                "--client", "contexture",
                "--env", "prod",
            ]):
                try:
                    publisher_cli.main()
                except SystemExit:
                    pass
            call_kwargs = mock_bootstrap.call_args[1]
            self.assertFalse(call_kwargs["metadata_only"])


# ---------------------------------------------------------------------------
# Test: metadata-only bootstrap behavior
# ---------------------------------------------------------------------------

class TestBootstrapMetadataOnly(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_metadata_only_writes_bootstrap_json(self):
        """metadata_only=True must write _bootstrap.json."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            publisher_main.bootstrap(
                env="prod",
                client="contexture",
                output="local",
                metadata_only=True,
            )
        bootstrap_path = os.path.join(self.tmp, "contexture", "prod", "_bootstrap.json")
        self.assertTrue(os.path.exists(bootstrap_path))

    def test_metadata_only_bootstrap_json_content(self):
        """_bootstrap.json content must match the portal contract exactly."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            publisher_main.bootstrap(
                env="prod",
                client="contexture",
                output="local",
                metadata_only=True,
            )
        pub = LocalArtifactPublisher(self.tmp)
        result = pub.read_json("contexture/prod/_bootstrap.json")
        self.assertEqual(result, {
            "scopes": {
                "contexture": {
                    "prod": {
                        "bootstrapped": True,
                    }
                }
            }
        })

    def test_metadata_only_does_not_call_run(self):
        """metadata_only=True must not invoke run() for any dashboard."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.run") as mock_run:
                publisher_main.bootstrap(
                    env="prod",
                    client="contexture",
                    output="local",
                    metadata_only=True,
                )
        mock_run.assert_not_called()

    def test_metadata_only_does_not_call_discover_dashboards(self):
        """metadata_only=True must not call discover_dashboards()."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.discover_dashboards") as mock_discover:
                publisher_main.bootstrap(
                    env="prod",
                    client="contexture",
                    output="local",
                    metadata_only=True,
                )
        mock_discover.assert_not_called()

    def test_metadata_only_calls_rebuild_run_history(self):
        """metadata_only=True must call _rebuild_run_history()."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main._rebuild_run_history") as mock_rh:
                with patch("main._rebuild_platform_manifest"):
                    publisher_main.bootstrap(
                        env="prod",
                        client="contexture",
                        output="local",
                        metadata_only=True,
                    )
        mock_rh.assert_called_once()
        _, kwargs = mock_rh.call_args
        self.assertEqual(kwargs["client_id"], "contexture")
        self.assertEqual(kwargs["env_id"], "prod")

    def test_metadata_only_calls_rebuild_platform_manifest(self):
        """metadata_only=True must call _rebuild_platform_manifest()."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main._rebuild_platform_manifest") as mock_pm:
                with patch("main._rebuild_run_history"):
                    publisher_main.bootstrap(
                        env="prod",
                        client="contexture",
                        output="local",
                        metadata_only=True,
                    )
        mock_pm.assert_called_once()

    def test_metadata_only_local_output(self):
        """metadata_only=True works end-to-end for local output."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            # Should not raise
            publisher_main.bootstrap(
                env="staging",
                client="acme",
                output="local",
                metadata_only=True,
            )
        bootstrap_path = os.path.join(self.tmp, "acme", "staging", "_bootstrap.json")
        self.assertTrue(os.path.exists(bootstrap_path))

    def test_metadata_only_s3_output(self):
        """metadata_only=True calls S3 write for _bootstrap.json."""
        with patch("main._create_publisher") as mock_create:
            mock_pub = MagicMock()
            mock_pub.format_path.return_value = "s3://bucket/key"
            mock_pub.list_keys.return_value = []
            mock_create.return_value = mock_pub

            publisher_main.bootstrap(
                env="prod",
                client="contexture",
                output="s3",
                metadata_only=True,
            )

        # write_json should be called for _bootstrap.json
        written_keys = [call_args[0][0] for call_args in mock_pub.write_json.call_args_list]
        self.assertIn("contexture/prod/_bootstrap.json", written_keys)

    def test_metadata_only_default_client_is_default(self):
        """When client is None, metadata-only bootstrap uses 'default' as client_id."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            publisher_main.bootstrap(
                env="prod",
                output="local",
                metadata_only=True,
            )
        bootstrap_path = os.path.join(self.tmp, "default", "prod", "_bootstrap.json")
        self.assertTrue(os.path.exists(bootstrap_path))


# ---------------------------------------------------------------------------
# Test: existing bootstrap behavior unchanged when metadata_only=False
# ---------------------------------------------------------------------------

class TestBootstrapMetadataOnlyFalsePreservesExistingBehavior(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_metadata_only_false_still_calls_discover_dashboards(self):
        """When metadata_only=False, discover_dashboards() is called as before."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.DASHBOARDS_DIR", self.tmp):
                with patch("main.discover_dashboards", return_value=[]) as mock_discover:
                    try:
                        publisher_main.bootstrap(
                            env="prod",
                            client="contexture",
                            output="local",
                            metadata_only=False,
                        )
                    except SystemExit:
                        pass
        mock_discover.assert_called_once()

    def test_metadata_only_false_runs_dashboards(self):
        """When metadata_only=False, run() is called for each discovered dashboard."""
        with patch("main.ARTIFACTS_BASE_DIR", self.tmp):
            with patch("main.DASHBOARDS_DIR", self.tmp):
                for name in ("dash_a", "dash_b"):
                    d = os.path.join(self.tmp, name)
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(d, "dashboard.json"), "w") as f:
                        json.dump({"sql_blocks": [], "artifacts": []}, f)

                with patch("main.run") as mock_run:
                    try:
                        publisher_main.bootstrap(
                            env="prod",
                            client="contexture",
                            output="local",
                            metadata_only=False,
                        )
                    except SystemExit:
                        pass

        self.assertEqual(mock_run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
