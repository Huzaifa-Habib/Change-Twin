"""Experiment 10: ``filterLineReachability`` on a shadowed and a shadowing ACL line (ADR 0013 item
9).

ADR 0013 item 9 plans the advisory lint codes ``SHADOWED_LINE`` (an added line that can never match
because of an earlier line) and ``SHADOWING_LINE`` (an added line that makes a later line
unreachable), confirmed "where possible" with Batfish ``filterLineReachability``. This script
measures what that question returns on three snapshots of edge's ``GUEST_IN``:

- ``t1``: T1 as committed (no unreachable line expected by design);
- ``shadowed_line``: a guest-to-payroll permit added as line ``15``, below ``10 deny ip 10.1.10.0
  0.0.0.255 10.0.0.0 0.255.255.255``, which already matches all of its packets;
- ``shadowing_line``: ``5 deny ip 10.1.10.0 0.0.0.255 any`` added above every entry.

For each it logs the columns and every row of ``filterLineReachability(nodes="edge")``, read from
the raw answer JSON (:func:`unreachable_lines`).

Example:
    uv run --group integration python -m tools.experiments.exp10_filter_lines
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.experiments.common import REPO_ROOT, fixture_dir, load_snapshot, run_main

__all__ = ["SNAPSHOTS", "UnreachableLine", "main", "run", "unreachable_lines"]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp10")

SNAPSHOTS: tuple[tuple[str, Path], ...] = (
    ("exp10-t1", REPO_ROOT / "networks" / "T1"),
    ("exp10-shadowed", fixture_dir("shadowed_line")),
    ("exp10-shadowing", fixture_dir("shadowing_line")),
)


@dataclass(frozen=True)
class UnreachableLine:
    """One ``filterLineReachability`` row.

    Attributes:
        sources: The ``Sources`` column, as text (node and filter names).
        line: ``Unreachable_Line``.
        action: ``Unreachable_Line_Action``.
        blocking: ``Blocking_Lines``, in the order returned.
        different_action: ``Different_Action``.
        reason: ``Reason``.
        additional_info: ``Additional_Info``, or ``""``.
    """

    sources: tuple[str, ...]
    line: str
    action: str
    blocking: tuple[str, ...]
    different_action: bool | None
    reason: str
    additional_info: str


def _texts(value: object) -> tuple[str, ...]:
    """Return a raw list value as a tuple of texts; a scalar gives a one-item tuple (pure)."""
    if value is None:
        return ()
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    return (str(value),)


def unreachable_lines(rows: Sequence[Mapping[str, Any]]) -> list[UnreachableLine]:
    """Read raw ``filterLineReachability`` rows (pure).

    Args:
        rows: The raw rows.

    Returns:
        One :class:`UnreachableLine` per row, in row order; a missing column gives an empty value.
    """
    found: list[UnreachableLine] = []
    for row in rows:
        different = row.get("Different_Action")
        found.append(
            UnreachableLine(
                sources=_texts(row.get("Sources")),
                line=str(row.get("Unreachable_Line") or ""),
                action=str(row.get("Unreachable_Line_Action") or ""),
                blocking=_texts(row.get("Blocking_Lines")),
                different_action=different if isinstance(different, bool) else None,
                reason=str(row.get("Reason") or ""),
                additional_info=str(row.get("Additional_Info") or ""),
            )
        )
    return found


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 10.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    for name, folder in SNAPSHOTS:
        load_snapshot(session, folder, name)
        answer = session.q.filterLineReachability(nodes="edge").answer(snapshot=name)
        raw: dict[str, Any] = json.loads(json.dumps(answer))
        element = raw["answerElements"][0]
        columns = [column["name"] for column in element["metadata"]["columnMetadata"]]
        LOGGER.info("%s columns: %s", name, columns)
        LOGGER.info("%s rows=%d", name, len(element["rows"]))
        for row in element["rows"]:
            LOGGER.info("%s raw row: %s", name, json.dumps(row))
        for line in unreachable_lines(element["rows"]):
            LOGGER.info("%s parsed: %s", name, line)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 10 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
