# tools

**Purpose.** Helper scripts run by members or nox sessions; the engine does not import them.

**What is here**
- `batfish_smoke.py` (Phase 0 task 7, owner Hasan): loads a snapshot folder (one with `configs/`) into the
  local Batfish, prints `fileParseStatus`, and exits 0 only if every file is `PASSED` (1 a file did not
  pass, 2 the snapshot path was rejected, 3 Batfish failed or was not reachable). Public functions:
  `validate_snapshot_dir`, `judge_parse_status`, `format_table` (pure, unit-tested) and
  `fetch_parse_status` (Batfish I/O). pybatfish is in the `integration` dependency group.

**Example**
```bash
docker compose up -d
uv run --group integration python tools/batfish_smoke.py tests/integration/fixtures/smoke
```

**Later.** `export_schemas.py` (Phase 0 task 6), then `evidence.py` and the case generators.
