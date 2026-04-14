"""
local_publisher.py — Filesystem implementation of ArtifactPublisher.
"""

import json
import os

from .base import ArtifactPublisher


class LocalArtifactPublisher(ArtifactPublisher):
    """Writes artifacts to a local directory tree.

    Args:
        base_dir: Absolute path to the artifact root directory.
    """

    def __init__(self, base_dir: str) -> None:
        self._base_dir = base_dir

    def _full_path(self, key: str) -> str:
        return os.path.join(self._base_dir, key.replace("/", os.sep))

    def write_json(self, key: str, payload: dict) -> None:
        full_path = self._full_path(key)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, sort_keys=True)

    def read_json(self, key: str) -> dict:
        full_path = self._full_path(key)
        with open(full_path, encoding="utf-8") as f:
            return json.load(f)

    def list_keys(self, prefix: str, suffix: str) -> list[str]:
        # Normalize prefix to OS path separators for filesystem traversal.
        norm_prefix = prefix.replace("/", os.sep)
        search_root = os.path.join(self._base_dir, norm_prefix) if norm_prefix else self._base_dir
        keys = []
        if not os.path.isdir(search_root):
            return keys
        for dirpath, _dirnames, filenames in os.walk(search_root):
            for filename in filenames:
                full_path = os.path.join(dirpath, filename)
                # Return key relative to base_dir, using forward slashes.
                rel = os.path.relpath(full_path, self._base_dir).replace(os.sep, "/")
                # Check suffix against the full relative key (not just filename),
                # so callers can filter on path components (e.g. "current/run_history.json").
                if suffix and not rel.endswith(suffix):
                    continue
                keys.append(rel)
        return sorted(keys)

    def format_path(self, key: str) -> str:
        # Normalize forward-slash keys to OS path separators so the result is
        # a valid, consistent filesystem path on all platforms.
        return os.path.join(self._base_dir, key.replace("/", os.sep))
