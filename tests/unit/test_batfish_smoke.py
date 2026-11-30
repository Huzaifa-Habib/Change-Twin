"""Unit tests for the pure parts of ``tools/batfish_smoke.py``. They need no Batfish."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.batfish_smoke import (
    EXIT_BAD_INPUT,
    ParseJudgement,
    SnapshotPathError,
    format_table,
    judge_parse_status,
    main,
    validate_snapshot_dir,
)


def _row(name: str, status: str) -> dict[str, object]:
    return {"File_Name": name, "Status": status, "File_Format": "CISCO_IOS", "Nodes": ["r1"]}


def test_all_passed_is_ok() -> None:
    rows = [_row("configs/r1.cfg", "PASSED"), _row("configs/r2.cfg", "PASSED")]
    assert judge_parse_status(rows) == ParseJudgement(ok=True, reasons=())


def test_one_failed_is_not_ok() -> None:
    rows = [_row("configs/r1.cfg", "PASSED"), _row("configs/r2.cfg", "FAILED")]
    judgement = judge_parse_status(rows)
    assert not judgement.ok
    assert judgement.reasons == ("configs/r2.cfg: status FAILED, expected PASSED",)


def test_partially_unrecognized_is_not_ok() -> None:
    judgement = judge_parse_status([_row("configs/r1.cfg", "PARTIALLY_UNRECOGNIZED")])
    assert not judgement.ok
    assert "PARTIALLY_UNRECOGNIZED" in judgement.reasons[0]


def test_empty_table_is_not_ok() -> None:
    judgement = judge_parse_status([])
    assert not judgement.ok
    assert judgement.reasons == ("fileParseStatus returned no files",)


@pytest.mark.parametrize("missing", ["Status", "File_Name"])
def test_missing_column_is_not_ok(missing: str) -> None:
    row = _row("configs/r1.cfg", "PASSED")
    del row[missing]
    judgement = judge_parse_status([row])
    assert not judgement.ok
    assert judgement.reasons == (f"row 0: missing column(s) {missing}",)


def test_every_problem_is_reported() -> None:
    rows: list[dict[str, object]] = [
        _row("a.cfg", "FAILED"),
        {"File_Name": "b.cfg"},
        _row("c.cfg", "EMPTY"),
    ]
    expected = len(rows)
    assert len(judge_parse_status(rows).reasons) == expected


def test_format_table_keeps_every_column_and_value() -> None:
    text = format_table([_row("configs/r1.cfg", "PASSED")])
    header, rule, line = text.splitlines()
    assert header.split() == ["File_Name", "Status", "File_Format", "Nodes"]
    assert set(rule) <= {"-", " "}
    assert line.split()[:3] == ["configs/r1.cfg", "PASSED", "CISCO_IOS"]


def test_format_table_empty() -> None:
    assert format_table([]) == "(no rows)"


def _snapshot(base: Path, name: str = "snap") -> Path:
    snapshot = base / name
    (snapshot / "configs").mkdir(parents=True)
    return snapshot


def test_valid_snapshot_resolves(tmp_path: Path) -> None:
    snapshot = _snapshot(tmp_path)
    assert validate_snapshot_dir(snapshot, tmp_path) == snapshot.resolve()


def test_missing_dir_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SnapshotPathError, match="does not exist"):
        validate_snapshot_dir(tmp_path / "nope", tmp_path)


def test_dir_without_configs_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "snap").mkdir()
    with pytest.raises(SnapshotPathError, match="no configs/"):
        validate_snapshot_dir(tmp_path / "snap", tmp_path)


def test_path_traversal_is_rejected(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _snapshot(tmp_path, "outside")
    with pytest.raises(SnapshotPathError, match="outside"):
        validate_snapshot_dir(base / ".." / "outside", base)


def test_absolute_path_outside_base_is_rejected(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    outside = _snapshot(tmp_path, "outside")
    with pytest.raises(SnapshotPathError, match="outside"):
        validate_snapshot_dir(outside, base)


def test_main_rejects_bad_path_before_contacting_batfish(tmp_path: Path) -> None:
    code = main([str(tmp_path / "nope"), "--base", str(tmp_path)])
    assert code == EXIT_BAD_INPUT
