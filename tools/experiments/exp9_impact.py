"""Experiment 9: the bounded ``differentialReachability`` impact query of ADR 0007.

ADR 0007 asks, once per case, for the flows whose outcome changed between the old and the new
snapshot, bounded to the inventory's zones, with at most 50 example flows listed and a time limit.
Experiment 6 measured one T1 change; this one measures the ADR's exact bound on more changes and
answers the open points of ADR 0007: how many rows a change gives, how the bound behaves, how long
it takes (best and worst of :data:`REPEATS`), and how a client-side time limit can be enforced,
since the question has no timeout input.

Two bounds, both built from the snapshot's ``inventory.json`` zones (:func:`zone_bounds`):

- ``joint``: one question, start at every zone interface, sources and destinations limited to the
  zone subnets;
- ``per_zone``: one question per source zone, starting at that zone's interface with that zone's
  subnet as the source, destinations limited to the zone subnets; the rows of all questions are
  pooled.

Changes, each against T1 as the reference: ``t1`` (no change), ``permit``, ``deny_www``,
``printer_dns_deny`` (a side effect no rule names), ``route_null`` and ``route_removed``; and T3
against itself for the time on the largest lab network. Every row is described by
:func:`impact_rows` (zones, direction, dispositions) and the list is cut to :data:`CAP` rows by
:func:`cap_rows`.

Finally the time-limit mechanism: the ``joint`` question on ``route_removed`` is sent with
``background=True``; the client polls ``get_work_status`` until the work ends or a deadline passes,
then fetches the answer with ``get_answer``. It is run once with a 0 s deadline and once with 60 s,
and the network is deleted afterwards in both cases.

Example:
    uv run --group integration python -m tools.experiments.exp9_impact
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from changetwin.schema import Inventory, load_inventory
from tools.experiments.common import (
    REPO_ROOT,
    fixture_dir,
    format_table,
    load_snapshot,
    run_main,
)
from tools.experiments.exp6_differential import timing_summary

__all__ = [
    "CAP",
    "REPEATS",
    "SUCCESS_DISPOSITIONS",
    "ImpactRow",
    "ZoneBound",
    "cap_rows",
    "direction",
    "impact_rows",
    "main",
    "run",
    "zone_bounds",
    "zone_of",
]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp9")

REPEATS = 3
CAP = 50
SUCCESS_DISPOSITIONS = frozenset({"ACCEPTED", "DELIVERED_TO_SUBNET", "EXITS_NETWORK"})
"""The dispositions in Batfish's ``SUCCESS`` set (``reachability`` documentation)."""

TERMINAL_STATUSES = frozenset(
    {
        "ASSIGNMENTERROR",
        "REQUEUEFAILURE",
        "TERMINATEDABNORMALLY",
        "TERMINATEDBYUSER",
        "TERMINATEDNORMALLY",
    }
)
"""pybatfish's ``WorkStatusCode.is_terminated`` set (``pybatfish/client/consts.py``)."""

REFERENCE = "exp9-t1"
CHANGES: tuple[str, ...] = (
    "permit",
    "deny_www",
    "printer_dns_deny",
    "route_null",
    "route_removed",
)


@dataclass(frozen=True)
class ZoneBound:
    """One bounded question: start locations and address limits.

    Attributes:
        name: The source zone name, or ``joint`` for every zone at once.
        start: The start-location specifier (comma-separated ``@enter(node[interface])``).
        src_ips: The source limit (comma-separated subnets).
        dst_ips: The destination limit (comma-separated subnets).
    """

    name: str
    start: str
    src_ips: str
    dst_ips: str


@dataclass(frozen=True)
class ImpactRow:
    """One changed flow, described for the impact report.

    Attributes:
        src_zone: The zone holding the source address, or ``None``.
        dst_zone: The zone holding the destination address, or ``None``.
        direction: ``newly_allowed``, ``newly_blocked`` or ``changed`` (see :func:`direction`).
        start: ``node[interface]`` where the flow entered.
        src_ip: The source address.
        dst_ip: The destination address.
        protocol: The IP protocol.
        dst_port: The destination port, or ``None``.
        new: The new snapshot's dispositions, sorted, each once.
        old: The reference snapshot's dispositions, sorted, each once.
    """

    src_zone: str | None
    dst_zone: str | None
    direction: str
    start: str
    src_ip: str
    dst_ip: str
    protocol: str
    dst_port: int | None
    new: tuple[str, ...]
    old: tuple[str, ...]


