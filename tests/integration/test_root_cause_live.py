"""Integration tests: ``changetwin.root_cause`` on the real Batfish (ADR 0006, issue #92).

Each test runs one case end to end through :func:`changetwin.pipeline.run_case` with the live
client (:class:`changetwin.pipeline.BatfishSource` over
:class:`changetwin.batfish_client.BatfishClient`), so the failing flow and its traces, the
``testFilters`` line and the fix verification all come from Batfish. The fix judge is the
pipeline's own: Batfish, the gate and the ``changetwin`` verdicts on a patched copy of the new
snapshot. The cases are T1 as the old snapshot and one experiment fixture as the new one
(``tools/experiments/common.py``):

- ``permit`` (R1, ACL): the added permit is the responsible line and removing it is ``verified``;
- ``route_null`` (R4, route): the changed static route is responsible and restoring it is
  ``verified``;
- ``https_moved_up`` (R1, ACL): removing the responsible line breaks R2, so the fix is
  ``not_verified``;
- ``permit`` with a forced time limit of 1 ms: the fix is ``not_verified`` ("timed out") and every
  verdict is the same as in the run with the normal limit.

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996); run with
``nox -s integration``. Nothing Batfish returns is edited.
"""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import ipaddress
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from changetwin import batfish_client as bc
from changetwin import pipeline as pl
from changetwin.cli import DEFAULT_COMPOSE_FILE, compose_image
from changetwin.root_cause import FixVerifier
from changetwin.schema import (
    Disposition,
    FixAction,
    FixStatus,
    LineChange,
    ResponsibleKind,
    RootCause,
    RuleId,
    Workflow,
)
from tools.experiments.common import fixture_dir

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
T1 = ROOT / "networks" / "T1"
PREFIX = "changetwin-it-rootcause"
STAMP = pl.RunStamp("0000000", dt.datetime(2026, 12, 13, 12, 0, tzinfo=dt.UTC))
TINY_LIMIT = 0.001
FIX_THREAD_PREFIX = "fix-verify"
THREAD_WAIT_SECONDS = 600.0

EDGE_FILE = "configs/edge.cfg"
CORE_FILE = "configs/core.cfg"
GUEST_IN_BLOCK = "ip access-list extended GUEST_IN"
GUEST_START = "@enter(edge[GigabitEthernet0/1])"
STAFF_START = "@enter(acc[GigabitEthernet0/1])"
PERMIT_5 = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
HTTPS_ANY_5 = "5 permit tcp 10.1.10.0 0.0.0.255 any eq 443"
ROUTE_NULL = "ip route 10.1.200.0 255.255.255.0 Null0"
ROUTE_DC = "ip route 10.1.200.0 255.255.255.0 10.1.255.6"
VERIFIED_NOTE = (
    "on the patched copy {rule} passes with C1 to C3 passed and no rule that passed turns to FAIL"
)


# ---------------------------------------------------------------- helpers


def _networks() -> list[str]:
    from pybatfish.client.session import Session  # noqa: PLC0415

    names: list[str] = Session(host=bc.DEFAULT_HOST, port=bc.DEFAULT_PORT).list_networks()
    return names


def _ours() -> list[str]:
    return [name for name in _networks() if name.startswith(f"{PREFIX}-")]


def _tree(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _make_case(tmp: Path, fixture: str) -> Path:
    """A case folder ``<tmp>/cases/lab/<fixture>``: T1 as old, the fixture as new."""
    folder = tmp / "cases" / "lab" / fixture
    shutil.copytree(T1 / "configs", folder / "old" / "configs")
    shutil.copytree(fixture_dir(fixture) / "configs", folder / "new" / "configs")
    for target in ("inventory_old.json", "inventory_new.json"):
        shutil.copy(T1 / "inventory.json", folder / target)
    shutil.copy(T1 / "rules.yaml", folder / "rules.yaml")
    return folder


def _source() -> pl.BatfishSource:
    return pl.BatfishSource(
        bc.BatfishClient(network_prefix=PREFIX), compose_image(DEFAULT_COMPOSE_FILE)
    )


def _run(folder: Path) -> pl.CaseRun:
    return pl.run_case(pl.load_case_folder(folder, base=folder.parents[1]), _source(), STAMP)


def _cause(run: pl.CaseRun, rule: RuleId) -> RootCause:
    entry = next(e for e in run.results[Workflow.CHANGETWIN].rules if e.rule == rule)
    assert entry.root_cause is not None, entry.reason
    return entry.root_cause


def _letters(run: pl.CaseRun) -> tuple[str, ...]:
    return tuple(pl.verdict_letters(run.verdicts[workflow]) for workflow in pl.WORKFLOWS)


def _wait_for_fix_threads() -> None:
    """Wait for fix verifications left running after a time limit (experiment 9: no cancel)."""
    for thread in threading.enumerate():
        if thread.name.startswith(FIX_THREAD_PREFIX):
            thread.join(THREAD_WAIT_SECONDS)
            assert not thread.is_alive(), f"{thread.name} still running"


@pytest.fixture(scope="module")
def permit_run(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, pl.CaseRun]]:
    """The ``permit`` case run once with the normal fix time limit, shared by two tests."""
    folder = _make_case(tmp_path_factory.mktemp("permit"), "permit")
    before = _tree(folder)
    run = _run(folder)
    assert _tree(folder) == before, "the case folder changed during the run"
    yield folder, run


# ---------------------------------------------------------------- ACL: permit (R1)


