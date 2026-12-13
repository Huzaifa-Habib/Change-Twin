# tests/golden

**Purpose.** Golden regression results for the demo cases (and, from Phase 3, the pilot cases). Any difference
from a fresh run fails `nox -s regression` and CI.

**Layout.** `<set>/<case>/<workflow>.json`, for example `demo/case1/changetwin.json`. The `demo` set holds
the five demo cases (`cases/demo/case1` to `case5`) under the three workflows `batfish_only`, `any_warning`
and `changetwin`: 15 files. Set, case and workflow names must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`, and
every path must stay inside this folder.

**Format.** Each file is a `result.json` (PROJECT_SPEC section 4, `schema.ResultBody`) with the volatile
fields `created_at` and `git_commit` removed, written as sorted, two-space indented UTF-8 JSON with one LF at
the end. The same result always gives the same bytes. Only `*.json` files and this README may live here; any
other file, a symlink, or a duplicate `(case_id, workflow)` fails the check.

**How they are made.** Only the generator writes them: `changetwin/golden.py` runs every case offline from the
saved Batfish answers in `evidence/demo/<case>/` through the pipeline (`changetwin.pipeline.run_case`, the
same code as `python -m changetwin.cli --offline`). Nobody hand-writes or edits a golden file, and Batfish
output is never edited.

**What the check does.** `nox -s regression` (`python -m changetwin.golden check tests/golden`) validates
every file, generates fresh results and fails on any byte difference (showing the first diff lines), a
missing file, or a `*.json` file the generator does not produce.

**Changing goldens.** Only through `nox -s update-golden -- --reason "<why>"`, and only with the user's
approval. The tool refuses an empty, multi-line or over-long reason before it writes anything, rewrites the
changed files, and appends the reason to `docs/golden-changes.md` marked `(user approval: pending)`. A team
member replaces the marker with who approved and when.

**Expected verdicts.** The R1 to R6 letters the demo files must show were confirmed before any run; they are
recorded in `cases/demo/LOG.md` and checked by `tests/unit/test_golden_demo.py`.