def zone_bounds(inventory: Inventory) -> tuple[ZoneBound, list[ZoneBound]]:
    """Return the ``joint`` bound and the ``per_zone`` bounds of an inventory (pure).

    Args:
        inventory: The validated inventory.

    Returns:
        ``(joint, per_zone)``; ``per_zone`` has one bound per zone, in inventory order.
    """
    subnets = ",".join(str(zone.cidr) for zone in inventory.zones)
    starts = [f"@enter({zone.device}[{zone.interface}])" for zone in inventory.zones]
    joint = ZoneBound("joint", ",".join(starts), subnets, subnets)
    per_zone = [
        ZoneBound(zone.name, start, str(zone.cidr), subnets)
        for zone, start in zip(inventory.zones, starts, strict=True)
    ]
    return joint, per_zone


def zone_of(address: str, inventory: Inventory) -> str | None:
    """Return the name of the first zone whose subnet holds ``address`` (pure).

    Args:
        address: An IPv4 address as text.
        inventory: The validated inventory.

    Returns:
        The zone name, or ``None`` if no zone holds it.
    """
    ip = ipaddress.ip_address(address)
    for zone in inventory.zones:
        if ip in ipaddress.ip_network(str(zone.cidr)):
            return str(zone.name)
    return None


def _dispositions(traces: Sequence[Mapping[str, Any]] | None) -> tuple[str, ...]:
    """Return the sorted unique dispositions of raw traces (pure)."""
    return tuple(sorted({str(trace.get("disposition")) for trace in traces or []}))


def direction(new: Sequence[str], old: Sequence[str]) -> str:
    """Classify a changed flow (pure).

    Args:
        new: The new snapshot's dispositions.
        old: The reference snapshot's dispositions.

    Returns:
        ``newly_allowed`` when only the new snapshot has a success disposition, ``newly_blocked``
        when only the old one has, otherwise ``changed``.
    """
    new_ok = bool(SUCCESS_DISPOSITIONS.intersection(new))
    old_ok = bool(SUCCESS_DISPOSITIONS.intersection(old))
    if new_ok and not old_ok:
        return "newly_allowed"
    if old_ok and not new_ok:
        return "newly_blocked"
    return "changed"


def impact_rows(rows: Sequence[Mapping[str, Any]], inventory: Inventory) -> list[ImpactRow]:
    """Describe raw ``differentialReachability`` rows (pure).

    Args:
        rows: The raw rows (``Flow``, ``Snapshot_Traces``, ``Reference_Traces``, ...).
        inventory: The inventory whose zones are matched.

    Returns:
        One :class:`ImpactRow` per row, in row order.
    """
    described: list[ImpactRow] = []
    for row in rows:
        flow = row["Flow"]
        new = _dispositions(row.get("Snapshot_Traces"))
        old = _dispositions(row.get("Reference_Traces"))
        port = flow.get("dstPort")
        described.append(
            ImpactRow(
                src_zone=zone_of(str(flow["srcIp"]), inventory),
                dst_zone=zone_of(str(flow["dstIp"]), inventory),
                direction=direction(new, old),
                start=f"{flow.get('ingressNode')}[{flow.get('ingressInterface')}]",
                src_ip=str(flow["srcIp"]),
                dst_ip=str(flow["dstIp"]),
                protocol=str(flow.get("ipProtocol")),
                dst_port=int(port) if port is not None else None,
                new=new,
                old=old,
            )
        )
    return described


def _sort_key(row: ImpactRow) -> tuple[str, str, int, int, str, int]:
    """Return ADR 0007's fixed order: source zone, destination zone, then the flow fields."""
    return (
        row.src_zone or "",
        row.dst_zone or "",
        int(ipaddress.ip_address(row.src_ip)),
        int(ipaddress.ip_address(row.dst_ip)),
        row.protocol,
        -1 if row.dst_port is None else row.dst_port,
    )


def cap_rows(rows: Sequence[ImpactRow], limit: int = CAP) -> tuple[list[ImpactRow], int]:
    """Sort rows in ADR 0007's fixed order and keep the first ``limit`` (pure).

    Args:
        rows: The described rows.
        limit: The cap (ADR 0007: 50).

    Returns:
        ``(kept, found)``: the kept rows and the number of rows before the cut.
    """
    ordered = sorted(rows, key=_sort_key)
    return ordered[:limit], len(ordered)


# ------------------------------------------------------------------ Batfish I/O edge


def _question(session: Any, bound: ZoneBound) -> Any:
    """Build the bounded question."""
    from pybatfish.datamodel.flow import HeaderConstraints, PathConstraints  # noqa: PLC0415

    return session.q.differentialReachability(
        pathConstraints=PathConstraints(startLocation=bound.start),
        headers=HeaderConstraints(srcIps=bound.src_ips, dstIps=bound.dst_ips),
    )


