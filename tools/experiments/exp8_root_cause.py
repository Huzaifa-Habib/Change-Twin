"""Experiment 8: which Batfish output names the line responsible for a FAIL? (input to ADR 0006)

ADR 0006 wants, for each ``changetwin`` FAIL, the failing flow, its old and new path, and the config
line responsible: an ACL line confirmed with ``testFilters`` (``Line_Content``) or the route that
changed. This script measures what Batfish gives on four T1 FAIL fixtures, with T1 as the old
snapshot:

- ``permit`` (R1, DENY): the demo permit at the top of ``GUEST_IN`` lets guest https reach payroll;
- ``deny_www`` (R2, ALLOW): a deny for guest http above the R2 permit;
- ``route_null`` (R4, ALLOW): core's payroll route sent to ``Null0``;
- ``route_removed`` (R4, ALLOW): core's payroll route removed.

For each fixture and both snapshots it runs ``reachability`` for the rule with ``actions=SUCCESS``
and ``actions=FAILURE`` and logs every trace hop by hop, with the filter named by each ``Filter``
step and the routes named by each ``Routing`` step (:func:`hop_summary`). For every ``Filter`` step
on the new snapshot it then runs ``testFilters`` on that node and filter with the row's flow, on
both snapshots, and logs ``Action``, ``Line_Content`` and the raw ``Trace`` column. For each route
fixture it runs ``routes`` on the node where the old and new paths part, for the prefix the old
trace used there, on both snapshots.

Everything is read from the raw answer JSON (the dict pybatfish received), not from pandas frames,
so the pure helpers here are the same shape the engine's parser reads.

Example:
    uv run --group integration python -m tools.experiments.exp8_root_cause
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

from tools.experiments.common import (
    REPO_ROOT,
    T1_FLOWS,
    RuleFlow,
    fixture_dir,
    load_snapshot,
    run_main,
)

__all__ = [
    "CASES",
    "FailCase",
    "FilterStep",
    "RouteStep",
    "filter_steps",
    "flow_text",
    "hop_summary",
    "main",
    "parting_node",
    "route_steps",
    "run",
]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp8")

OLD = "exp8-t1"
ACTIONS = ("SUCCESS", "FAILURE")


@dataclass(frozen=True)
class FailCase:
    """One FAIL fixture.

    Attributes:
        fixture: The fixture folder name.
        rule: The rule the fixture breaks.
    """

    fixture: str
    rule: str


CASES: tuple[FailCase, ...] = (
    FailCase("permit", "R1"),
    FailCase("deny_www", "R2"),
    FailCase("route_null", "R4"),
    FailCase("route_removed", "R4"),
)


@dataclass(frozen=True)
class FilterStep:
    """A ``Filter`` step of a trace hop.

    Attributes:
        node: The hop's node.
        action: ``PERMITTED`` or ``DENIED``.
        filter: The filter (ACL) name.
        filter_type: ``INGRESS_FILTER``, ``EGRESS_FILTER`` and so on.
        input_interface: The interface the flow entered on, or ``""``.
    """

    node: str
    action: str
    filter: str
    filter_type: str
    input_interface: str


@dataclass(frozen=True)
class RouteStep:
    """A ``Routing`` step of a trace hop: the routes Batfish used.

    Attributes:
        node: The hop's node.
        action: The step action, for example ``FORWARDED`` or ``NULL_ROUTED``.
        routes: ``(protocol, network, next hop)`` for each route, as text.
    """

    node: str
    action: str
    routes: tuple[tuple[str, str, str], ...]


def _text(value: object) -> str:
    """Return ``value`` as text, ``""`` for ``None`` (pure)."""
    return "" if value is None else str(value)


def _node(hop: Mapping[str, Any]) -> str:
    """Return a hop's node name from the raw ``{"node": {"name": ...}}`` shape (pure)."""
    node = hop.get("node")
    if isinstance(node, Mapping):
        return _text(node.get("name"))
    return _text(node)


def _next_hop(route: Mapping[str, Any]) -> str:
    """Return a raw route's next hop as text: an IP, an interface, or the raw type (pure)."""
    hop = route.get("nextHop")
    if isinstance(hop, Mapping):
        for key in ("ip", "interface", "vrf"):
            if hop.get(key):
                return f"{hop.get('type')} {hop[key]}"
        return _text(hop.get("type"))
    return _text(route.get("nextHopIp"))


