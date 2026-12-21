"""Tests for ``ml/run_eval.py`` and the verdict metrics in ``ml/metrics.py`` (Phase 3 task 4).

Levels of test in this file:

- unit: each metric on hand-made tables, including zero cases and empty rows; the decision record;
  the synthetic draw; the table builders; the output-folder checks;
- module: :func:`ml.run_eval.load_decisions` on copied case folders and result files (skipped,
  all skipped, mismatches, path refusals);
- architecture: ``ml/run_eval.py`` and ``ml/metrics.py`` import nothing from ``api``, ``web``,
  ``tools`` or ``pybatfish``, name no case folder in a string, and never ``print``;
- functional: the command line on the five demo cases' golden results, checked against the
  confirmed workflow table in ``cases/demo/LOG.md``;
- Hypothesis: rates stay in [0, 1] (or are undefined) and counts add up.

The expected verdicts used here are the ones already confirmed by a member in the demo case files,
or random synthetic ones with ``SYN-*`` ids. No severity label appears anywhere (CLAUDE.md).
"""

from __future__ import annotations

import ast
import csv
import json
import shutil
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin.errors import (
    ChangeTwinError,
    GoldenFileError,
    SchemaError,
    TrainingError,
    UnsafePathError,
)
from changetwin.schema import MAX_FILE_BYTES, RuleId, Verdict, Workflow
from ml import run_eval
from ml.metrics import (
    VERDICT_ORDER,
    VerdictCounts,
    accuracy,
    false_pass_count,
    false_pass_rate,
    unnecessary_unknown_count,
    unnecessary_unknown_rate,
)
from ml.run_eval import (
    DRY_RUN_LABEL,
    EXIT_DATA_ERROR,
    EXIT_OK,
    EXIT_USAGE,
    SOURCE_SAVED,
    SOURCE_SYNTHETIC,
    WORKFLOW_ORDER,
    Decision,
    LoadedCases,
    check_output_dir,
    confusion_rows,
    load_decisions,
    load_saved_result,
    render_markdown,
    summarise,
    summary_rows,
    synthetic_decisions,
    write_outputs,
)

P, F, U = Verdict.PASS, Verdict.FAIL, Verdict.UNKNOWN
BO, AW, CT = Workflow.BATFISH_ONLY, Workflow.ANY_WARNING, Workflow.CHANGETWIN
ROOT = Path(__file__).parents[2]
DEMO_CASES = ROOT / "cases" / "demo"
DEMO_GOLDEN = ROOT / "tests" / "golden" / "demo"
DEMO_NAMES = ("case1", "case2", "case3", "case4", "case5")
ML_FILES = ("ml/run_eval.py", "ml/metrics.py")
THREE_QUARTERS = 0.75
HALF = 0.5
SYN_CASES = 10
TABLE_ROWS = 6  # two sources x three workflows, or two rules x three expected rows

verdicts = st.sampled_from(VERDICT_ORDER)
pairs = st.lists(st.tuples(verdicts, verdicts), max_size=200)


def table(*items: tuple[Verdict, Verdict]) -> VerdictCounts:
    return VerdictCounts.from_pairs(items)


def copy_case(name: str, dest: Path, *, confirmed: bool = True) -> Path:
    """Copy one demo case's ``case.yaml`` into ``dest/<name>``; optionally mark it unconfirmed."""
    folder = dest / name
    folder.mkdir(parents=True)
    text = (DEMO_CASES / name / "case.yaml").read_text(encoding="utf-8")
    if not confirmed:
        text = text.replace("expected_confirmed_by: Huzaifa", "expected_confirmed_by: null")
        assert "expected_confirmed_by: null" in text
    (folder / "case.yaml").write_text(text, encoding="utf-8")
    return folder


def copy_results(name: str, dest: Path) -> Path:
    """Copy one demo case's three golden files into ``dest/<name>``."""
    shutil.copytree(DEMO_GOLDEN / name, dest / name)
    return dest


# ---------------------------------------------------------------- metrics (unit)


def test_empty_table_has_nine_zero_cells_and_undefined_rates() -> None:
    empty = table()
    assert empty.total == 0
    assert empty.correct == 0
    assert all(empty.count(e, a) == 0 for e in VERDICT_ORDER for a in VERDICT_ORDER)
    assert accuracy(empty) is None
    assert false_pass_rate(empty) is None
    assert unnecessary_unknown_rate(empty) is None
    assert false_pass_count(empty) == 0
    assert unnecessary_unknown_count(empty) == 0