def _rows(answer: Any) -> list[dict[str, Any]]:
    """Return the raw rows of an answer."""
    raw: dict[str, Any] = json.loads(json.dumps(answer))
    rows: list[dict[str, Any]] = raw["answerElements"][0]["rows"]
    return rows


def _ask(
    session: Any, bounds: Sequence[ZoneBound], snapshot: str, reference: str
) -> tuple[list[dict[str, Any]], list[float]]:
    """Ask the bounded question(s) :data:`REPEATS` times; return the last rows and the times."""
    seconds: list[float] = []
    rows: list[dict[str, Any]] = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        rows = []
        for bound in bounds:
            answer = _question(session, bound).answer(
                snapshot=snapshot, reference_snapshot=reference
            )
            rows.extend(_rows(answer))
        seconds.append(time.perf_counter() - started)
    return rows, seconds


def _log_impact(label: str, rows: Sequence[Mapping[str, Any]], inventory: Inventory) -> None:
    """Log the capped, described rows."""
    kept, found = cap_rows(impact_rows(rows, inventory))
    LOGGER.info("%s: rows=%d kept=%d", label, found, len(kept))
    for row in kept:
        LOGGER.info(
            "  %s->%s %s start=%s %s->%s %s/%s new=%s old=%s",
            row.src_zone,
            row.dst_zone,
            row.direction,
            row.start,
            row.src_ip,
            row.dst_ip,
            row.protocol,
            row.dst_port,
            list(row.new),
            list(row.old),
        )


def _deadline_run(session: Any, bound: ZoneBound, snapshot: str, deadline_s: float) -> None:
    """Send the question in the background and poll until it ends or the deadline passes."""
    question = _question(session, bound)
    started = time.perf_counter()
    work_id = question.answer(snapshot=snapshot, reference_snapshot=REFERENCE, background=True)
    statuses: list[str] = []
    status = ""
    while True:
        status = str(session.get_work_status(work_id).get("workstatus"))
        if not statuses or statuses[-1] != status:
            statuses.append(status)
        if status in TERMINAL_STATUSES:
            break
        if time.perf_counter() - started >= deadline_s:
            break
        time.sleep(0.1)
    elapsed = time.perf_counter() - started
    LOGGER.info(
        "background deadline=%ss: statuses=%s stopped_after=%.3fs",
        deadline_s,
        statuses,
        elapsed,
    )
    if status == "TERMINATEDNORMALLY":
        answer = session.get_answer(question.get_name(), snapshot, REFERENCE)
        LOGGER.info("background deadline=%ss: get_answer rows=%d", deadline_s, len(_rows(answer)))


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 9.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    t1 = load_inventory(REPO_ROOT / "networks" / "T1" / "inventory.json")
    joint, per_zone = zone_bounds(t1)
    LOGGER.info("joint bound: start=%s src=%s dst=%s", joint.start, joint.src_ips, joint.dst_ips)
    load_snapshot(session, REPO_ROOT / "networks" / "T1", REFERENCE)
    snapshots: list[tuple[str, str]] = [("t1", REFERENCE)]
    for change in CHANGES:
        name = f"exp9-{change.replace('_', '-')}"
        load_snapshot(session, fixture_dir(change), name)
        snapshots.append((change, name))
    table: list[dict[str, object]] = []
    for change, name in snapshots:
        for label, bounds in (("joint", [joint]), ("per_zone", per_zone)):
            rows, seconds = _ask(session, bounds, name, REFERENCE)
            _log_impact(f"{change} {label}", rows, t1)
            table.append(
                {"Change": change, "Bound": label, "Rows": len(rows), **timing_summary(seconds)}
            )
    t3_dir: Path = REPO_ROOT / "networks" / "T3"
    t3 = load_inventory(t3_dir / "inventory.json")
    t3_joint, t3_per_zone = zone_bounds(t3)
    load_snapshot(session, t3_dir, "exp9-t3")
    for label, bounds in (("joint", [t3_joint]), ("per_zone", t3_per_zone)):
        rows, seconds = _ask(session, bounds, "exp9-t3", "exp9-t3")
        table.append(
            {"Change": "t3 (vs t3)", "Bound": label, "Rows": len(rows), **timing_summary(seconds)}
        )
    LOGGER.info(
        "differentialReachability against %s (T3 against itself):\n%s",
        REFERENCE,
        format_table(table),
    )
    for deadline in (0.0, 60.0):
        _deadline_run(session, joint, "exp9-route-removed", deadline)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 9 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
