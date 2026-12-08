# tools/experiments

**Purpose.** These are the Phase 1 task 3 Batfish experiments (owner Hasan, M2). They are kept so that every
claim in `docs/batfish_notes.md`, section "Phase 1 experiments", can be reproduced. The engine does not import
them.

**What is here**
- `common.py` has two kinds of code:
  - Pure helpers: the fixture builder (`Edit`, `FixtureSpec`, `render_fixture`, `write_fixture`), the T1 rule
    flows (`T1_FLOWS`), `line_number_of`, `summarise_trace`, `dispositions` and `sorted_unique`.
  - The Batfish edge: `open_session`, `experiment_session`, `load_snapshot`, `records`, `tool_versions`,
    `run_reachability` and `run_main`. Each run works in its own network, `<prefix>-<12 hex digits>` (prefix
    `changetwin-experiments`, or `--network-prefix`), deleted at the end (issue #41).

  `python -m tools.experiments.common --write-fixtures` rebuilds every fixture from `networks/T1`.
- One experiment per script, `exp1_candidates.py` to `exp10_filter_lines.py`. Each prints its output with the
  Batfish and pybatfish versions on the first line:
  1. `exp1_candidates.py`: real IOS lines that Batfish flags, each with a Cisco command reference.
  2. `exp2_line_numbers.py`: whether `parseWarning.Line` is the 1-based file line, for LF and CRLF files.
  3. `exp3_undefined_refs.py`: the `undefinedReferences` columns, and an ACL that is applied but never defined.
  4. `exp4_reachability.py`: `reachability` with SUCCESS and FAILURE on T1, and the dispositions seen.
  5. `exp5_missing_device.py`: what a missing `core.cfg` does (`INSUFFICIENT_INFO`).
  6. `exp6_differential.py`: `differentialReachability` rows and timings, as input to ADR 0007.
  7. `exp7_filters.py`: `testFilters` and `searchFilters` naming the matching ACL line, as input to ADR 0006.
  8. `exp8_root_cause.py` (Phase 2): traces, `testFilters` and `routes` on ACL and route FAIL fixtures
     (ADR 0006).
  9. `exp9_impact.py` (Phase 2): the zone-bounded `differentialReachability` impact query, its row counts,
     timings and a client-side time limit (ADR 0007).
  10. `exp10_filter_lines.py` (Phase 2): `filterLineReachability` on a shadowed and a shadowing ACL line
      (ADR 0013 item 9).

Fixtures are in `tests/integration/fixtures/experiments/`. Each one is T1 plus the edits declared in code.

**Tests.**
- `tests/unit/test_experiments.py` tests the pure parts. It needs no Batfish, and it proves that each committed
  fixture equals T1 plus its declared edits.
- `tests/unit/test_experiments_phase2.py` tests the pure parts of experiments 8 to 10.
- `tests/integration/test_experiments.py` re-runs experiments 2 and 3 in `nox -s integration`;
  `tests/integration/test_batfish_client.py` repeats the key results of experiments 8 and 9 through the
  engine's client.

**Example**
```bash
docker compose up -d
uv run --group integration python -m tools.experiments.exp2_line_numbers
```