def filter_steps(trace: Mapping[str, Any]) -> list[FilterStep]:
    """Return every ``Filter`` step of a raw trace, in path order (pure).

    Args:
        trace: One raw trace (``{"disposition": ..., "hops": [...]}``).

    Returns:
        The filter steps.
    """
    found: list[FilterStep] = []
    for hop in trace.get("hops") or []:
        for step in hop.get("steps") or []:
            if step.get("type") != "Filter":
                continue
            detail = step.get("detail") or {}
            found.append(
                FilterStep(
                    node=_node(hop),
                    action=_text(step.get("action")),
                    filter=_text(detail.get("filter")),
                    filter_type=_text(detail.get("type")),
                    input_interface=_text(detail.get("inputInterface")),
                )
            )
    return found


def route_steps(trace: Mapping[str, Any]) -> list[RouteStep]:
    """Return every ``Routing`` step of a raw trace, in path order (pure).

    Args:
        trace: One raw trace.

    Returns:
        The routing steps with the routes each one names.
    """
    found: list[RouteStep] = []
    for hop in trace.get("hops") or []:
        for step in hop.get("steps") or []:
            if step.get("type") != "Routing":
                continue
            detail = step.get("detail") or {}
            routes = tuple(
                (_text(route.get("protocol")), _text(route.get("network")), _next_hop(route))
                for route in detail.get("routes") or []
            )
            found.append(RouteStep(_node(hop), _text(step.get("action")), routes))
    return found


def hop_summary(trace: Mapping[str, Any]) -> list[str]:
    """Describe a raw trace hop by hop: node, then each step's action and its key detail (pure).

    A ``Filter`` step shows ``ACTION(filter type)``; a ``Routing`` step shows ``ACTION[routes]``;
    any other step shows its action only.

    Args:
        trace: One raw trace.

    Returns:
        One line per hop.
    """
    lines: list[str] = []
    for hop in trace.get("hops") or []:
        parts: list[str] = []
        for step in hop.get("steps") or []:
            action = _text(step.get("action"))
            detail = step.get("detail") or {}
            if step.get("type") == "Filter":
                parts.append(f"{action}({detail.get('filter')} {detail.get('type')})")
            elif step.get("type") == "Routing":
                routes = ", ".join(
                    f"{route.get('protocol')} {route.get('network')} via {_next_hop(route)}"
                    for route in detail.get("routes") or []
                )
                parts.append(f"{action}[{routes}]")
            else:
                parts.append(action)
        lines.append(f"{_node(hop)}: {' '.join(parts)}")
    return lines


def flow_text(flow: Mapping[str, Any]) -> str:
    """Return a raw flow as ``node[interface] src:port->dst:port PROTOCOL`` (pure).

    Args:
        flow: A raw ``Flow`` value.

    Returns:
        The short text.
    """
    return (
        f"{flow.get('ingressNode')}[{flow.get('ingressInterface')}] "
        f"{flow.get('srcIp')}:{flow.get('srcPort')}->{flow.get('dstIp')}:{flow.get('dstPort')} "
        f"{flow.get('ipProtocol')}"
    )


def parting_node(old: Sequence[RouteStep], new: Sequence[RouteStep]) -> RouteStep | None:
    """Return the old routing step at the first node where the old and new routing differ (pure).

    Args:
        old: The routing steps of the old trace.
        new: The routing steps of the new trace.

    Returns:
        The old step at the first position whose node, action or routes differ, or ``None`` when the
        new steps equal the old ones (or the old trace has no routing step there).
    """
    for index, step in enumerate(old):
        if index >= len(new) or new[index] != step:
            return step
    return None


# ------------------------------------------------------------------ Batfish I/O edge


def _raw(answer: Any) -> dict[str, Any]:
    """Return a pybatfish answer as the plain JSON the service sent."""
    raw: dict[str, Any] = json.loads(json.dumps(answer))
    return raw


def _rows(answer: Any) -> list[dict[str, Any]]:
    """Return the rows of a raw table answer."""
    rows: list[dict[str, Any]] = _raw(answer)["answerElements"][0]["rows"]
    return rows


def _reachability(session: Any, snapshot: str, flow: RuleFlow, action: str) -> list[dict[str, Any]]:
    """Run ``reachability`` for one rule and action; return the raw rows."""
    from pybatfish.datamodel.flow import HeaderConstraints, PathConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps=flow.src_ips, dstIps=flow.dst_ips, applications=list(flow.applications) or None
    )
    question = session.q.reachability(
        pathConstraints=PathConstraints(startLocation=flow.start), headers=headers, actions=action
    )
    return _rows(question.answer(snapshot=snapshot))


