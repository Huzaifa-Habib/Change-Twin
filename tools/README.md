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

- `evidence.py` (Phase 1 task 6, owner Hasan): saves the raw Batfish facts of a case's `old` and `new`
  snapshots (PROJECT_SPEC section 6) to `evidence/<group>/<case>/`: `fileParseStatus`, `initIssues`,
  `parseWarning`, `layer3Edges` and `undefinedReferences` of each snapshot, `reachability` for every rule with
  `SUCCESS` and with `FAILURE`, and `differentialReachability` (new against old) for every rule. Each answer
  file is the answer pybatfish returned. `manifest.json` records the Batfish, API and pybatfish versions, the
  image pinned in `docker-compose.yml`, the SHA-256 and size of every input file, the run time and the SHA-256
  of every evidence file; `summary.txt`/`summary.json` give counts and dispositions (no verdict) and
  `change.diff` the config change. Passwords and community strings are masked in these copies only (in the
  answer rows and the diff); Batfish is always given the case files unmasked (threat model C34, C35). Inputs
  are validated first (names, folders inside `cases/`, schema, plain `*.cfg` files only); a run writes into a
  fresh folder and replaces the old evidence only when every file was written. Exit codes: 0 written, 2 an
  input was rejected (nothing sent to Batfish), 3 Batfish failed. Public functions: `mask_line`,
  `mask_text`, `mask_value`, `mask_answer`, `sha256_bytes`, `file_manifest`, `load_case_inputs`,
  `build_summary`, `format_summary`, `compare_evidence` (pure, unit-tested in `tests/unit/test_evidence.py`),
  and `run_cases` with `BatfishEvidenceBackend` (Batfish I/O, one `temporary_network` per case).
  `tests/integration/test_evidence.py` regenerates case 1 and compares it with the saved copy, ignoring
  only the run time, the versions, the output hashes and each answer's random `instanceName`.
  The masking functions come from `changetwin.masking` (M1) and are re-exported. **Hash chain** (Phase 2 task
  13, ADR 0013 item 6): every write adds a link. `manifest.json` is the head; `prev_manifest_sha256` is the
  SHA-256 of the previous head in canonical form (`canonical_json`: UTF-8, sorted keys, no extra whitespace,
  one LF), kept as `chain/<hash>.json`; `result_sha256` maps each workflow to the SHA-256 of
  `results/<workflow>/result.json`. `python -m tools.evidence seal <case>` runs the pipeline on the saved
  evidence (no Batfish) and adds a link with the results; `python -m tools.evidence verify <case>` recomputes
  every output, input, result and link hash and names each mismatch with the file and both hashes (exit 0
  all match, 1 a mismatch, 2 bad input). It never repairs anything. The chain detects edits; it cannot stop
  someone who rewrites every manifest from the edited one onward. Public functions: `canonical_json`,
  `manifest_sha256`, `seal_results`, `seal_case`, `verify_evidence`.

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
uv run --group integration python -m tools.evidence                # every demo case
uv run --group integration python -m tools.evidence case1 case5     # chosen cases
uv run python -m tools.evidence verify                             # every demo case's hashes and chain
uv run python -m tools.evidence seal case1 --git-commit <sha>      # results from the saved evidence
```

**Later.** The case generators.
