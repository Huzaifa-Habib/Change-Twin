"""Integration tests: the baseline rule check on the real Batfish (Phase 1 task 4).

Needs ``docker compose up -d``; run with ``nox -s integration``. Every test works in its own
uniquely named Batfish network, deleted afterwards (:func:`tools.batfish_smoke.temporary_network`).
Nothing Batfish returns is edited; the tests only compare.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tools import baseline_check as bc
from tools.batfish_smoke import DEFAULT_HOST, DEFAULT_PORT, temporary_network
from tools.experiments.common import DEMO_PERMIT, GUEST_IN_FIRST_LINE

pytestmark = pytest.mark.integration

NETWORKS = Path(__file__).resolve().parents[2] / "networks"
PREFIX = "changetwin-baseline-it"


@pytest.fixture(scope="module")
def backend() -> Iterator[bc.BatfishBackend]:
    """A backend on a temporary Batfish network, deleted after the module."""
    from pybatfish.client.session import Session  # noqa: PLC0415

    session: Any = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(session, PREFIX):
        yield bc.BatfishBackend(session)


@pytest.mark.parametrize("name", bc.DEFAULT_NETWORKS)
def test_every_rule_holds_in_each_baseline_network(backend: bc.BatfishBackend, name: str) -> None:
    report = bc.check_network(backend, bc.load_network(NETWORKS, name))
    assert report.problems == (), bc.format_report(report)
    assert [check.rule for check in report.rules] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert all(check.holds for check in report.rules), bc.format_report(report)
    assert report.ok


def test_cli_exits_zero_on_all_three_networks() -> None:
    assert bc.main(["--network-prefix", PREFIX]) == bc.EXIT_OK


def _broken_t1(tmp_path: Path) -> Path:
    """A T1 copy in a temp networks folder; returns that networks folder."""
    networks = tmp_path / "networks"
    shutil.copytree(NETWORKS / "T1", networks / "T1")
    return networks


def test_broken_t1_with_the_demo_permit_fails_r1(
    backend: bc.BatfishBackend, tmp_path: Path
) -> None:
    """Negative: the demo permit at the top of GUEST_IN lets guest reach payroll, so R1 fails."""
    networks = _broken_t1(tmp_path)
    edge = networks / "T1" / "configs" / "edge.cfg"
    text = edge.read_text(encoding="utf-8")
    assert text.count(GUEST_IN_FIRST_LINE + "\n") == 1
    edge.write_text(
        text.replace(GUEST_IN_FIRST_LINE + "\n", DEMO_PERMIT + "\n" + GUEST_IN_FIRST_LINE + "\n"),
        encoding="utf-8",
        newline="\n",
    )
    report = bc.check_network(backend, bc.load_network(networks, "T1"))
    assert not report.ok
    failing = {check.rule: check for check in report.rules if not check.holds}
    assert set(failing) == {"R1"}, bc.format_report(report)
    assert failing["R1"].success_rows >= 1
    assert report.problems == ()
    assert bc.main(["T1", "--networks-dir", str(networks)]) == bc.EXIT_FAILED


def test_broken_t1_without_core_fails(backend: bc.BatfishBackend, tmp_path: Path) -> None:
    """Negative: without core.cfg the file check, the edges and the ALLOW rules via core fail."""
    networks = _broken_t1(tmp_path)
    (networks / "T1" / "configs" / "core.cfg").unlink()
    report = bc.check_network(backend, bc.load_network(networks, "T1"))
    assert not report.ok
    assert "configs/core.cfg: missing (device in inventory)" in report.problems
    assert any(problem.startswith("layer3Edges is missing") for problem in report.problems)
    failing = {check.rule for check in report.rules if not check.holds}
    assert {"R3", "R4", "R6"} <= failing, bc.format_report(report)
