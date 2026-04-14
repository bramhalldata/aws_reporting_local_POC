"""
base.py — ArtifactPublisher abstract interface.

Implementations:
  - LocalArtifactPublisher  (filesystem)
  - S3ArtifactPublisher     (AWS S3)
"""


class ArtifactPublisher:
    """Abstract base for artifact I/O.

    All keys are relative to the artifact root (no leading slash).
    Examples:
        "default/local/runs/20260401T000000Z/dlq_operations/summary.json"
        "default/local/current/run_history.json"
        "platform-manifest.json"
    """

    def write_json(self, key: str, payload: dict) -> None:
        """Serialise *payload* as JSON and write it to *key*."""
        raise NotImplementedError

    def read_json(self, key: str) -> dict:
        """Read and deserialise the JSON artifact at *key*."""
        raise NotImplementedError

    def list_keys(self, prefix: str, suffix: str) -> list[str]:
        """Return relative keys whose path starts with *prefix* and ends with *suffix*.

        Both *prefix* and *suffix* may be empty strings to match all keys.
        Results are returned in sorted order.
        """
        raise NotImplementedError

    def format_path(self, key: str) -> str:
        """Return a human-readable display path for *key* (filesystem path or S3 URI)."""
        raise NotImplementedError