def _test_filter(session: Any, snapshot: str, step: FilterStep, flow: Mapping[str, Any]) -> None:
    """Run ``testFilters`` for one filter step and flow on one snapshot; log the result."""
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps=str(flow["srcIp"]),
        dstIps=str(flow["dstIp"]),
        ipProtocols=[str(flow["ipProtocol"])],
        srcPorts=str(flow["srcPort"]) if flow.get("srcPort") is not None else None,
        dstPorts=str(flow["dstPort"]) if flow.get("dstPort") is not None else None,
    )
    kwargs: dict[str, Any] = {"headers": headers, "nodes": step.node, "filters": step.filter}
    if step.input_interface:
        kwargs["startLocation"] = f"@enter({step.node}[{step.input_interface}])"
    answer = _raw(session.q.testFilters(**kwargs).answer(snapshot=snapshot))
    element = answer["answerElements"][0]
    columns = [column["name"] for column in element["metadata"]["columnMetadata"]]
    LOGGER.info("    testFilters %s %s/%s columns: %s", snapshot, step.node, step.filter, columns)
    for row in element["rows"]:
        LOGGER.info(
            "    testFilters %s Action=%s Line_Content=%r",
            snapshot,
            row["Action"],
            row["Line_Content"],
        )
        LOGGER.info("    testFilters %s Trace=%s", snapshot, json.dumps(row.get("Trace")))


def _routes(session: Any, snapshot: str, node: str, network: str) -> None:
    """Run ``routes`` for one node and prefix on one snapshot; log the rows."""
    answer = _raw(session.q.routes(nodes=node, network=network).answer(snapshot=snapshot))
    element = answer["answerElements"][0]
    columns = [column["name"] for column in element["metadata"]["columnMetadata"]]
    LOGGER.info("    routes %s node=%s network=%s columns: %s", snapshot, node, network, columns)
    LOGGER.info("    routes %s rows=%d", snapshot, len(element["rows"]))
    for row in element["rows"]:
        LOGGER.info(
            "    routes %s %s %s %s Next_Hop=%s Next_Hop_IP=%s",
            snapshot,
            row.get("Node"),
            row.get("Network"),
            row.get("Protocol"),
            json.dumps(row.get("Next_Hop")),
            row.get("Next_Hop_IP"),
        )


def _log_rows(label: str, rows: Sequence[Mapping[str, Any]]) -> None:
    """Log every reachability row and its traces hop by hop."""
    LOGGER.info("  %s rows=%d", label, len(rows))
    for row in rows:
        LOGGER.info("    flow=%s TraceCount=%s", flow_text(row["Flow"]), row["TraceCount"])
        for trace in row["Traces"]:
            LOGGER.info("    disposition=%s", trace["disposition"])
            for line in hop_summary(trace):
                LOGGER.info("      %s", line)


def _first_trace(rows: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """Return the first trace of the first row, or ``None``."""
    for row in rows:
        for trace in row.get("Traces") or []:
            return trace  # type: ignore[no-any-return]
    return None


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 8.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0.
    """
    del args
    flows = {flow.rule: flow for flow in T1_FLOWS}
    load_snapshot(session, REPO_ROOT / "networks" / "T1", OLD)
    for case in CASES:
        new = f"exp8-{case.fixture.replace('_', '-')}"
        folder: Path = fixture_dir(case.fixture)
        load_snapshot(session, folder, new)
        flow = flows[case.rule]
        LOGGER.info("=== %s (%s, %s)", case.fixture, case.rule, flow.expect)
        answers: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for snapshot in (OLD, new):
            for action in ACTIONS:
                rows = _reachability(session, snapshot, flow, action)
                answers[snapshot, action] = rows
                _log_rows(f"{snapshot} {action}", rows)
        for action in ACTIONS:
            for row in answers[new, action]:
                for trace in row["Traces"]:
                    for step in filter_steps(trace):
                        LOGGER.info(
                            "  filter step on %s %s: %s %s %s",
                            new,
                            action,
                            step.node,
                            step.action,
                            step.filter,
                        )
                        for snapshot in (OLD, new):
                            _test_filter(session, snapshot, step, row["Flow"])
        old_trace = _first_trace(answers[OLD, "SUCCESS"] + answers[OLD, "FAILURE"])
        new_trace = _first_trace(answers[new, "SUCCESS"] + answers[new, "FAILURE"])
        if old_trace is None or new_trace is None:
            continue
        parted = parting_node(route_steps(old_trace), route_steps(new_trace))
        LOGGER.info("  routing parts at: %s", parted)
        if parted is not None and parted.routes:
            for snapshot in (OLD, new):
                _routes(session, snapshot, parted.node, parted.routes[0][1])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 8 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
