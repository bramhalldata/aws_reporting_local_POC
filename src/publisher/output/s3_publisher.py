"""
s3_publisher.py — AWS S3 implementation of ArtifactPublisher.
"""

import json

import boto3

from .base import ArtifactPublisher


class S3ArtifactPublisher(ArtifactPublisher):
    """Writes artifacts to an AWS S3 bucket.

    Args:
        bucket: S3 bucket name.
        prefix: Optional key prefix (no leading or trailing slash).
    """

    def __init__(self, bucket: str, prefix: str = "") -> None:
        self._bucket = bucket
        self._prefix = prefix.strip("/")
        self._client = boto3.client("s3")

    def _full_key(self, key: str) -> str:
        """Return the full S3 object key for a relative artifact key."""
        if self._prefix:
            return f"{self._prefix}/{key}"
        return key

    def write_json(self, key: str, payload: dict) -> None:
        body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        self._client.put_object(
            Bucket=self._bucket,
            Key=self._full_key(key),
            Body=body,
            ContentType="application/json",
        )

    def read_json(self, key: str) -> dict:
        response = self._client.get_object(
            Bucket=self._bucket,
            Key=self._full_key(key),
        )
        return json.loads(response["Body"].read().decode("utf-8"))

    def list_keys(self, prefix: str, suffix: str) -> list[str]:
        """Return relative keys whose path starts with *prefix* and ends with *suffix*."""
        full_prefix = self._full_key(prefix) if prefix else (self._prefix + "/" if self._prefix else "")
        paginator = self._client.get_paginator("list_objects_v2")
        keys = []
        for page in paginator.paginate(Bucket=self._bucket, Prefix=full_prefix):
            for obj in page.get("Contents", []):
                s3_key = obj["Key"]
                if suffix and not s3_key.endswith(suffix):
                    continue
                # Strip the publisher prefix to return the relative key.
                if self._prefix:
                    rel = s3_key[len(self._prefix) + 1:]
                else:
                    rel = s3_key
                keys.append(rel)
        return sorted(keys)

    def format_path(self, key: str) -> str:
        return f"s3://{self._bucket}/{self._full_key(key)}"
