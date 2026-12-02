"""Experiment 6: ``differentialReachability`` on a T1 change (an input to ADR 0007).

The change is the demo permit (fixture ``permit``) against T1 as the reference. The script runs the
question with several bounds and logs, for each: the rows, every row's flow and trace counts, and
the wall-clock time of ``answer()`` (the best and worst of :data:`REPEATS` runs). The variants:

- ``unbounded``: no ``pathConstraints``, no ``headers``.
- ``guest_start``: start location limited to the guest interface.
- ``guest_payroll``: guest start plus destination 10.1.200.10.
- ``zones``: the ADR 0007 bound: start at every T1 zone interface, source and destination limited
  to the zone subnets plus the router loopbacks.
- ``zones_max1``: ``zones`` with ``maxTraces=1``.

The time is measured on the client around ``answer()``; Batfish has no timeout input for this
question (ADR 0007).

Example:
    uv run --group integration python -m tools.experiments.exp6_differential
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.experiments.common import (
    REPO_ROOT,
    T1_LOOPBACKS,
    fixture_dir,
    format_table,
    load_snapshot,
    run_main,
)

__all__ = ["REPEATS", "VARIANTS", "Variant", "main", "run", "timing_summary"]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp6")

REPEATS = 3
REFERENCE = "exp6-t1"
CHANGED = "exp6-permit"
ZONE_INTERFACES = (
    "@enter(edge[GigabitEthernet0/1])",
    "@enter(edge[GigabitEthernet0/3])",
    "@enter(dc[GigabitEthernet0/1])",
    "@enter(dc[GigabitEthernet0/2])",
    "@enter(acc[GigabitEthernet0/1])",
    "@enter(mgmt[GigabitEthernet0/1])",
)
"""T1 zone interfaces from ``networks/T1/inventory.json`` (the internet zone is outside the lab)."""

ZONE_SUBNETS = "10.1.10.0/24,10.1.30.0/24,10.1.200.0/24,10.1.201.0/24,10.1.20.0/24,10.1.99.0/24"


@dataclass(frozen=True)
class Variant:
    """One way of bounding the question.

    Attributes:
        name: A short name.
        start: The start-location specifier, or ``None`` for no ``pathConstraints``.
        src_ips: The source limit, or ``None``.
        dst_ips: The destination limit, or ``None``.
        max_traces: ``maxTraces``, or ``None`` for the Batfish default.
    """

    name: str
    start: str | None = None
    src_ips: str | None = None
    dst_ips: str | None = None
    max_traces: int | None = None


VARIANTS: tuple[Variant, ...] = (
    Variant("unbounded"),
    Variant("guest_start", start="@enter(edge[GigabitEthernet0/1])"),
    Variant("guest_payroll", start="@enter(edge[GigabitEthernet0/1])", dst_ips="10.1.200.10"),
    Variant(
        "zones",
        start=",".join(ZONE_INTERFACES),
        src_ips=ZONE_SUBNETS,
        dst_ips=f"{ZONE_SUBNETS},{T1_LOOPBACKS}",
    ),
    Variant(
        "zones_max1",
        start=",".join(ZONE_INTERFACES),
        src_ips=ZONE_SUBNETS,
        dst_ips=f"{ZONE_SUBNETS},{T1_LOOPBACKS}",
        max_traces=1,
    ),
)


def timing_summary(seconds: Sequence[float]) -> Mapping[str, float]:
    """Return the best and worst time, rounded to milliseconds (pure).

    Args:
        seconds: The measured times; must not be empty.

    Returns:
        ``{"min_s": ..., "max_s": ...}``.

    Raises:
        ValueError: If ``seconds`` is empty.
    """
    if not seconds:
        raise ValueError("no timings")
    return {"min_s": round(min(seconds), 3), "max_s": round(max(seconds), 3)}


def _ask(session: Any, variant: Variant) -> Any:
    """Build and answer the question for one variant.

    Args:
        session: A pybatfish session.
        variant: The bounds.

    Returns:
        The answer frame.
    """
    from pybatfish.datamodel.flow import HeaderConstraints, PathConstraints  # noqa: PLC0415

    kwargs: dict[str, Any] = {}
    if variant.start is not None:
        kwargs["pathConstraints"] = PathConstraints(startLocation=variant.start)
    if variant.src_ips is not None or variant.dst_ips is not None:
        kwargs["headers"] = HeaderConstraints(srcIps=variant.src_ips, dstIps=variant.dst_ips)
    if variant.max_traces is not None:
        kwargs["maxTraces"] = variant.max_traces
    question = session.q.differentialReachability(**kwargs)
    return question.answer(snapshot=CHANGED, reference_snapshot=REFERENCE).frame()


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 6.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    folders: tuple[tuple[str, Path], ...] = (
        (REFERENCE, REPO_ROOT / "networks" / "T1"),
        (CHANGED, fixture_dir("permit")),
    )
    for name, folder in folders:
        load_snapshot(session, folder, name)
    table: list[dict[str, object]] = []
    for variant in VARIANTS:
        seconds: list[float] = []
        frame: Any = None
        for _ in range(REPEATS):
            started = time.perf_counter()
            frame = _ask(session, variant)
            seconds.append(time.perf_counter() - started)
        LOGGER.info("%s columns: %s", variant.name, list(frame.columns))
        for row in frame.itertuples():
            LOGGER.info(
                "%s flow=%s Snapshot_TraceCount=%s %s Reference_TraceCount=%s %s",
                variant.name,
                row.Flow,
                row.Snapshot_TraceCount,
                [(str(t.disposition), len(t.hops)) for t in row.Snapshot_Traces],
                row.Reference_TraceCount,
                [(str(t.disposition), len(t.hops)) for t in row.Reference_Traces],
            )
        table.append({"Variant": variant.name, "Rows": len(frame), **timing_summary(seconds)})
    LOGGER.info("differentialReachability %s vs %s:\n%s", CHANGED, REFERENCE, format_table(table))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 6 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
