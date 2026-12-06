"""Unit tests for ``api/store.py``: listing, loading and the path checks (threat model C13, C14)."""

import json
import os
from pathlib import Path

import pytest

from api.settings import DEFAULT_RESULTS_DIR
from api.store import (
    InvalidCaseIdError,
    ResultNotFoundError,
    ResultStore,
    StoredResultError,
)

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "docs" / "schemas" / "examples" / "result.json"
EXAMPLE_ID = "T1-INC-DEV-01"


def write_result(base: Path, folder: str, case_id: str | None = None) -> Path:
    """Write the example result into ``base/folder/result.json``, optionally with another id."""
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["case_id"] = case_id or folder
    path = base / folder / "result.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def base(tmp_path: Path) -> Path:
    results = tmp_path / "results"
    results.mkdir()
    return results


def test_mock_result_is_a_byte_for_byte_copy_of_the_example() -> None:
    mock = DEFAULT_RESULTS_DIR / EXAMPLE_ID / "result.json"
    assert mock.read_bytes() == EXAMPLE.read_bytes()


def test_mock_store_lists_and_loads_the_example() -> None:
    store = ResultStore(DEFAULT_RESULTS_DIR, max_listed=10)
    assert store.list_case_ids() == (EXAMPLE_ID,)
    assert store.load(EXAMPLE_ID).case_id == EXAMPLE_ID


def test_list_is_sorted_and_skips_unusable_entries(base: Path) -> None:
    write_result(base, "case-b")
    write_result(base, "case-a")
    (base / "no-result").mkdir()
    (base / "file.json").write_text("{}", encoding="utf-8")
    (base / ".hidden").mkdir()
    write_result(base, "bad name", case_id="case-c")
    (base / "dir-as-file").mkdir()
    (base / "dir-as-file" / "result.json").mkdir()
    store = ResultStore(base, max_listed=10)
    assert store.list_case_ids() == ("case-a", "case-b")


def test_list_is_capped(base: Path, caplog: pytest.LogCaptureFixture) -> None:
    for name in ("a1", "a2", "a3"):
        write_result(base, name)
    assert ResultStore(base, max_listed=2).list_case_ids() == ("a1", "a2")
    assert "list cut" in caplog.text


def test_missing_results_folder_lists_nothing(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "absent", max_listed=10)
    assert store.list_case_ids() == ()
    with pytest.raises(ResultNotFoundError, match="no stored result for case x1"):
        store.load("x1")


def test_results_folder_that_is_a_file_lists_nothing(tmp_path: Path) -> None:
    path = tmp_path / "results"
    path.write_text("", encoding="utf-8")
    assert ResultStore(path, max_listed=10).list_case_ids() == ()


@pytest.mark.parametrize(
    "case_id",
    ["", "..", ".", "../x", "a/b", "a\\b", "/etc", "C:\\x", "-a", "_a", "a" * 65, "a\n", "a\x00"],
)
def test_load_rejects_bad_ids_before_touching_files(base: Path, case_id: str) -> None:
    with pytest.raises(InvalidCaseIdError):
        ResultStore(base, max_listed=10).load(case_id)


def test_load_missing_case(base: Path) -> None:
    with pytest.raises(ResultNotFoundError):
        ResultStore(base, max_listed=10).load("absent")


def test_invalid_stored_result(base: Path) -> None:
    (base / "broken").mkdir()
    (base / "broken" / "result.json").write_text('{"case_id": "broken"}', encoding="utf-8")
    with pytest.raises(StoredResultError, match="not a valid result") as caught:
        ResultStore(base, max_listed=10).load("broken")
    assert str(base) not in str(caught.value)


def test_stored_result_naming_another_case(base: Path) -> None:
    write_result(base, "folder-a", case_id="other-case")
    with pytest.raises(StoredResultError, match="names case other-case"):
        ResultStore(base, max_listed=10).load("folder-a")


# ---------------------------------------------------------------- symlinks (C09, C14)


def make_outside_result(tmp_path: Path) -> Path:
    """A valid result outside the results folder: what a traversal would try to reach."""
    return write_result(tmp_path / "outside", "secret-case")


def test_symlinked_case_folder_is_refused(tmp_path: Path, base: Path) -> None:
    outside = make_outside_result(tmp_path)
    os.symlink(outside.parent, base / "secret-case", target_is_directory=True)
    store = ResultStore(base, max_listed=10)
    assert store.list_case_ids() == ()
    with pytest.raises(ResultNotFoundError):
        store.load("secret-case")


def test_symlinked_result_file_is_refused(tmp_path: Path, base: Path) -> None:
    outside = make_outside_result(tmp_path)
    (base / "secret-case").mkdir()
    os.symlink(outside, base / "secret-case" / "result.json")
    store = ResultStore(base, max_listed=10)
    assert store.list_case_ids() == ()
    with pytest.raises(ResultNotFoundError):
        store.load("secret-case")


def test_symlinked_results_folder_is_not_read(tmp_path: Path, base: Path) -> None:
    write_result(base, "case-a")
    link = tmp_path / "link"
    os.symlink(base, link, target_is_directory=True)
    store = ResultStore(link, max_listed=10)
    assert store.list_case_ids() == ()
    with pytest.raises(ResultNotFoundError):
        store.load("case-a")


def test_resolve_inside_check_catches_links_the_symlink_check_misses(
    tmp_path: Path, base: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Windows junctions and other reparse points can escape is_symlink(); the resolved path is
    # still compared with the results folder. Simulate a link the first check does not see.
    outside = make_outside_result(tmp_path)
    os.symlink(outside.parent, base / "secret-case", target_is_directory=True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    monkeypatch.setattr(Path, "is_junction", lambda self: False)
    store = ResultStore(base, max_listed=10)
    with pytest.raises(ResultNotFoundError):
        store.load("secret-case")
    assert "resolves outside the results folder" in caplog.text
