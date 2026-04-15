"""
cli.py — publisher CLI entry point

Provides a stable command interface for the AWS Reporting Publisher.

Usage (after pip install -e .):
    publisher run --env local --dashboard dlq_operations
    publisher run --env local --dashboard dlq_operations --client acme_health

    publisher bootstrap --client contexture --env local

--env local   : Uses the local POC stack (DuckDB + local Parquet).
--env prod    : (Future) Routes to AWS Athena + S3.
"""

import argparse
from datetime import datetime, timezone

from publisher import main as publisher_main


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="publisher",
        description="AWS Reporting Publisher",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Run the publisher pipeline for one dashboard")
    run_cmd.add_argument(
        "--env",
        required=True,
        help="Deployment environment (e.g. local, prod)",
    )
    run_cmd.add_argument(
        "--dashboard",
        required=True,
        help="Dashboard to publish (e.g. dlq_operations)",
    )
    run_cmd.add_argument(
        "--client",
        default=None,
        help="Client identifier for multi-client deployments (optional)",
    )
    run_cmd.add_argument(
        "--mode",
        default="local",
        choices=["local", "aws"],
        help="Execution mode: 'local' uses DuckDB (default); 'aws' uses Athena",
    )
    run_cmd.add_argument(
        "--output",
        default="local",
        choices=["local", "s3"],
        help="Output destination: 'local' writes to filesystem (default); 's3' writes to S3",
    )

    bootstrap_cmd = sub.add_parser(
        "bootstrap",
        help="Initialize a full client/env scope by running all supported dashboards",
    )
    bootstrap_cmd.add_argument(
        "--env",
        default="local",
        help="Deployment environment (default: local)",
    )
    bootstrap_cmd.add_argument(
        "--client",
        default=None,
        help="Client identifier (default: default)",
    )
    bootstrap_cmd.add_argument(
        "--mode",
        default="local",
        choices=["local", "aws"],
        help="Execution mode: 'local' uses DuckDB (default); 'aws' uses Athena",
    )
    bootstrap_cmd.add_argument(
        "--output",
        default="local",
        choices=["local", "s3"],
        help="Output destination: 'local' writes to filesystem (default); 's3' writes to S3",
    )
    bootstrap_cmd.add_argument(
        "--metadata-only",
        action="store_true",
        default=False,
        help="Write scope metadata only (_bootstrap.json, run_history.json, platform-manifest.json); do not execute any dashboards",
    )

    args = parser.parse_args()

    if args.command == "run":
        report_ts = (
            datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
        publisher_main.run(
            report_ts,
            env=args.env,
            dashboard=args.dashboard,
            client=args.client,
            mode=args.mode,
            output=args.output,
        )

    elif args.command == "bootstrap":
        publisher_main.bootstrap(
            env=args.env,
            client=args.client,
            mode=args.mode,
            output=args.output,
            metadata_only=args.metadata_only,
        )


if __name__ == "__main__":
    main()
