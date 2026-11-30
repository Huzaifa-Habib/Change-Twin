# tests/golden

**Purpose.** Golden regression results for the demo and pilot cases. Any difference from a fresh run fails CI.

**Format.** One `*.json` file per case per workflow: a `result.json` (PROJECT_SPEC section 4) with the
volatile fields `created_at` and `git_commit` removed. `nox -s regression` checks that every file is valid
UTF-8 JSON with at least `case_id`, `workflow` and a non-empty `rules` list whose items have `rule` and a
`verdict` of PASS, FAIL or UNKNOWN. Only `*.json` files and this README may live here. Any other file, a
symlink, or a duplicate `(case_id, workflow)` fails the check.

**Changing goldens.** Only through `nox -s update-golden -- --reason "<why>"`, and only with the user's
approval. The reason is appended to `docs/golden-changes.md`.

**Status.** Empty in Phase 0 (`regression: 0 golden cases`). Golden files and the comparison with fresh
results arrive with the engine in Phase 2.
