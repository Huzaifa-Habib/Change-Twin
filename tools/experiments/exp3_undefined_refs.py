"""Experiment 3: the columns of ``undefinedReferences``, and an ACL applied but never defined.

PROJECT_SPEC section 6 asks us to confirm the columns of ``undefinedReferences`` with
``.frame().columns``, and demo case 4 falls back to "an ACL applied but never defined" if too few
unsupported commands exist. The fixture ``tests/integration/fixtures/experiments/undefined_acl/``
is T1 with ``ip access-group PAYROLL_GUARD out`` on core Gi0/1 (towards dc, on the R1 and R4 paths)
and no ``PAYROLL_GUARD`` anywhere.

The script records, for that snapshot: ``fileParseStatus``, ``parseWarning``, ``initIssues``,
``undefinedReferences`` (columns and rows), and ``reachability`` for R1 and R4, to show how
Batfish treats traffic through an undefined ACL.

Example:
    uv run --group integration python -m tools.experiments.exp3_undefined_refs
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tools.experiments.common import (
    T1_FLOWS,
    dispositions,
    fixture_dir,
    format_table,
    load_snapshot,
    records,
    run_main,
    run_reachability,
)

__all__ = [
    "FIXTURE_NAME",
    "UndefinedRef",
    "main",
    "parse_undefined_references",
    "run",
]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp3")

FIXTURE_NAME = "undefined_acl"
SNAPSHOT_NAME = "exp3-undefined-acl"
RULES_TO_TRACE = ("R1", "R4")


@dataclass(frozen=True)
class UndefinedRef:
    """One ``undefinedReferences`` row in plain types.

    Attributes:
        file: ``File_Name``.
        struct_type: ``Struct_Type``.
        ref_name: ``Ref_Name``.
        context: ``Context``.
        lines: The 1-based line numbers from ``Lines`` (a ``FileLines`` object or a mapping).
    """

    file: str
    struct_type: str
    ref_name: str
    context: str
    lines: tuple[int, ...]


def _lines_of(value: object) -> tuple[int, ...]:
    """Read the line numbers from a ``Lines`` cell (pybatfish ``FileLines`` or its dict form).

    Args:
        value: The cell.

    Returns:
        The line numbers, sorted.
    """
    raw: object = (
        value.get("lines", ()) if isinstance(value, Mapping) else getattr(value, "lines", ())
    )
    if not isinstance(raw, list | tuple):
        return ()
    return tuple(sorted(int(str(item)) for item in raw))


def parse_undefined_references(rows: Sequence[Mapping[str, object]]) -> list[UndefinedRef]:
    """Turn ``undefinedReferences`` rows into :class:`UndefinedRef` values (pure).

    Args:
        rows: The rows as Batfish returned them.

    Returns:
        One value per row, sorted by file, line and name.
    """
    refs = [
        UndefinedRef(
            str(row.get("File_Name", "")),
            str(row.get("Struct_Type", "")),
            str(row.get("Ref_Name", "")),
            str(row.get("Context", "")),
            _lines_of(row.get("Lines")),
        )
        for row in rows
    ]
    return sorted(refs, key=lambda ref: (ref.file, ref.lines, ref.ref_name))


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 3 and log every answer.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    snapshot = load_snapshot(session, fixture_dir(FIXTURE_NAME), SNAPSHOT_NAME)
    q = session.q
    LOGGER.info("fileParseStatus:\n%s", format_table(records(q.fileParseStatus().answer().frame())))
    LOGGER.info("parseWarning:\n%s", format_table(records(q.parseWarning().answer().frame())))
    LOGGER.info("initIssues:\n%s", format_table(records(q.initIssues().answer().frame())))
    frame = q.undefinedReferences().answer().frame()
    LOGGER.info("undefinedReferences columns: %s", list(frame.columns))
    LOGGER.info("undefinedReferences rows:\n%s", format_table(records(frame)))
    LOGGER.info("parsed: %s", parse_undefined_references(records(frame)))
    for flow in T1_FLOWS:
        if flow.rule not in RULES_TO_TRACE:
            continue
        for action in ("SUCCESS", "FAILURE"):
            results = run_reachability(session, snapshot, flow, action)
            LOGGER.info(
                "%s reachability actions=%s rows=%d dispositions=%s",
                flow.rule,
                action,
                len(results),
                list(dispositions(results)),
            )
            for result in results:
                LOGGER.info(
                    "  TraceCount=%d traces=%s",
                    result.trace_count,
                    [(t.disposition, list(t.nodes)) for t in result.traces],
                )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 3 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
