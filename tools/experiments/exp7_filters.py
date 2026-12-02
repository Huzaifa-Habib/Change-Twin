"""Experiment 7: do ``testFilters`` and ``searchFilters`` return the matching ACL line?

ADR 0006 plans to name the ACL line responsible for a FAIL with ``testFilters`` and its
``Line_Content``. This script checks that on three snapshots: T1, the ``permit`` fixture (demo
permit) and the ``permit_log_cookie`` fixture (the same permit with ``log GUESTTAG``, which
experiment 1 found Batfish does not recognise). For each it runs:

- ``testFilters`` on edge ``GUEST_IN`` with the R1 packet (10.1.10.10 to 10.1.200.10, tcp/443);
- ``searchFilters`` on edge ``GUEST_IN`` for any permitted guest packet to 10.1.200.10.

It logs the columns, ``Action`` and ``Line_Content`` of every row (:func:`matched_lines`).

Example:
    uv run --group integration python -m tools.experiments.exp7_filters
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tools.experiments.common import (
    REPO_ROOT,
    fixture_dir,
    load_snapshot,
    records,
    run_main,
)

__all__ = ["SNAPSHOTS", "main", "matched_lines", "run"]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp7")

SNAPSHOTS: tuple[tuple[str, Path], ...] = (
    ("exp7-t1", REPO_ROOT / "networks" / "T1"),
    ("exp7-permit", fixture_dir("permit")),
    ("exp7-permit-log-cookie", fixture_dir("permit_log_cookie")),
)


def matched_lines(rows: Sequence[Mapping[str, object]]) -> list[tuple[str, str]]:
    """Return ``(Action, Line_Content)`` for every row, as text (pure).

    Args:
        rows: ``testFilters`` or ``searchFilters`` rows.

    Returns:
        The pairs in row order; a missing column gives ``""``.
    """
    return [(str(row.get("Action", "")), str(row.get("Line_Content", ""))) for row in rows]


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 7.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    r1_packet = HeaderConstraints(
        srcIps="10.1.10.10", dstIps="10.1.200.10", ipProtocols=["tcp"], dstPorts="443"
    )
    to_payroll = HeaderConstraints(srcIps="10.1.10.0/24", dstIps="10.1.200.10")
    for name, folder in SNAPSHOTS:
        load_snapshot(session, folder, name)
        tested = session.q.testFilters(headers=r1_packet, nodes="edge", filters="GUEST_IN")
        frame = tested.answer(snapshot=name).frame()
        LOGGER.info("%s testFilters columns: %s", name, list(frame.columns))
        rows = records(frame)
        LOGGER.info("%s testFilters R1 packet: %s", name, matched_lines(rows))
        for row in rows:
            LOGGER.info("%s testFilters Flow: %s", name, row.get("Flow"))
        searched = session.q.searchFilters(
            headers=to_payroll, nodes="edge", filters="GUEST_IN", action="permit"
        )
        frame = searched.answer(snapshot=name).frame()
        LOGGER.info("%s searchFilters columns: %s", name, list(frame.columns))
        rows = records(frame)
        LOGGER.info(
            "%s searchFilters permit guest->payroll: rows=%d %s",
            name,
            len(rows),
            matched_lines(rows),
        )
        for row in rows:
            LOGGER.info("%s searchFilters Flow: %s", name, row.get("Flow"))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 7 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
