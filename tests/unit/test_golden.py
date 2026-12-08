"""Tests for changetwin.golden (the regression harness and the golden change log)."""

import contextlib
import datetime as dt
import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin.errors import GoldenFileError
from changetwin.golden import (
    MAX_REASON_LENGTH,
    VOLATILE_FIELDS,
    GoldenCase,
    format_change_line,
    load_golden_case,
    load_golden_dir,
    main,
    record_golden_change,
    summary_line,
)
from changetwin.schema import Result, ResultBody, Verdict, Workflow

TODAY = dt.date(2026, 11, 30)
ARGPARSE_USAGE_ERROR = 2


EXAMPLE_RESULT = Path(__file__).parents[2] / "docs" / "schemas" / "examples" / "result.json"
SKIPPED = {"C1": "skipped", "C2": "skipped", "C3": "skipped"}


def valid_case(case_id: str = "T1-INC-DEV-01", workflow: str = "changetwin") -> dict[str, object]:
    """A valid golden body: the committed example result without its volatile fields.

    For the baseline workflows the gate checks are skipped, the verdict is the Batfish verdict, and
    the Phase 2 sections, which only the changetwin workflow sets, are left out.
    """
    data: dict[str, Any] = json.loads(EXAMPLE_RESULT.read_text(encoding="utf-8"))
    for name in VOLATILE_FIELDS:
        del data[name]
    data["case_id"] = case_id
    data["workflow"] = workflow
    if workflow != "changetwin":
        for name in ("rollback", "unintended_impact", "lint"):
            data.pop(name, None)
        for entry in data["rules"]:
            entry.pop("dependency_coverage", None)
            entry.pop("root_cause", None)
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
    assert summary_line(cases, Path("tests/golden")).startswith("regression: 1 golden cases valid")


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


# ---------------------------------------------------------------- change log


def test_format_change_line() -> None:
    assert (
        format_change_line("  new R6 reason text ", TODAY) == "- 2026-11-30: new R6 reason text\n"
    )


@pytest.mark.parametrize(
    ("reason", "fragment"),
    [
        ("", "non-empty"),
        ("   ", "non-empty"),
        ("two\nlines", "single line"),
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
    assert line == "- 2026-11-30: first\n"
    assert log.read_text(encoding="utf-8") == (
        "# Golden changes\n- 2026-11-30: first\n- 2026-11-30: second\n"
    )


def test_record_needs_existing_log(tmp_path: Path) -> None:
    with pytest.raises(GoldenFileError, match="does not exist"):
        record_golden_change(tmp_path / "missing.md", "reason", TODAY)


# ---------------------------------------------------------------- main


def test_main_check_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(tmp_path)]) == 0
    assert "regression: 0 golden cases" in capsys.readouterr().out


def test_main_check_malformed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bad.json").write_text("not json", encoding="utf-8")
    assert main(["check", str(tmp_path)]) == 1
    assert "check: FAILED:" in capsys.readouterr().err


def test_main_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "log.md"
    log.write_text("# Log\n", encoding="utf-8")
    assert main(["record", "--reason", "test", "--log", str(log)]) == 0
    assert "update-golden: recorded" in capsys.readouterr().out
    assert log.read_text(encoding="utf-8").startswith("# Log\n- ")


def test_main_record_empty_reason(tmp_path: Path) -> None:
    log = tmp_path / "log.md"
    log.write_text("# Log\n", encoding="utf-8")
    assert main(["record", "--reason", " ", "--log", str(log)]) == 1


def test_main_record_without_reason_is_usage_error() -> None:
    with pytest.raises(SystemExit) as info:
        main(["record"])
    assert info.value.code == ARGPARSE_USAGE_ERROR