def test_accuracy_counts_the_diagonal() -> None:
    assert accuracy(table((P, P), (F, F), (U, U), (U, P))) == THREE_QUARTERS
    assert accuracy(table((P, F))) == 0.0


@pytest.mark.parametrize(
    ("pair", "is_false_pass"),
    [((F, P), True), ((U, P), True), ((P, P), False), ((F, U), False), ((U, F), False)],
)
def test_false_pass_definition(pair: tuple[Verdict, Verdict], is_false_pass: bool) -> None:
    assert false_pass_count(table(pair)) == int(is_false_pass)


@pytest.mark.parametrize(
    ("pair", "is_unnecessary"),
    [((P, U), True), ((F, U), True), ((U, U), False), ((P, F), False), ((F, P), False)],
)
def test_unnecessary_unknown_definition(
    pair: tuple[Verdict, Verdict], is_unnecessary: bool
) -> None:
    assert unnecessary_unknown_count(table(pair)) == int(is_unnecessary)


def test_rates_use_the_at_risk_denominators() -> None:
    # 3 decisions expected FAIL or UNKNOWN (one answered PASS), 2 expected PASS or FAIL.
    data = table((U, P), (U, U), (F, F), (P, U))
    assert false_pass_rate(data) == pytest.approx(1 / 3)
    assert unnecessary_unknown_rate(data) == pytest.approx(1 / 2)


def test_rates_are_undefined_when_their_rows_are_empty() -> None:
    only_pass = table((P, P), (P, U))
    assert false_pass_rate(only_pass) is None
    assert unnecessary_unknown_rate(only_pass) == HALF
    only_unknown = table((U, U))
    assert unnecessary_unknown_rate(only_unknown) is None
    assert false_pass_rate(only_unknown) == 0.0


def test_workflow_that_never_answers_unknown_still_has_the_column() -> None:
    data = table((U, P), (P, P))
    assert data.count(U, U) == 0
    assert data.count(P, U) == 0


def test_from_pairs_accepts_strings_and_refuses_bad_verdicts() -> None:
    assert table(("PASS", "FAIL")).count(P, F) == 1  # type: ignore[arg-type]
    with pytest.raises(TrainingError, match="not PASS, FAIL or UNKNOWN"):
        table(("PASS", "MAYBE"))  # type: ignore[arg-type]


def test_table_refuses_missing_cells_and_bad_counts() -> None:
    full = {(e, a): 0 for e in VERDICT_ORDER for a in VERDICT_ORDER}
    with pytest.raises(TrainingError, match="nine"):
        VerdictCounts({(P, P): 1})
    with pytest.raises(TrainingError, match="whole number"):
        VerdictCounts({**full, (P, P): -1})
    with pytest.raises(TrainingError, match="whole number"):
        VerdictCounts({**full, (P, P): True})
    with pytest.raises(TrainingError, match="whole number"):
        VerdictCounts({**full, (P, P): 1.0})  # type: ignore[dict-item]


def test_table_is_read_only() -> None:
    source = {(e, a): 0 for e in VERDICT_ORDER for a in VERDICT_ORDER}
    data = VerdictCounts(source)
    source[(P, P)] = 5
    assert data.count(P, P) == 0
    with pytest.raises(TypeError):
        data.cells[(P, P)] = 1  # type: ignore[index]


# ---------------------------------------------------------------- metrics (Hypothesis)


@given(pairs)
def test_counts_add_up(items: list[tuple[Verdict, Verdict]]) -> None:
    data = VerdictCounts.from_pairs(items)
    assert data.total == len(items)
    assert sum(data.cells.values()) == len(items)
    assert data.correct == sum(1 for e, a in items if e == a)
    risky = data.expected_in(frozenset({F, U}))
    definite = data.expected_in(frozenset({P, F}))
    assert risky + data.expected_in(frozenset({P})) == data.total
    assert 0 <= false_pass_count(data) <= risky
    assert 0 <= unnecessary_unknown_count(data) <= definite
    assert false_pass_count(data) == sum(1 for e, a in items if e != P and a == P)
    assert unnecessary_unknown_count(data) == sum(1 for e, a in items if e != U and a == U)


