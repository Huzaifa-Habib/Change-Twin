# tools

**Purpose.** Helper scripts run by members or nox sessions; the engine does not import them.

**What is here**
- `batfish_smoke.py` (Phase 0 task 7, owner Hasan): loads a snapshot folder (one with `configs/`) into the
  local Batfish, prints `fileParseStatus`, and exits 0 only if every file is `PASSED` (1 a file did not
  pass, 2 the snapshot path was rejected, 3 Batfish failed or was not reachable). Public functions:
  `validate_snapshot_dir`, `judge_parse_status`, `format_table`, `unique_network_name` (pure,
  unit-tested), `temporary_network` and `fetch_parse_status` (Batfish I/O). Each run uses its own network,
  `changetwin-smoke-<12 hex digits>`, and deletes it at the end, also on failure, so runs that share one
  Batfish service cannot overwrite each other (issue #41). pybatfish is in the `integration` dependency
  group.

- `baseline_check.py` (Phase 1 task 4, owner Hasan): checks that each lab network (default T1, T2, T3) is a
  valid baseline. It validates the network name and folder (they must stay inside `networks/`), the inventory
  and rules, and that every inventory device has exactly one `configs/<device>.cfg`. In Batfish it checks
  that every file `PASSED`, that `layer3Edges` equals the inventory links, and that all six rules hold
  (PROJECT_SPEC section 6 "ok": DENY = any SUCCESS row, ALLOW = no FAILURE row; no rows at all, or any
  `INSUFFICIENT_INFO` trace, also fails). It prints one table per network. Exit codes: 0 all OK, 1 a check
  failed, 2 an input was rejected (nothing sent to Batfish), 3 Batfish failed. Public functions:
  `resolve_network_dir`, `load_network`, `rule_flow`, `traffic_ok`, `judge_rule`, `expected_edges`,
  `compare_edges`, `device_file_problems`, `format_report` (pure, unit-tested), and `check_network` with
  `BatfishBackend` (Batfish I/O, in a `temporary_network`).

- `export_schemas.py` (Phase 0 task 6, owner Huzaifa): writes the JSON Schemas of the four data formats
  from `changetwin/schema.py` to `docs/schemas/` (sorted keys, LF, trailing newline). `--check` writes
  nothing and exits 1 if a committed schema is missing or out of date; `tests/unit/test_schema.py` runs the
  same check. Public functions: `build_schemas`, `render`, `stale_files`, `write_schemas`, `main`.

**Example**
```bash
uv run python -m tools.export_schemas          # regenerate docs/schemas/*.schema.json
uv run python -m tools.export_schemas --check  # exit 1 if they are stale
docker compose up -d
uv run --group integration python tools/batfish_smoke.py tests/integration/fixtures/smoke
uv run --group integration python -m tools.baseline_check          # T1, T2 and T3
```

**Later.** `evidence.py` and the case generators.
