"""Tests for changetwin.golden: loading, generating, comparing, writing and the change log.

The generator runs the real demo cases from the committed evidence (offline, no Batfish). It runs
once per module (the ``generated`` fixture); the command-line tests reuse that output through
``monkeypatch`` except where a real run is the point of the test.
"""

import contextlib
import datetime as dt
import json
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import golden
from changetwin.errors import ChangeTwinError, GoldenFileError, UnsafePathError
from changetwin.golden import (
    GOLDEN_SETS,
    MAX_DIFF_LINES,
    MAX_REASON_LENGTH,
    PENDING_APPROVAL,
    VOLATILE_FIELDS,
    GoldenCase,
    check_name,
    compare_golden,
    format_change_line,
    generate_golden,
    golden_body,
    golden_bytes,
    golden_relpath,
    load_golden_case,
    load_golden_dir,
    main,
    record_golden_change,
    summary_line,
    write_golden,
)
from changetwin.schema import Result, ResultBody, Verdict, Workflow

TODAY = dt.date(2026, 11, 30)
ARGPARSE_USAGE_ERROR = 2

ROOT = Path(__file__).parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence"
GOLDEN = ROOT / "tests" / "golden"
EXAMPLE_RESULT = ROOT / "docs" / "schemas" / "examples" / "result.json"
FILES_PER_CASE = 3
SKIPPED = {"C1": "skipped", "C2": "skipped", "C3": "skipped"}


def valid_case(case_id: str = "T1-INC-DEV-01", workflow: str = "changetwin") -> dict[str, object]:
    """A valid golden body: the committed example result without its volatile fields.

    For the baseline workflows the gate checks are skipped, the verdict is the Batfish verdict, and
    the Phase 2 and Phase 3 sections, which only the changetwin workflow sets, are left out.
    """
    data: dict[str, Any] = json.loads(EXAMPLE_RESULT.read_text(encoding="utf-8"))
    for name in VOLATILE_FIELDS:
        del data[name]
    data["case_id"] = case_id
    data["workflow"] = workflow
    if workflow != "changetwin":
        for name in ("rollback", "unintended_impact", "lint", "rollout", "lint_incomplete"):
            data.pop(name, None)
        for entry in data["rules"]:
            entry.pop("dependency_coverage", None)
            entry.pop("root_cause", None)
            entry.pop("fix_hint", None)
            facts = entry["batfish"]
            if entry["expect"] == "DENY":
                fail = facts["new_ok"] and not facts["old_ok"]
            else:
                fail = facts["old_ok"] and not facts["new_ok"]
            entry["verdict"] = "FAIL" if fail else "PASS"
            entry["checks"] = dict(SKIPPED)
            entry["reason"] = "Batfish verdict accepted as it is"
    return data


def write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------- load_golden_dir


def test_empty_folder_gives_zero_cases_and_clear_line(tmp_path: Path) -> None:
    golden = tmp_path / "golden"
    golden.mkdir()
    (golden / "README.md").write_text("# Golden\n", encoding="utf-8")
    cases = load_golden_dir(golden)
    assert cases == []
    assert summary_line(cases, Path("tests/golden")) == (
        "regression: 0 golden cases (tests/golden has no case files yet)"
    )


def test_valid_file_is_loaded(tmp_path: Path) -> None:
    write_json(tmp_path / "T1" / "T1-INC-DEV-01.json", valid_case())
    cases = load_golden_dir(tmp_path)
    assert len(cases) == 1
    assert cases[0].case_id == "T1-INC-DEV-01"
    assert cases[0].rules[0].verdict == "UNKNOWN"
    assert summary_line(cases, Path("tests/golden")).startswith("regression: 1 golden cases in")


def test_golden_shape_is_result_without_volatile_fields() -> None:
    assert GoldenCase is ResultBody
    assert set(Result.model_fields) - set(ResultBody.model_fields) == VOLATILE_FIELDS