@given(pairs)
def test_rates_are_in_unit_interval_or_undefined(items: list[tuple[Verdict, Verdict]]) -> None:
    data = VerdictCounts.from_pairs(items)
    for value in (accuracy(data), false_pass_rate(data), unnecessary_unknown_rate(data)):
        assert value is None or 0.0 <= value <= 1.0
    assert (accuracy(data) is None) == (not items)


@given(pairs)
def test_table_does_not_depend_on_order(items: list[tuple[Verdict, Verdict]]) -> None:
    assert VerdictCounts.from_pairs(items) == VerdictCounts.from_pairs(reversed(items))


# ---------------------------------------------------------------- decisions and synthetic draw


def test_decision_normalises_values() -> None:
    decision = Decision(SOURCE_SAVED, "T1-ACL-01", "changetwin", "R2", "FAIL", "PASS")  # type: ignore[arg-type]
    assert decision.workflow is CT
    assert decision.rule is RuleId.R2
    assert (decision.expected, decision.answered) == (F, P)


@pytest.mark.parametrize(
    ("source", "case_id", "workflow", "match"),
    [
        ("other", "T1-ACL-01", "changetwin", "unknown source"),
        (SOURCE_SAVED, "../x", "changetwin", "does not match"),
        (SOURCE_SAVED, "SYN-0001", "changetwin", "only synthetic"),
        (SOURCE_SYNTHETIC, "T1-ACL-01", "changetwin", "only synthetic"),
        (SOURCE_SAVED, "T1-ACL-01", "no_such_workflow", "bad workflow"),
    ],
)
def test_decision_refuses_bad_values(source: str, case_id: str, workflow: str, match: str) -> None:
    with pytest.raises(TrainingError, match=match):
        Decision(source, case_id, workflow, RuleId.R1, P, P)  # type: ignore[arg-type]


def test_synthetic_decisions_are_seeded_and_marked() -> None:
    first = synthetic_decisions(seed=5, cases=SYN_CASES)
    assert first == synthetic_decisions(seed=5, cases=SYN_CASES)
    assert first != synthetic_decisions(seed=6, cases=SYN_CASES)
    assert len(first) == 3 * SYN_CASES
    assert all(d.source == SOURCE_SYNTHETIC and d.case_id.startswith("SYN-") for d in first)
    for start in range(0, 3 * SYN_CASES, 3):
        block = first[start : start + 3]
        assert [d.workflow for d in block] == list(WORKFLOW_ORDER)
        assert len({(d.case_id, d.rule, d.expected) for d in block}) == 1
    assert synthetic_decisions(seed=5, cases=0) == ()


@pytest.mark.parametrize("cases", [-1, run_eval.MAX_SYNTHETIC_CASES + 1])
def test_synthetic_decisions_refuse_out_of_range(cases: int) -> None:
    with pytest.raises(TrainingError, match="synthetic cases"):
        synthetic_decisions(seed=1, cases=cases)


# ---------------------------------------------------------------- tables


def test_summarise_gives_every_workflow_a_row_even_with_zero_cases() -> None:
    rows = summarise(())
    assert [(r.source, r.workflow) for r in rows] == [
        (s, w) for s in (SOURCE_SAVED, SOURCE_SYNTHETIC) for w in WORKFLOW_ORDER
    ]
    assert all(r.table.total == 0 for r in rows)
    csv_rows = summary_rows(rows, skipped=3)
    assert all(row[0] == DRY_RUN_LABEL for row in csv_rows)
    assert csv_rows[0][3:6] == ("0", "0", "n/a")
    assert [row[-1] for row in csv_rows] == ["3", "3", "3", "0", "0", "0"]


def test_summarise_splits_sources_and_workflows() -> None:
    decisions = (
        Decision(SOURCE_SAVED, "T1-ACL-01", BO, RuleId.R1, F, P),
        Decision(SOURCE_SAVED, "T1-ACL-01", CT, RuleId.R1, F, F),
        Decision(SOURCE_SYNTHETIC, "SYN-0001", BO, RuleId.R1, U, U),
    )
    by_key = {(r.source, r.workflow): r.table for r in summarise(decisions)}
    assert false_pass_count(by_key[(SOURCE_SAVED, BO)]) == 1
    assert accuracy(by_key[(SOURCE_SAVED, CT)]) == 1.0
    assert by_key[(SOURCE_SAVED, AW)].total == 0
    assert by_key[(SOURCE_SYNTHETIC, BO)].count(U, U) == 1


