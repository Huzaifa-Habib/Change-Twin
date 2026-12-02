"""Experiment 4: ``reachability`` with ``SUCCESS`` and ``FAILURE`` on T1, and the dispositions.

For each rule R1 to R6 (:data:`tools.experiments.common.T1_FLOWS`) the script runs
``reachability`` twice, with ``actions=SUCCESS`` and ``actions=FAILURE``, on two snapshots:
T1 as committed (``networks/T1``) and T1 with the demo permit (fixture ``permit``). It logs the
rows, the trace count and every trace (disposition and nodes), and the set of dispositions seen
per action (:func:`disposition_table`).

Example:
    uv run --group integration python -m tools.experiments.exp4_reachability
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.experiments.common import (
    REPO_ROOT,
    T1_FLOWS,
    FlowResult,
    RuleFlow,
    dispositions,
    fixture_dir,
    format_table,
    load_snapshot,
    run_main,
    run_reachability,
    sorted_unique,
)

__all__ = ["ACTIONS", "RuleRun", "disposition_table", "main", "run", "trace_rules"]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp4")

ACTIONS = ("SUCCESS", "FAILURE")
SNAPSHOTS: tuple[tuple[str, Path], ...] = (
    ("exp4-t1", REPO_ROOT / "networks" / "T1"),
    ("exp4-permit", fixture_dir("permit")),
)


@dataclass(frozen=True)
class RuleRun:
    """The ``reachability`` answer for one snapshot, rule and action.

    Attributes:
        snapshot: The snapshot name.
        rule: The rule id.
        action: ``SUCCESS`` or ``FAILURE``.
        results: The rows.
    """

    snapshot: str
    rule: str
    action: str
    results: tuple[FlowResult, ...]


def trace_rules(session: Any, snapshot: str, flows: Iterable[RuleFlow]) -> list[RuleRun]:
    """Run both actions for every rule on one snapshot.

    Args:
        session: A pybatfish session.
        snapshot: The snapshot name (already loaded).
        flows: The rules' packets.

    Returns:
        One run per rule and action.
    """
    return [
        RuleRun(
            snapshot, flow.rule, action, tuple(run_reachability(session, snapshot, flow, action))
        )
        for flow in flows
        for action in ACTIONS
    ]


def disposition_table(runs: Iterable[RuleRun]) -> list[dict[str, object]]:
    """One table row per run: rows, total traces and the dispositions seen (pure).

    Args:
        runs: The runs.

    Returns:
        Table rows with ``Snapshot, Rule, Action, Rows, Traces, Dispositions``.
    """
    return [
        {
            "Snapshot": run.snapshot,
            "Rule": run.rule,
            "Action": run.action,
            "Rows": len(run.results),
            "Traces": sum(len(result.traces) for result in run.results),
            "Dispositions": ",".join(dispositions(run.results)) or "-",
        }
        for run in runs
    ]


def all_dispositions(runs: Iterable[RuleRun], action: str) -> tuple[str, ...]:
    """Every disposition seen in the runs with ``action`` (pure).

    Args:
        runs: The runs.
        action: ``SUCCESS`` or ``FAILURE``.

    Returns:
        The sorted unique dispositions.
    """
    return sorted_unique(
        disposition
        for run in runs
        if run.action == action
        for disposition in dispositions(run.results)
    )


def log_runs(runs: Sequence[RuleRun]) -> None:
    """Log the table, every trace, and the disposition sets per action.

    Args:
        runs: The runs.
    """
    LOGGER.info("reachability summary:\n%s", format_table(disposition_table(runs)))
    for run in runs:
        for result in run.results:
            LOGGER.info(
                "%s %s %s TraceCount=%d flow=%s traces=%s",
                run.snapshot,
                run.rule,
                run.action,
                result.trace_count,
                result.flow,
                [(t.disposition, list(t.nodes)) for t in result.traces],
            )
    for action in ACTIONS:
        LOGGER.info(
            "dispositions seen with actions=%s: %s", action, list(all_dispositions(runs, action))
        )


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 4.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    runs: list[RuleRun] = []
    for name, folder in SNAPSHOTS:
        load_snapshot(session, folder, name)
        runs.extend(trace_rules(session, name, T1_FLOWS))
    log_runs(runs)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 4 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