def test_acl_fixture_names_the_added_line_and_verifies_its_removal(
    permit_run: tuple[Path, pl.CaseRun],
) -> None:
    _, run = permit_run
    assert _letters(run) == ("FPPPPP", "FPPPPP", "FPPPPP")
    cause = _cause(run, RuleId.R1)
    assert cause.flow.dst_ip == ipaddress.IPv4Address("10.1.200.10")
    assert cause.flow.src_ip in ipaddress.IPv4Network("10.1.10.0/24")
    assert (cause.flow.protocol, cause.flow.dst_port, cause.flow.start_location) == (
        "TCP",
        443,
        GUEST_START,
    )
    assert (cause.old_disposition, cause.new_disposition) == (
        Disposition.DENIED_IN,
        Disposition.DELIVERED_TO_SUBNET,
    )
    assert [hop.device for hop in cause.old_path] == ["edge"]
    assert [hop.device for hop in cause.new_path] == ["edge", "core", "dc"]
    line = cause.responsible
    assert line is not None, cause.not_found_reason
    assert (line.kind, line.change, line.device, line.file, line.block) == (
        ResponsibleKind.ACL_LINE,
        LineChange.ADDED,
        "edge",
        EDGE_FILE,
        GUEST_IN_BLOCK,
    )
    assert (line.old_line, line.new_line, line.text) == (None, 37, PERMIT_5)
    assert cause.not_found_reason is None
    fix = cause.fix
    assert fix is not None
    assert (fix.action, fix.device, fix.file, fix.block, fix.lines) == (
        FixAction.REMOVE_LINE,
        "edge",
        EDGE_FILE,
        GUEST_IN_BLOCK,
        (PERMIT_5,),
    )
    assert (fix.status, fix.status_reason) == (
        FixStatus.VERIFIED,
        VERIFIED_NOTE.format(rule="R1"),
    )
    assert not _ours()


# ---------------------------------------------------------------- route: route_null (R4)


def test_route_fixture_names_the_changed_route_and_verifies_its_restore(tmp_path: Path) -> None:
    run = _run(_make_case(tmp_path, "route_null"))
    assert _letters(run) == ("PPPFPP", "PPPFPP", "PPPFPP")
    cause = _cause(run, RuleId.R4)
    assert cause.flow.dst_ip == ipaddress.IPv4Address("10.1.200.10")
    assert cause.flow.src_ip in ipaddress.IPv4Network("10.1.20.0/24")
    assert (cause.flow.protocol, cause.flow.dst_port, cause.flow.start_location) == (
        "TCP",
        443,
        STAFF_START,
    )
    assert (cause.old_disposition, cause.new_disposition) == (
        Disposition.DELIVERED_TO_SUBNET,
        Disposition.NULL_ROUTED,
    )
    assert [hop.device for hop in cause.old_path] == ["acc", "core", "dc"]
    assert [hop.device for hop in cause.new_path] == ["acc", "core"]
    line = cause.responsible
    assert line is not None, cause.not_found_reason
    assert (line.kind, line.change, line.device, line.file, line.block) == (
        ResponsibleKind.ROUTE,
        LineChange.CHANGED,
        "core",
        CORE_FILE,
        ROUTE_NULL,
    )
    assert (line.old_line, line.new_line, line.text) == (38, 38, ROUTE_NULL)
    fix = cause.fix
    assert fix is not None
    assert (fix.action, fix.device, fix.file, fix.lines) == (
        FixAction.RESTORE_ROUTE,
        "core",
        CORE_FILE,
        (ROUTE_DC,),
    )
    assert (fix.status, fix.status_reason) == (
        FixStatus.VERIFIED,
        VERIFIED_NOTE.format(rule="R4"),
    )
    assert not _ours()


# ---------------------------------------------------------------- a fix that breaks another rule


def test_fix_that_breaks_another_rule_is_not_verified(tmp_path: Path) -> None:
    run = _run(_make_case(tmp_path, "https_moved_up"))
    assert _letters(run) == ("FPPPPP", "FPPPPP", "FPPPPP")
    cause = _cause(run, RuleId.R1)
    line = cause.responsible
    assert line is not None, cause.not_found_reason
    assert (line.kind, line.change, line.device, line.file, line.block) == (
        ResponsibleKind.ACL_LINE,
        LineChange.ADDED,
        "edge",
        EDGE_FILE,
        GUEST_IN_BLOCK,
    )
    assert (line.old_line, line.new_line, line.text) == (None, 37, HTTPS_ANY_5)
    fix = cause.fix
    assert fix is not None
    assert (fix.action, fix.lines) == (FixAction.REMOVE_LINE, (HTTPS_ANY_5,))
    assert (fix.status, fix.status_reason) == (
        FixStatus.NOT_VERIFIED,
        "the fix breaks R2: PASS on the new snapshot, FAIL on the patched copy",
    )
    assert not _ours()


# ---------------------------------------------------------------- a forced tiny time limit


def test_tiny_time_limit_gives_not_verified_and_leaves_the_verdicts_unchanged(
    tmp_path: Path,
    permit_run: tuple[Path, pl.CaseRun],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, normal = permit_run
    monkeypatch.setattr(pl, "FixVerifier", functools.partial(FixVerifier, time_limit=TINY_LIMIT))
    try:
        run = _run(_make_case(tmp_path, "permit"))
    finally:
        _wait_for_fix_threads()
    assert run.verdicts == normal.verdicts
    cause = _cause(run, RuleId.R1)
    expected = _cause(normal, RuleId.R1)
    assert cause.fix is not None
    assert expected.fix is not None
    assert (cause.fix.status, cause.fix.status_reason) == (
        FixStatus.NOT_VERIFIED,
        f"timed out after {TINY_LIMIT:g} s",
    )
    assert (
        cause.fix.model_copy(
            update={"status": expected.fix.status, "status_reason": expected.fix.status_reason}
        )
        == expected.fix
    )
    assert cause.model_copy(update={"fix": expected.fix}) == expected
    assert not _ours()