def test_confusion_rows_per_rule() -> None:
    decisions = (
        Decision(SOURCE_SAVED, "T1-ACL-01", BO, RuleId.R1, F, P),
        Decision(SOURCE_SAVED, "T1-ACL-02", BO, RuleId.R3, P, U),
    )
    rows = confusion_rows(decisions)
    assert len(rows) == TABLE_ROWS
    assert rows[0] == (DRY_RUN_LABEL, "saved", "batfish_only", "R1", "PASS", "0", "0", "0")
    assert rows[1] == (DRY_RUN_LABEL, "saved", "batfish_only", "R1", "FAIL", "1", "0", "0")
    assert rows[3] == (DRY_RUN_LABEL, "saved", "batfish_only", "R3", "PASS", "0", "0", "1")
    assert confusion_rows(()) == ()


def test_markdown_is_labelled_and_handles_no_decisions() -> None:
    loaded = LoadedCases((), (), ("T1-ACL-01",))
    text = render_markdown(summarise(()), (), loaded, synthetic_cases=0, seed=1)
    assert text.startswith("# Dry run — not evaluation results\n")
    assert "not evaluation results" in text
    assert "No decisions were scored." in text
    assert "skipped (`expected_confirmed_by: null`): 1 (T1-ACL-01)" in text
    assert text.endswith("|\n") or text.endswith(".\n")
    assert not text.endswith("\n\n")


# ---------------------------------------------------------------- loading (module)


