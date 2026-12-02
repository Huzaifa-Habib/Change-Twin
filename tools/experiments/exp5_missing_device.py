"""Experiment 5: which disposition does a missing ``core.cfg`` give R1?

Coverage check C1 (PROJECT_SPEC section 6) expects a traced flow that needs a missing device to
end in ``INSUFFICIENT_INFO``. This script checks that on two fixtures: ``no_core`` (T1 without
``core.cfg``) and ``permit_no_core`` (the demo case 1 shape: the demo permit plus no
``core.cfg``). It runs every rule with both actions (reusing experiment 4) and also logs
``fileParseStatus`` and ``initIssues``, since a missing file is not a parse problem.

Example:
    uv run --group integration python -m tools.experiments.exp5_missing_device
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from typing import Any

from tools.experiments.common import (
    T1_FLOWS,
    fixture_dir,
    format_table,
    load_snapshot,
    records,
    run_main,
)
from tools.experiments.exp4_reachability import log_runs, trace_rules

__all__ = ["FIXTURES", "main", "run"]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp5")

FIXTURES: tuple[tuple[str, str], ...] = (
    ("exp5-no-core", "no_core"),
    ("exp5-permit-no-core", "permit_no_core"),
)


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 5.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    runs = []
    for name, fixture in FIXTURES:
        load_snapshot(session, fixture_dir(fixture), name)
        LOGGER.info(
            "%s fileParseStatus:\n%s",
            name,
            format_table(records(session.q.fileParseStatus().answer(snapshot=name).frame())),
        )
        LOGGER.info(
            "%s initIssues:\n%s",
            name,
            format_table(records(session.q.initIssues().answer(snapshot=name).frame())),
        )
        runs.extend(trace_rules(session, name, T1_FLOWS))
    log_runs(runs)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 5 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
