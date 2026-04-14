# Milestone 3.1 — S3 Artifact Publishing

**Branch:** feat/s3-artifact-publishing  
**Base:** feat/sent-to-udm-athena

---

## Objective

Abstract artifact I/O behind an `ArtifactPublisher` interface so that `main.py`
writes to either local filesystem (`--output local`) or AWS S3 (`--output s3`)
without changing publisher logic.

---

## Interface

```python
class ArtifactPublisher:
    def write_json(self, key: str, payload: dict) -> None: ...
    def read_json(self, key: str) -> dict: ...
    def list_keys(self, prefix: str, suffix: str) -> list[str]: ...
    def format_path(self, key: str) -> str: ...
```

- `key` — relative path from artifact root (e.g. `default/local/runs/20260401T000000Z/dlq_operations/summary.json`)
- `format_path` — returns a display-friendly path: filesystem path or `s3://bucket/prefix/key`

---

## Implementations

### LocalArtifactPublisher(base_dir)
- `write_json`: `os.makedirs` + `json.dump`
- `read_json`: `open` + `json.load`
- `list_keys`: `os.walk`, filter by suffix, return relative keys
- `format_path`: `os.path.join(base_dir, key)`

### S3ArtifactPublisher(bucket, prefix="")
- `write_json`: `s3.put_object(Body=json.dumps(payload, indent=2, sort_keys=True))`
- `read_json`: `s3.get_object` + `json.loads`
- `list_keys`: `list_objects_v2` paginator, filter by suffix
- `format_path`: `f"s3://{bucket}/{full_key}"` where `full_key = f"{prefix}/{key}".lstrip("/")`

---

## Configuration

| Variable | Purpose | Required |
|----------|---------|----------|
| `ARTIFACT_BUCKET` | S3 bucket for artifacts | Yes (s3 output only) |
| `ARTIFACT_S3_PREFIX` | Key prefix within bucket | No (default: "") |

Missing `ARTIFACT_BUCKET` with `--output s3` → `sys.exit(1)` with clear error.

---

## main.py Changes

- Add `output: str = "local"` parameter to `run()` and `bootstrap()`
- Create publisher at top of `run()` after mode/executor setup:
  ```python
  publisher = _create_publisher(output)
  ```
- Replace `write_artifact()` + `shutil.copy2()` loop with `publisher.write_json()` calls
- Refactor `_rebuild_run_history(publisher, generated_at, *, client_id, env_id)` — uses publisher for list/read/write
- Refactor `_rebuild_platform_manifest(publisher, generated_at)` — uses publisher for list/read/write
- Keep `shutil` import removal (no longer needed after refactor)

## Key path mappings

| What | Key pattern |
|------|------------|
| Run artifact | `{client}/{env}/runs/{run_id}/{dashboard}/{filename}` |
| Current artifact | `{client}/{env}/current/{dashboard}/{filename}` |
| Run history | `{client}/{env}/current/run_history.json` |
| Platform manifest | `platform-manifest.json` |

---

## cli.py Changes

Add `--output local|s3` to both `run` and `bootstrap` subcommands.

---

## Files Modified / Created

| File | Change |
|------|--------|
| `src/publisher/output/__init__.py` | New — exports `ArtifactPublisher`, `LocalArtifactPublisher`, `S3ArtifactPublisher` |
| `src/publisher/output/base.py` | New — abstract base |
| `src/publisher/output/local_publisher.py` | New — filesystem implementation |
| `src/publisher/output/s3_publisher.py` | New — S3 implementation |
| `src/publisher/main.py` | Refactor write/read/list with publisher |
| `src/publisher/cli.py` | Add `--output` flag |
| `src/publisher/tests/test_output.py` | New — output tests |

---

## Acceptance Gates

| Gate | Verification |
|------|-------------|
| 1 — Output selection | `--output local` creates `LocalArtifactPublisher`; `--output s3` creates `S3ArtifactPublisher` |
| 2 — Local regression | All existing local tests pass unchanged |
| 3 — S3 path correctness | Keys match expected patterns (mocked boto3) |
| 4 — run_history via publisher | `_rebuild_run_history` uses publisher for all I/O |
| 5 — platform-manifest via publisher | `_rebuild_platform_manifest` uses publisher for all I/O |
| 6 — Missing ARTIFACT_BUCKET exits | `sys.exit(1)` with clear message |
| 7 — Default output is local | `run()` signature default verified in tests |
| 8 — All tests pass | Full suite green (≥69 prior + new tests) |