def test_load_decisions_on_one_confirmed_case(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    results = copy_results("case1", tmp_path / "results")
    loaded = load_decisions([folder], results, golden=True)
    assert loaded.scored == ("T1-INC-DEV-01",)
    assert loaded.skipped == ()
    assert [(d.workflow, d.answered) for d in loaded.decisions] == [(BO, P), (AW, P), (CT, U)]
    assert all(d.expected == U and d.rule == RuleId.R1 for d in loaded.decisions)


def test_unconfirmed_case_is_skipped_and_its_results_not_read(tmp_path: Path) -> None:
    confirmed = copy_case("case5", tmp_path / "cases")
    draft = copy_case("case1", tmp_path / "cases", confirmed=False)
    results = copy_results("case5", tmp_path / "results")  # no results for the draft at all
    loaded = load_decisions([draft, confirmed], results, golden=True)
    assert loaded.skipped == ("T1-INC-DEV-01",)
    assert loaded.scored == ("T1-SAFE-UW-01",)
    assert {d.case_id for d in loaded.decisions} == {"T1-SAFE-UW-01"}


def test_all_skipped_needs_no_results_folder(tmp_path: Path) -> None:
    drafts = [copy_case(n, tmp_path, confirmed=False) for n in ("case1", "case2")]
    loaded = load_decisions(drafts, None, golden=True)
    assert loaded == LoadedCases((), (), ("T1-INC-DEV-01", "T1-INC-LNK-01"))
    by_workflow = summarise(loaded.decisions, sources=(SOURCE_SAVED,))
    assert all(accuracy(r.table) is None for r in by_workflow)


def test_zero_cases() -> None:
    assert load_decisions([], None, golden=False) == LoadedCases((), (), ())


def test_confirmed_case_without_results_folder_is_refused(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path)
    with pytest.raises(TrainingError, match="--results"):
        load_decisions([folder], None, golden=True)


def test_missing_result_file_is_refused(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    results = tmp_path / "results"
    (results / "case1").mkdir(parents=True)
    with pytest.raises(SchemaError, match="result file missing"):
        load_decisions([folder], results, golden=True)


def test_result_for_another_workflow_is_refused(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    results = copy_results("case1", tmp_path / "results")
    shutil.copyfile(results / "case1" / "changetwin.json", results / "case1" / "batfish_only.json")
    with pytest.raises(SchemaError, match="holds workflow changetwin"):
        load_decisions([folder], results, golden=True)


def test_result_for_another_case_is_refused(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    results = tmp_path / "results"
    shutil.copytree(DEMO_GOLDEN / "case2", results / "case1")
    with pytest.raises(SchemaError, match=r"does not match case\.yaml"):
        load_decisions([folder], results, golden=True)


def test_duplicate_folder_names_and_case_ids_are_refused(tmp_path: Path) -> None:
    first = copy_case("case1", tmp_path / "a", confirmed=False)
    second = copy_case("case1", tmp_path / "b", confirmed=False)
    with pytest.raises(TrainingError, match="given twice"):
        load_decisions([first, second], None, golden=True)
    renamed = tmp_path / "c" / "other"
    shutil.copytree(first, renamed)
    with pytest.raises(TrainingError, match="case id T1-INC-DEV-01 given twice"):
        load_decisions([first, renamed], tmp_path, golden=True)


@pytest.mark.parametrize("name", ["bad name", "-dash", "x" * 65])
def test_bad_case_folder_names_are_refused(tmp_path: Path, name: str) -> None:
    folder = tmp_path / name
    folder.mkdir()
    with pytest.raises(UnsafePathError, match="does not match"):
        load_decisions([folder], None, golden=True)


def test_dotdot_and_non_folders_are_refused(tmp_path: Path) -> None:
    with pytest.raises(UnsafePathError, match=r"\.\."):
        load_decisions([tmp_path / "x" / ".." / "case1"], None, golden=True)
    (tmp_path / "file1").write_text("x", encoding="utf-8")
    with pytest.raises(UnsafePathError, match="not a folder"):
        load_decisions([tmp_path / "file1"], None, golden=True)


def test_symlinked_case_folder_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = copy_case("case1", tmp_path)
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == folder or real(self))
    with pytest.raises(UnsafePathError, match="symlinks are refused"):
        load_decisions([folder], None, golden=True)


def test_result_path_cannot_leave_the_results_folder(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    with pytest.raises(UnsafePathError):
        load_decisions([folder], tmp_path / "no-such-results", golden=True)


def test_missing_case_yaml_is_a_schema_error(tmp_path: Path) -> None:
    (tmp_path / "case9").mkdir()
    with pytest.raises(SchemaError):
        load_decisions([tmp_path / "case9"], None, golden=True)


# ---------------------------------------------------------------- one result file


def test_full_result_files_load_through_load_result(tmp_path: Path) -> None:
    data = json.loads((DEMO_GOLDEN / "case5" / "changetwin.json").read_text(encoding="utf-8"))
    data["git_commit"] = "abcdef0"
    data["created_at"] = "2026-12-21T00:00:00Z"
    path = tmp_path / "changetwin.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = load_saved_result(path, golden=False)
    assert result.workflow == CT
    with pytest.raises(GoldenFileError, match="volatile"):
        load_saved_result(path, golden=True)


def test_golden_file_is_refused_as_a_full_result() -> None:
    with pytest.raises(SchemaError):
        load_saved_result(DEMO_GOLDEN / "case5" / "changetwin.json", golden=False)


def test_oversized_golden_file_is_refused_before_parsing(tmp_path: Path) -> None:
    path = tmp_path / "changetwin.json"
    path.write_bytes(b" " * (MAX_FILE_BYTES + 1))
    with pytest.raises(SchemaError, match="larger than"):
        load_saved_result(path, golden=True)


def test_symlinked_result_file_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "changetwin.json"
    shutil.copyfile(DEMO_GOLDEN / "case5" / "changetwin.json", path)
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == path or real(self))
    with pytest.raises(SchemaError, match="not a regular file"):
        load_saved_result(path, golden=True)


# ---------------------------------------------------------------- output folder


def test_default_output_is_a_fresh_temporary_folder() -> None:
    assert check_output_dir(None, allow_repo=False) is None
    folder = write_outputs(None, {"summary.csv": "x\n"})
    try:
        assert folder.name.startswith(run_eval.TEMP_PREFIX)
        assert not folder.resolve().is_relative_to(ROOT.resolve())
        assert (folder / "summary.csv").read_text(encoding="utf-8") == "x\n"
    finally:
        shutil.rmtree(folder)


def test_temporary_folder_inside_the_repo_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_eval.tempfile, "gettempdir", lambda: str(ROOT / "ml"))
    with pytest.raises(UnsafePathError, match="inside the repository"):
        check_output_dir(None, allow_repo=False)
    assert check_output_dir(None, allow_repo=True) is None


def test_output_inside_the_repo_needs_the_flag() -> None:
    inside = ROOT / "results-dry-run-never-created"
    with pytest.raises(UnsafePathError, match="--allow-repo-output"):
        check_output_dir(inside, allow_repo=False)
    assert check_output_dir(inside, allow_repo=True) == inside
    assert not inside.exists()


def test_output_folder_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert check_output_dir(tmp_path / "new", allow_repo=False) == tmp_path / "new"
    (tmp_path / "empty").mkdir()
    assert check_output_dir(tmp_path / "empty", allow_repo=False) == tmp_path / "empty"
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.txt").write_text("a", encoding="utf-8")
    with pytest.raises(UnsafePathError, match="new or empty"):
        check_output_dir(tmp_path / "full", allow_repo=False)
    (tmp_path / "file").write_text("a", encoding="utf-8")
    with pytest.raises(UnsafePathError, match="new or empty"):
        check_output_dir(tmp_path / "file", allow_repo=False)
    with pytest.raises(UnsafePathError, match="parent"):
        check_output_dir(tmp_path / "no" / "such", allow_repo=False)
    with pytest.raises(UnsafePathError, match=r"\.\."):
        check_output_dir(tmp_path / "x" / ".." / "y", allow_repo=False)
    link = tmp_path / "link"
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == link or real(self))
    with pytest.raises(UnsafePathError, match="symlink"):
        check_output_dir(link, allow_repo=False)


def test_write_outputs_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "out"
    assert write_outputs(target, {"summary.md": "a\n"}) == target
    with pytest.raises(FileExistsError):
        write_outputs(target, {"summary.md": "b\n"})
    assert (target / "summary.md").read_text(encoding="utf-8") == "a\n"


# ---------------------------------------------------------------- command line (functional)


def run_demo(tmp_path: Path, *extra: str) -> tuple[int, Path]:
    out = tmp_path / "out"
    args = [
        "--dry-run",
        *(str(DEMO_CASES / n) for n in DEMO_NAMES),
        "--results",
        str(DEMO_GOLDEN),
        "--golden",
        "--out",
        str(out),
        *extra,
    ]
    return run_eval.main(args), out


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_cli_on_the_demo_goldens_matches_the_confirmed_table(tmp_path: Path) -> None:
    # cases/demo/LOG.md (5 Dec 2026): R1 per workflow, confirmed before any run.
    #   batfish_only: case1-4 false PASS, case5 PASS
    #   any_warning:  case1-2 false PASS, case3-4 UNKNOWN, case5 unnecessary UNKNOWN
    #   changetwin:   all five as expected
    code, out = run_demo(tmp_path)
    assert code == EXIT_OK
    assert sorted(p.name for p in out.iterdir()) == ["confusion.csv", "summary.csv", "summary.md"]
    rows = {(r["source"], r["workflow"]): r for r in read_csv(out / "summary.csv")}
    assert all(r["label"] == DRY_RUN_LABEL for r in rows.values())
    expected = {
        "batfish_only": ("5", "1", "0.2000", "4", "1.0000", "0", "0.0000"),
        "any_warning": ("5", "2", "0.4000", "2", "0.5000", "1", "1.0000"),
        "changetwin": ("5", "5", "1.0000", "0", "0.0000", "0", "0.0000"),
    }
    keys = (
        "scored",
        "correct",
        "accuracy",
        "false_pass",
        "false_pass_rate",
        "unnecessary_unknown",
        "unnecessary_unknown_rate",
    )
    for workflow, values in expected.items():
        assert tuple(rows[("saved", workflow)][k] for k in keys) == values
        assert rows[("synthetic", workflow)]["scored"] == "0"
    confusion = read_csv(out / "confusion.csv")
    assert {r["rule"] for r in confusion} == {"R1"}
    assert all(r["label"] == DRY_RUN_LABEL for r in confusion)
    text = (out / "summary.md").read_text(encoding="utf-8")
    assert text.startswith("# Dry run — not evaluation results")
    assert "Saved cases scored (expected verdict confirmed): 5" in text


def test_cli_adds_synthetic_rows_separately(tmp_path: Path) -> None:
    code, out = run_demo(tmp_path, "--synthetic", "20", "--seed", "3")
    assert code == EXIT_OK
    rows = read_csv(out / "summary.csv")
    synthetic = [r for r in rows if r["source"] == "synthetic"]
    assert [r["scored"] for r in synthetic] == ["20", "20", "20"]
    assert [r["scored"] for r in rows if r["source"] == "saved"] == ["5", "5", "5"]


def test_cli_output_is_reproducible(tmp_path: Path) -> None:
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        assert run_demo(tmp_path / name, "--synthetic", "7")[0] == EXIT_OK
    for name in run_eval.OUTPUT_FILES:
        assert (tmp_path / "a" / "out" / name).read_bytes() == (
            tmp_path / "b" / "out" / name
        ).read_bytes()


def test_cli_with_zero_cases_writes_empty_tables(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    out = tmp_path / "out"
    assert run_eval.main(["--dry-run", "--out", str(out)]) == EXIT_OK
    assert "no decision was scored" in caplog.text
    rows = read_csv(out / "summary.csv")
    assert len(rows) == TABLE_ROWS
    assert {r["accuracy"] for r in rows} == {"n/a"}
    assert read_csv(out / "confusion.csv") == []


def test_cli_default_output_is_temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_eval.tempfile, "tempdir", str(tmp_path))
    assert run_eval.main(["--dry-run", "--synthetic", "2"]) == EXIT_OK
    (made,) = tmp_path.iterdir()
    assert made.name.startswith(run_eval.TEMP_PREFIX)
    assert (made / "summary.md").exists()


def test_cli_without_dry_run_is_refused(tmp_path: Path) -> None:
    assert run_eval.main(["--out", str(tmp_path / "out")]) == EXIT_USAGE
    assert not (tmp_path / "out").exists()


def test_cli_bad_arguments_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_eval.main(["--dry-run", "--synthetic", "many"]) == EXIT_USAGE
    assert run_eval.main(["--help"]) == EXIT_OK
    assert "Exit codes" in capsys.readouterr().out


def test_cli_refuses_output_inside_the_repo() -> None:
    target = ROOT / "results-dry-run-never-created"
    assert run_eval.main(["--dry-run", "--out", str(target)]) == EXIT_USAGE
    assert not target.exists()


def test_cli_bad_input_exits_1(tmp_path: Path) -> None:
    folder = copy_case("case1", tmp_path / "cases")
    code = run_eval.main(
        ["--dry-run", str(folder), "--results", str(tmp_path), "--out", str(tmp_path / "o")]
    )
    assert code == EXIT_DATA_ERROR
    assert not (tmp_path / "o").exists()
    assert run_eval.main(["--dry-run", "--synthetic", "-1", "--out", str(tmp_path / "o")]) == 1


def test_cli_write_failure_exits_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(target: Path | None, texts: dict[str, str]) -> Path:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(run_eval, "write_outputs", fail)
    assert run_eval.main(["--dry-run", "--out", str(tmp_path / "o")]) == EXIT_DATA_ERROR


def test_errors_are_changetwin_errors() -> None:
    assert issubclass(TrainingError, ChangeTwinError)
    assert issubclass(UnsafePathError, ChangeTwinError)


# ---------------------------------------------------------------- architecture


def _tree(relative: str) -> ast.Module:
    return ast.parse((ROOT / relative).read_text(encoding="utf-8"))


def _imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("relative", ML_FILES)
def test_no_api_web_tools_or_pybatfish_imports(relative: str) -> None:
    tops = {name.split(".")[0] for name in _imports(_tree(relative))}
    assert not tops & {"api", "web", "tools", "pybatfish"}


@pytest.mark.parametrize("relative", ML_FILES)
def test_no_print_and_no_case_folder_literal(relative: str) -> None:
    tree = _tree(relative)
    calls = [
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    ]
    assert "print" not in calls
    literals = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    assert not [text for text in literals if "cases/" in text or "cases\\" in text]


def test_metrics_module_stays_free_of_io() -> None:
    assert not _imports(_tree("ml/metrics.py")) & {
        "os",
        "pathlib",
        "csv",
        "io",
        "tempfile",
        "changetwin.golden",
    }