def test_baseline_workflow_body_is_loaded(tmp_path: Path) -> None:
    write_json(tmp_path / "b1.json", valid_case(workflow="batfish_only"))
    (case,) = load_golden_dir(tmp_path)
    assert case.workflow is Workflow.BATFISH_ONLY
    assert [entry.verdict for entry in case.rules] == [
        Verdict.PASS,
        Verdict.FAIL,
        Verdict.FAIL,
        Verdict.FAIL,
        Verdict.PASS,
        Verdict.FAIL,
    ]


def test_malformed_json_fails_with_location(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text('{"case_id": "x",', encoding="utf-8")
    with pytest.raises(GoldenFileError, match=r"bad\.json: not valid JSON \(line 1"):
        load_golden_dir(tmp_path)


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ([1, 2], "expected a JSON object, found list"),
        ({"workflow": "changetwin", "rules": [{"rule": "R1", "verdict": "PASS"}]}, "case_id"),
        ({"case_id": "c", "workflow": "w", "rules": []}, "rules"),
        ({"case_id": "c", "workflow": "w", "rules": [{"rule": "R1", "verdict": "OK"}]}, "verdict"),
        ({"case_id": 7, "workflow": "w", "rules": [{"rule": "R1", "verdict": "PASS"}]}, "case_id"),
        ({**valid_case(), "created_at": "2027-04-12T10:20:00Z"}, "volatile fields"),
        ({**valid_case(), "git_commit": "a1b2c3d"}, "git_commit"),
        ({**valid_case(), "rules": valid_case()["rules"][:1]}, "rules"),
        ({**valid_case(), "workflow": "other"}, "workflow"),
        ({**valid_case(), "extra": 1}, "extra"),
        ({k: v for k, v in valid_case().items() if k != "change_type"}, "change_type"),
    ],
)
def test_wrong_shape_fails(tmp_path: Path, data: object, fragment: str) -> None:
    write_json(tmp_path / "case.json", data)
    with pytest.raises(GoldenFileError, match=fragment):
        load_golden_dir(tmp_path)


def test_missing_folder_fails(tmp_path: Path) -> None:
    with pytest.raises(GoldenFileError, match="does not exist"):
        load_golden_dir(tmp_path / "missing")


def test_unexpected_file_fails(tmp_path: Path) -> None:
    (tmp_path / "case.jsn").write_text("{}", encoding="utf-8")
    with pytest.raises(GoldenFileError, match="unexpected file"):
        load_golden_dir(tmp_path)


def test_non_utf8_file_fails(tmp_path: Path) -> None:
    (tmp_path / "case.json").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(GoldenFileError, match="cannot read file as UTF-8"):
        load_golden_case(tmp_path / "case.json")


def test_duplicate_case_fails(tmp_path: Path) -> None:
    write_json(tmp_path / "a.json", valid_case())
    write_json(tmp_path / "b.json", valid_case())
    with pytest.raises(GoldenFileError, match="duplicate golden case"):
        load_golden_dir(tmp_path)


def test_same_case_other_workflow_is_allowed(tmp_path: Path) -> None:
    write_json(tmp_path / "a.json", valid_case(workflow="changetwin"))
    write_json(tmp_path / "b.json", valid_case(workflow="batfish_only"))
    workflows = [case.workflow for case in load_golden_dir(tmp_path)]
    assert workflows == ["changetwin", "batfish_only"]


def test_symlink_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A real symlink needs extra rights on Windows, so the check is driven through is_symlink.
    link = write_json(tmp_path / "link.json", valid_case())
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == link or real_is_symlink(self))
    with pytest.raises(GoldenFileError, match="symlinks are not allowed"):
        load_golden_dir(tmp_path)


@given(st.binary(max_size=512))
def test_arbitrary_bytes_never_crash(content: bytes) -> None:
    # Any content is either a valid golden case or a GoldenFileError, never another exception.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.json"
        path.write_bytes(content)
        with contextlib.suppress(GoldenFileError):
            load_golden_case(path)


