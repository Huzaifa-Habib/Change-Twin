"""Integration tests: the five demo cases on the real Batfish (Phase 1 task 5).

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996); run with
``nox -s integration``. Every test works in its own uniquely named Batfish network, deleted
afterwards (:func:`tools.batfish_smoke.temporary_network`). Nothing Batfish returns is edited.

Two things are checked:

- **Old snapshot = valid baseline.** Each case's ``old/configs``, ``inventory_old.json`` and
  ``rules.yaml`` are copied into a temporary ``networks/T1`` folder and checked with the baseline
  rule check of Phase 1 task 4 (:mod:`tools.baseline_check`): every file PASSED, ``layer3Edges``
  equal to the inventory, and all six rules hold.
- **New snapshot = the input problem it was built for.** Only input facts are read
  (``fileParseStatus``, ``layer3Edges``, ``parseWarning``, ``undefinedReferences``). No rule is
  evaluated on a new snapshot: running the cases through a verdict is Phase 1 task 6, after a
  member has confirmed each expected verdict.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from changetwin.schema import load_inventory
from tools import baseline_check as bc
from tools.batfish_smoke import DEFAULT_HOST, DEFAULT_PORT, temporary_network

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "cases" / "demo"
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")
PREFIX = "changetwin-demo-it"
PASSED = "PASSED"
PARTIALLY_UNRECOGNIZED = "PARTIALLY_UNRECOGNIZED"
EDGE_FILE = "configs/edge.cfg"
ALL_FILES = tuple(f"configs/{device}.cfg" for device in ("acc", "core", "dc", "edge", "mgmt"))


def _old_as_network(tmp_path: Path, name: str) -> Path:
    """Copy one case's old snapshot into ``<tmp>/networks/T1``; return the networks folder."""
    case = DEMO_DIR / name
    network = tmp_path / "networks" / "T1"
    shutil.copytree(case / "old" / "configs", network / "configs")
    shutil.copyfile(case / "inventory_old.json", network / "inventory.json")
    shutil.copyfile(case / "rules.yaml", network / "rules.yaml")
    return tmp_path / "networks"


@pytest.fixture(scope="module")
def backend() -> Iterator[bc.BatfishBackend]:
    """A baseline-check backend on a temporary Batfish network, deleted after the module."""
    from pybatfish.client.session import Session  # noqa: PLC0415

    session: Any = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(session, f"{PREFIX}-old"):
        yield bc.BatfishBackend(session)


@pytest.fixture(scope="module")
def new_session() -> Iterator[Any]:
    """A pybatfish session with every case's new snapshot loaded as ``<case>-new``."""
    from pybatfish.client.session import Session  # noqa: PLC0415

    session: Any = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(session, f"{PREFIX}-new"):
        for name in CASE_NAMES:
            session.init_snapshot(str(DEMO_DIR / name / "new"), name=f"{name}-new", overwrite=True)
        yield session


def _parse_status(session: Any, name: str) -> dict[str, str]:
    frame = session.q.fileParseStatus().answer(snapshot=f"{name}-new").frame()
    return {str(row.File_Name): str(row.Status) for row in frame.itertuples()}


def _warnings(session: Any, name: str) -> list[tuple[str, int, str]]:
    frame = session.q.parseWarning().answer(snapshot=f"{name}-new").frame()
    return sorted((str(row.Filename), int(row.Line), str(row.Text)) for row in frame.itertuples())


def _edges(session: Any, name: str) -> set[bc.Edge]:
    return bc.BatfishBackend(session).layer3_edges(f"{name}-new")


def _inventory_edges(name: str) -> set[bc.Edge]:
    return bc.expected_edges(load_inventory(DEMO_DIR / name / "inventory_new.json"))


def _undefined_references(session: Any, name: str) -> int:
    return len(session.q.undefinedReferences().answer(snapshot=f"{name}-new").frame())


@pytest.mark.parametrize("name", CASE_NAMES)
def test_old_snapshot_passes_the_baseline_check(
    backend: bc.BatfishBackend, tmp_path: Path, name: str
) -> None:
    report = bc.check_network(backend, bc.load_network(_old_as_network(tmp_path, name), "T1"))
    assert report.problems == (), bc.format_report(report)
    assert [check.rule for check in report.rules] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert all(check.holds for check in report.rules), bc.format_report(report)
    assert report.ok


def test_case1_new_snapshot_has_no_core_file(new_session: Any) -> None:
    status = _parse_status(new_session, "case1")
    assert sorted(status) == [file for file in ALL_FILES if file != "configs/core.cfg"]
    assert set(status.values()) == {PASSED}
    assert _warnings(new_session, "case1") == []
    assert _undefined_references(new_session, "case1") == 0
    # Every T1 link has core at one end, so without core.cfg Batfish sees no layer-3 edge at all.
    assert _edges(new_session, "case1") == set()


def test_case2_new_snapshot_lacks_only_the_core_to_dc_edge(new_session: Any) -> None:
    status = _parse_status(new_session, "case2")
    assert sorted(status) == list(ALL_FILES)
    assert set(status.values()) == {PASSED}
    assert _warnings(new_session, "case2") == []
    expected = _inventory_edges("case2")
    missing = {
        (("core", "GigabitEthernet0/1"), ("dc", "GigabitEthernet0/0")),
        (("dc", "GigabitEthernet0/0"), ("core", "GigabitEthernet0/1")),
    }
    assert missing <= expected
    assert _edges(new_session, "case2") == expected - missing


@pytest.mark.parametrize(
    ("name", "file_status", "line", "text"),
    [
        (
            "case3",
            PARTIALLY_UNRECOGNIZED,
            37,
            "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG",
        ),
        (
            "case4",
            PASSED,
            37,
            "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input",
        ),
        (
            "case5",
            PARTIALLY_UNRECOGNIZED,
            48,
            "15 permit tcp 10.1.30.0 0.0.0.255 any eq 9100 log PRINTTAG",
        ),
    ],
)
def test_command_cases_raise_one_warning_on_the_changed_line(
    new_session: Any, name: str, file_status: str, line: int, text: str
) -> None:
    """Cases 3 to 5: exactly one parseWarning, on the inserted line; links are complete."""
    status = _parse_status(new_session, name)
    assert sorted(status) == list(ALL_FILES)
    assert status[EDGE_FILE] == file_status
    assert {value for file, value in status.items() if file != EDGE_FILE} == {PASSED}
    assert _warnings(new_session, name) == [(EDGE_FILE, line, text)]
    source = (DEMO_DIR / name / "new" / "configs" / "edge.cfg").read_text(encoding="utf-8")
    assert source.splitlines()[line - 1].strip() == text
    assert _undefined_references(new_session, name) == 0
    assert _edges(new_session, name) == _inventory_edges(name)