@given(st.dictionaries(st.text(max_size=12), st.recursive(st.none() | st.text(), st.lists)))
def test_arbitrary_objects_never_crash(data: dict[str, object]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = write_json(Path(tmp) / "case.json", data)
        with contextlib.suppress(GoldenFileError):
            load_golden_case(path)


# ---------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def generated() -> dict[PurePosixPath, bytes]:
    """The golden files the generator gives for the committed demo cases and evidence."""
    return generate_golden(CASES, EVIDENCE)


@pytest.fixture
def golden_copy(tmp_path: Path) -> Path:
    """A private copy of the committed golden folder, safe to edit."""
    copy = tmp_path / "golden"
    shutil.copytree(GOLDEN, copy)
    return copy


@pytest.fixture
def change_log(tmp_path: Path) -> Path:
    log = tmp_path / "golden-changes.md"
    log.write_text("# Golden changes\n", encoding="utf-8")
    return log


def example_result() -> Result:
    return Result.model_validate_json(EXAMPLE_RESULT.read_text(encoding="utf-8"))


def use_outputs(monkeypatch: pytest.MonkeyPatch, outputs: Mapping[PurePosixPath, bytes]) -> None:
    """Make ``main`` use already generated output instead of running the cases again."""
    monkeypatch.setattr(golden, "generate_golden", lambda _cases, _evidence: dict(outputs))


def first_file(directory: Path) -> Path:
    return directory / "demo" / "case1" / "changetwin.json"


# ---------------------------------------------------------------- names and paths


@pytest.mark.parametrize("name", ["demo", "case1", "batfish_only", "T1-INC-DEV-01", "a" * 64])
def test_check_name_accepts_ids(name: str) -> None:
    assert check_name(name, "case") == name


@pytest.mark.parametrize(
    "name", ["", "..", ".", "a/b", "a\\b", "-x", "_x", "a" * 65, "case1\n", "c:x", "/abs", "a b"]
)
def test_check_name_refuses_unsafe_names(name: str) -> None:
    with pytest.raises(GoldenFileError, match="golden case name"):
        check_name(name, "case")


def test_golden_relpath() -> None:
    assert golden_relpath("demo", "case1", "changetwin") == PurePosixPath(
        "demo/case1/changetwin.json"
    )


@pytest.mark.parametrize(
    ("parts", "what"),
    [
        (("..", "case1", "changetwin"), "set"),
        (("demo", "../x", "w"), "case"),
        (("d", "c", "a/b"), "workflow"),
    ],
)
def test_golden_relpath_refuses_unsafe_parts(parts: tuple[str, str, str], what: str) -> None:
    with pytest.raises(GoldenFileError, match=f"golden {what} name"):
        golden_relpath(*parts)


def test_every_configured_name_is_a_valid_id() -> None:
    for set_name, cases in GOLDEN_SETS.items():
        for case in cases:
            for workflow in Workflow:
                golden_relpath(set_name, case, workflow.value)


# ---------------------------------------------------------------- volatile fields and bytes


def test_golden_body_drops_only_the_volatile_fields() -> None:
    result = example_result()
    body = golden_body(result)
    assert VOLATILE_FIELDS.isdisjoint(body)
    assert set(body) == set(Result.model_fields) - VOLATILE_FIELDS
    assert ResultBody.model_validate(body).case_id == result.case_id


def test_golden_bytes_are_sorted_indented_utf8_with_one_lf() -> None:
    data = golden_bytes(example_result())
    text = data.decode("utf-8")
    assert text.endswith("}\n")
    assert not text.endswith("\n\n")
    assert "\r" not in text
    assert all(line == line.rstrip() for line in text.splitlines())
    parsed = json.loads(text)
    assert list(parsed) == sorted(parsed)
    assert text == json.dumps(parsed, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


@given(
    commit=st.from_regex(r"[0-9a-f]{7,40}", fullmatch=True),
    when=st.datetimes(
        min_value=dt.datetime(2000, 1, 1),
        max_value=dt.datetime(2100, 1, 1),
        timezones=st.just(dt.UTC),
    ),
)
def test_volatile_stripping_is_deterministic(commit: str, when: dt.datetime) -> None:
    base = example_result()
    other = base.model_copy(update={"git_commit": commit, "created_at": when})
    assert golden_bytes(other) == golden_bytes(base)


# ---------------------------------------------------------------- generating


def test_generator_gives_three_files_per_demo_case(
    generated: dict[PurePosixPath, bytes],
) -> None:
    expected = {
        golden_relpath("demo", case, workflow.value)
        for case in GOLDEN_SETS["demo"]
        for workflow in Workflow
    }
    assert set(generated) == expected
    assert len(generated) == FILES_PER_CASE * len(GOLDEN_SETS["demo"])
    for relpath, data in generated.items():
        case = GoldenCase.model_validate_json(data)
        assert case.workflow.value == relpath.stem
        assert VOLATILE_FIELDS.isdisjoint(json.loads(data))


def test_generator_run_twice_is_byte_identical(generated: dict[PurePosixPath, bytes]) -> None:
    assert generate_golden(CASES, EVIDENCE) == generated


def test_generator_refuses_bad_set_name() -> None:
    with pytest.raises(GoldenFileError, match="golden set name"):
        generate_golden(CASES, EVIDENCE, {"../demo": ("case1",)})


def test_generator_refuses_bad_case_name() -> None:
    with pytest.raises(GoldenFileError, match="golden case name"):
        generate_golden(CASES, EVIDENCE, {"demo": ("..",)})


def test_generator_fails_on_missing_case(tmp_path: Path) -> None:
    (tmp_path / "demo").mkdir()
    with pytest.raises(ChangeTwinError):
        generate_golden(tmp_path, EVIDENCE, {"demo": ("case1",)})


def test_generator_refuses_symlinked_case(monkeypatch: pytest.MonkeyPatch) -> None:
    # A real symlink needs extra rights on Windows, so the check is driven through is_symlink.
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path, "is_symlink", lambda self: self.name == "case1" or real_is_symlink(self)
    )
    with pytest.raises(UnsafePathError, match="symlink"):
        generate_golden(CASES, EVIDENCE, {"demo": ("case1",)})


# ---------------------------------------------------------------- comparing


def test_committed_golden_files_match_fresh_results(
    generated: dict[PurePosixPath, bytes],
) -> None:
    assert compare_golden(generated, GOLDEN) == []


def test_edited_golden_file_fails_with_a_diff(
    generated: dict[PurePosixPath, bytes], golden_copy: Path
) -> None:
    target = first_file(golden_copy)
    edited = target.read_text(encoding="utf-8").replace('"UNKNOWN"', '"PASS"', 1)
    target.write_text(edited, encoding="utf-8", newline="\n")
    (problem,) = compare_golden(generated, golden_copy)
    assert problem.startswith("demo/case1/changetwin.json: differs from the fresh result")
    assert '"PASS"' in problem
    assert '"UNKNOWN"' in problem


def test_line_ending_only_edit_fails(
    generated: dict[PurePosixPath, bytes], golden_copy: Path
) -> None:
    target = first_file(golden_copy)
    target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
    (problem,) = compare_golden(generated, golden_copy)
    assert "differs from the fresh result" in problem


def test_long_diff_is_cut(generated: dict[PurePosixPath, bytes], golden_copy: Path) -> None:
    first_file(golden_copy).write_text("{}\n", encoding="utf-8", newline="\n")
    (problem,) = compare_golden(generated, golden_copy)
    assert problem.endswith("more diff lines")
    assert len(problem.splitlines()) == 1 + MAX_DIFF_LINES + 1


def test_missing_and_extra_golden_files_fail(
    generated: dict[PurePosixPath, bytes], golden_copy: Path
) -> None:
    first_file(golden_copy).unlink()
    (golden_copy / "demo" / "stray.json").write_text("{}", encoding="utf-8")
    problems = compare_golden(generated, golden_copy)
    assert problems == [
        "demo/case1/changetwin.json: missing golden file",
        "demo/stray.json: not produced by the generator; remove it",
    ]


def test_compare_refuses_a_missing_folder(
    generated: dict[PurePosixPath, bytes], tmp_path: Path
) -> None:
    with pytest.raises(GoldenFileError, match="does not exist"):
        compare_golden(generated, tmp_path / "missing")


# ---------------------------------------------------------------- writing


def test_write_into_empty_folder_then_nothing_to_do(
    generated: dict[PurePosixPath, bytes], tmp_path: Path
) -> None:
    changes = write_golden(generated, tmp_path)
    assert changes == [f"added {relpath.as_posix()}" for relpath in sorted(generated)]
    assert compare_golden(generated, tmp_path) == []
    assert write_golden(generated, tmp_path) == []
    assert not list(tmp_path.rglob(".*.tmp-*"))


def test_write_matches_committed_files_byte_for_byte(
    generated: dict[PurePosixPath, bytes], tmp_path: Path
) -> None:
    write_golden(generated, tmp_path)
    for relpath in generated:
        assert (tmp_path / relpath).read_bytes() == (GOLDEN / relpath).read_bytes()


def test_write_repairs_changed_and_stray_files(
    generated: dict[PurePosixPath, bytes], golden_copy: Path
) -> None:
    first_file(golden_copy).write_text("{}\n", encoding="utf-8")
    (golden_copy / "demo" / "stray.json").write_text("{}", encoding="utf-8")
    assert write_golden(generated, golden_copy) == [
        "changed demo/case1/changetwin.json",
        "removed demo/stray.json",
    ]
    assert compare_golden(generated, golden_copy) == []
    assert (golden_copy / "README.md").is_file()


def test_failed_write_leaves_no_staging_file(
    generated: dict[PurePosixPath, bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_src: object, _dst: object) -> None:
        msg = "disk full"
        raise OSError(msg)

    monkeypatch.setattr(golden.os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        write_golden(generated, tmp_path)
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]


# ---------------------------------------------------------------- change log


def test_format_change_line_marks_approval_pending() -> None:
    assert format_change_line("  new R6 reason text ", TODAY) == (
        f"- 2026-11-30: new R6 reason text {PENDING_APPROVAL}\n"
    )
    assert PENDING_APPROVAL == "(user approval: pending)"


@pytest.mark.parametrize(
    ("reason", "fragment"),
    [
        ("", "non-empty"),
        ("   ", "non-empty"),
        ("two\nlines", "single line"),
        ("two\rlines", "single line"),
        ("x" * (MAX_REASON_LENGTH + 1), "longer than"),
    ],
)
def test_format_change_line_rejects_bad_reason(reason: str, fragment: str) -> None:
    with pytest.raises(GoldenFileError, match=fragment):
        format_change_line(reason, TODAY)


def test_record_appends_line(tmp_path: Path) -> None:
    log = tmp_path / "golden-changes.md"
    log.write_text("# Golden changes", encoding="utf-8")
    line = record_golden_change(log, "first", TODAY)
    record_golden_change(log, "second", TODAY)
    assert line == f"- 2026-11-30: first {PENDING_APPROVAL}\n"
    assert log.read_text(encoding="utf-8") == (
        f"# Golden changes\n- 2026-11-30: first {PENDING_APPROVAL}\n"
        f"- 2026-11-30: second {PENDING_APPROVAL}\n"
    )


def test_record_into_empty_log(tmp_path: Path) -> None:
    log = tmp_path / "golden-changes.md"
    log.write_text("", encoding="utf-8")
    record_golden_change(log, "first", TODAY)
    assert log.read_text(encoding="utf-8") == f"- 2026-11-30: first {PENDING_APPROVAL}\n"


def test_record_needs_existing_log(tmp_path: Path) -> None:
    with pytest.raises(GoldenFileError, match="does not exist"):
        record_golden_change(tmp_path / "missing.md", "reason", TODAY)


# ---------------------------------------------------------------- summary


def test_summary_line_with_cases(tmp_path: Path) -> None:
    write_json(tmp_path / "a.json", valid_case())
    line = summary_line(load_golden_dir(tmp_path), Path("tests/golden"))
    assert line == "regression: 1 golden cases in tests/golden match freshly generated results"


# ---------------------------------------------------------------- main: check


def check_args(directory: Path) -> list[str]:
    return ["check", str(directory), "--cases-dir", str(CASES), "--evidence-dir", str(EVIDENCE)]


def test_main_check_passes_on_the_committed_files(
    golden_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A real run: the full check the nox session makes, on a copy of the committed folder.
    assert main(check_args(golden_copy)) == 0
    assert "regression: 15 golden cases" in capsys.readouterr().out


def test_main_check_fails_on_an_edited_copy(
    generated: dict[PurePosixPath, bytes],
    golden_copy: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A well-formed edit (only a reason text changes), so the byte comparison is what fails.
    use_outputs(monkeypatch, generated)
    target = first_file(golden_copy)
    target.write_text(
        target.read_text(encoding="utf-8").replace('"C1: device', '"Edited. C1: device', 1),
        encoding="utf-8",
        newline="\n",
    )
    assert main(check_args(golden_copy)) == 1
    err = capsys.readouterr().err
    assert "regression: FAILED: 1 golden file problem(s)" in err
    assert "Edited. C1: device" in err
    assert "demo/case1/changetwin.json: differs" in err
    assert "nox -s update-golden" in err


def test_main_check_fails_on_a_changed_verdict(
    golden_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Turning an UNKNOWN into a PASS by hand is caught before the comparison: the shape check fails.
    target = first_file(golden_copy)
    target.write_text(
        target.read_text(encoding="utf-8").replace('"UNKNOWN"', '"PASS"', 1),
        encoding="utf-8",
        newline="\n",
    )
    assert main(check_args(golden_copy)) == 1
    assert "check: FAILED:" in capsys.readouterr().err


def test_main_check_fails_on_an_empty_folder(
    generated: dict[PurePosixPath, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    use_outputs(monkeypatch, generated)
    assert main(check_args(tmp_path)) == 1
    assert "missing golden file" in capsys.readouterr().err


def test_main_check_malformed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bad.json").write_text("not json", encoding="utf-8")
    assert main(check_args(tmp_path)) == 1
    assert "check: FAILED:" in capsys.readouterr().err


def test_main_check_reports_a_case_that_cannot_run(
    golden_copy: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "no-cases"
    empty.mkdir()
    args = ["check", str(golden_copy), "--cases-dir", str(empty), "--evidence-dir", str(EVIDENCE)]
    assert main(args) == 1
    err = capsys.readouterr().err
    assert err.startswith("check: FAILED:")
    assert "Traceback" not in err


# ---------------------------------------------------------------- main: update


def update_args(directory: Path, log: Path, reason: str) -> list[str]:
    return [
        "update",
        str(directory),
        "--reason",
        reason,
        "--log",
        str(log),
        "--cases-dir",
        str(CASES),
        "--evidence-dir",
        str(EVIDENCE),
    ]


@pytest.mark.parametrize("reason", ["", "   ", "two\nlines", "x" * (MAX_REASON_LENGTH + 1)])
def test_update_refuses_a_bad_reason_and_writes_nothing(
    reason: str, tmp_path: Path, change_log: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    before = change_log.read_bytes()
    assert main(update_args(folder, change_log, reason)) == 1
    assert "update: FAILED:" in capsys.readouterr().err
    assert not any(folder.iterdir())
    assert change_log.read_bytes() == before


def test_update_without_reason_is_usage_error() -> None:
    with pytest.raises(SystemExit) as info:
        main(["update"])
    assert info.value.code == ARGPARSE_USAGE_ERROR


def test_update_needs_the_change_log(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    assert main(update_args(folder, tmp_path / "missing.md", "why")) == 1
    assert "golden change log does not exist" in capsys.readouterr().err
    assert not any(folder.iterdir())


def test_update_writes_files_and_records_the_reason_once(
    generated: dict[PurePosixPath, bytes],
    tmp_path: Path,
    change_log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    use_outputs(monkeypatch, generated)
    folder = tmp_path / "out"
    folder.mkdir()
    assert main(update_args(folder, change_log, "first goldens")) == 0
    out = capsys.readouterr().out
    assert "update-golden: added demo/case1/any_warning.json" in out
    assert f"first goldens {PENDING_APPROVAL}" in out
    assert compare_golden(generated, folder) == []
    log_after_first = change_log.read_text(encoding="utf-8")
    assert log_after_first.count(PENDING_APPROVAL) == 1

    assert main(update_args(folder, change_log, "nothing changed")) == 0
    assert "already match; nothing recorded" in capsys.readouterr().out
    assert change_log.read_text(encoding="utf-8") == log_after_first
