"""Unit, module, functional, property and regression tests for ``changetwin.root_cause`` (M3).

No Batfish service is needed. The FAIL fixtures are the Phase 2 experiment fixtures
(``tests/integration/fixtures/experiments/``: ``permit``, ``deny_www``, ``route_null``,
``route_removed``) with ``networks/T1`` as the old snapshot. Their traces and ``testFilters``
rows are built by hand from experiment 8's printed output in ``docs/batfish_notes.md`` (the
dispositions, nodes, step actions, ACL names, routes, ``Line_Content`` and file name, as printed,
nothing more); the configs are the committed files. The demo cases run on the saved
``evidence/demo/`` answers, never edited.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter

from changetwin import root_cause as rc
from changetwin.batfish_client import (
    DifferentialFlow,
    FilterMatch,
    Flow,
    FlowTraces,
    Hop,
    Route,
    RuleDifferential,
    RuleReachability,
    Step,
    Trace,
    load_evidence_facts,
)
from changetwin.dependency import dependency_sets
from changetwin.errors import BatfishServiceError, RootCauseError
from changetwin.gate import SNAPSHOT_ORDER, SnapshotView, evaluate_gate
from changetwin.inventory import load_case_inputs, load_network, read_configs
from changetwin.ios_blocks import (
    Block,
    BlockKind,
    ConfigLine,
    EditAction,
    LineEdit,
    ParsedConfig,
    parse_config,
    read_snapshot,
)
from changetwin.schema import (
    RULE_IDS,
    Checks,
    CheckStatus,
    ConfigText,
    Expect,
    FixAction,
    FixStatus,
    ImpactDirection,
    ImpactStatus,
    LineChange,
    Reason,
    ResponsibleKind,
    RootCause,
    RuleId,
    Verdict,
    Workflow,
)
from changetwin.verdict import RuleVerdict, TrafficFacts, decide

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence" / "demo"
FIXTURES = ROOT / "tests" / "integration" / "fixtures" / "experiments"
T1 = ROOT / "networks" / "T1"
IMPACT_ROWS = 60
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")
PASSED = Checks(C1=CheckStatus.PASS, C2=CheckStatus.PASS, C3=CheckStatus.PASS)
REASON = TypeAdapter(Reason)
CONFIG_TEXT = TypeAdapter(ConfigText)
CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")

GI1 = "GigabitEthernet0/1"
EDGE_FILE = "configs/edge.cfg"
CORE_FILE = "configs/core.cfg"
PERMIT_5 = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
DENY_10 = "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"
DENY_15_WWW = "15 deny tcp 10.1.10.0 0.0.0.255 any eq www"
PERMIT_20_WWW = "20 permit tcp 10.1.10.0 0.0.0.255 any eq www"

# ---------------------------------------------------------------- hand-built facts (experiment 8)


def _flow(
    node: str = "edge",
    src: str = "10.1.10.0",
    dst: str = "10.1.200.10",
    port: int | None = 443,
    protocol: str = "TCP",
) -> Flow:
    return Flow(node, GI1, src, dst, protocol, 49152, port, None, None)


def _received(interface: str | None = GI1) -> Step:
    return Step("EnterInputInterface", "RECEIVED", interface=interface)


def _filter(action: str, name: str = "GUEST_IN") -> Step:
    return Step("Filter", action, interface=GI1, filter=name, filter_type="INGRESS_FILTER")


def _routing(protocol: str, network: str, next_hop: str, action: str = "FORWARDED") -> Step:
    return Step("Routing", action, routes=(Route(protocol, network, next_hop),))


SENT = Step("ExitOutputInterface", "TRANSMITTED")
DELIVERED = Step("ArpCheck", "DELIVERED_TO_SUBNET")

# exp8 "permit": T1 denies guest https at edge GUEST_IN; the new edge permits it to payroll.
PERMIT_OLD = Trace("DENIED_IN", (Hop("edge", (_received(), _filter("DENIED"))),))
PERMIT_NEW = Trace(
    "DELIVERED_TO_SUBNET",
    (
        Hop(
            "edge",
            (
                _received(),
                _filter("PERMITTED"),
                _routing("static", "10.1.200.0/24", "ip 10.1.255.2"),
                SENT,
            ),
        ),
        Hop("core", (_received(None), _routing("static", "10.1.200.0/24", "ip 10.1.255.6"), SENT)),
        Hop(
            "dc",
            (
                _received(None),
                _routing("connected", "10.1.200.0/24", f"interface {GI1}"),
                SENT,
                DELIVERED,
            ),
        ),
    ),
)
# exp8 "deny_www": R2 http now DENIED_IN at edge GUEST_IN (line 15), T1 exits the network.
WWW_FLOW = _flow(dst="198.51.100.10", port=80)
WWW_OLD = Trace(
    "EXITS_NETWORK",
    (
        Hop(
            "edge",
            (
                _received(),
                _filter("PERMITTED"),
                _routing("static", "0.0.0.0/0", "ip 203.0.113.2"),
                SENT,
                Step("ArpCheck", "EXITS_NETWORK"),
            ),
        ),
    ),
)
WWW_NEW = Trace("DENIED_IN", (Hop("edge", (_received(), _filter("DENIED"))),))
# exp8 "route_null" and "route_removed": R4 staff https from acc to payroll.
ROUTE_FLOW = _flow(node="acc", src="10.1.20.0")
ACC_HOP = Hop("acc", (_received(), _routing("static", "0.0.0.0/0", "ip 10.1.255.9"), SENT))
ROUTE_OLD = Trace(
    "DELIVERED_TO_SUBNET",
    (
        ACC_HOP,
        Hop("core", (_received(None), _routing("static", "10.1.200.0/24", "ip 10.1.255.6"), SENT)),
        Hop(
            "dc",
            (
                _received(None),
                _routing("connected", "10.1.200.0/24", f"interface {GI1}"),
                SENT,
                DELIVERED,
            ),
        ),
    ),
)
NULL_NEW = Trace(
    "NULL_ROUTED",
    (
        ACC_HOP,
        Hop(
            "core",
            (_received(None), _routing("static", "10.1.200.0/24", "discard", "NULL_ROUTED")),
        ),
    ),
)
REMOVED_NEW = Trace(
    "LOOP",
    (
        ACC_HOP,
        Hop("core", (_received(None), _routing("static", "0.0.0.0/0", "ip 10.1.255.1"), SENT)),
        Hop("edge", (_received(None), _routing("static", "10.1.200.0/24", "ip 10.1.255.2"), SENT)),
        Hop("core", (_received(None), Step("Loop", "LOOP"))),
    ),
)

# exp8 testFilters rows: (snapshot, node, ACL) -> (Action, Line_Content), file configs/edge.cfg.
EXP8_FILTERS: Mapping[str, Mapping[str, tuple[str, str]]] = {
    "permit": {"old": ("DENY", DENY_10), "new": ("PERMIT", PERMIT_5)},
    "deny_www": {"old": ("PERMIT", PERMIT_20_WWW), "new": ("DENY", DENY_15_WWW)},
}


class Lookup:
    """A fake ``testFilters`` edge that serves fixed rows and records each call."""

    def __init__(self, rows: Mapping[str, FilterMatch | None]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, str, str, str | None]] = []

    def __call__(
        self, snapshot: str, node: str, filter_name: str, flow: Flow, start: str | None, /
    ) -> FilterMatch | None:
        self.calls.append((snapshot, node, filter_name, start))
        return self.rows.get(snapshot)


def _exp8_lookup(fixture: str) -> Lookup:
    rows = EXP8_FILTERS[fixture]
    return Lookup({name: FilterMatch(*rows[name], EDGE_FILE) for name in ("old", "new")})


@cache
def _configs(folder: Path) -> Mapping[str, ParsedConfig]:
    return read_snapshot(folder)


def _pair_configs(fixture: str) -> tuple[Mapping[str, ParsedConfig], Mapping[str, ParsedConfig]]:
    return _configs(T1), _configs(FIXTURES / fixture)


def _verdict(
    rule: RuleId = RuleId.R1,
    expect: Expect = Expect.DENY,
    verdict: Verdict = Verdict.FAIL,
    workflow: Workflow = Workflow.CHANGETWIN,
    checks: Checks = PASSED,
) -> RuleVerdict:
    old_ok, new_ok = (False, True) if expect == Expect.DENY else (True, False)
    if verdict != Verdict.FAIL:
        new_ok = old_ok
    return RuleVerdict(
        rule,
        workflow,
        verdict,
        "C1 to C3 passed",
        checks,
        TrafficFacts(rule, expect, old_ok, new_ok),
    )


def _reach(
    rule: str, success: Sequence[tuple[Flow, Trace]], failure: Sequence[tuple[Flow, Trace]]
) -> RuleReachability:
    return RuleReachability(
        rule,
        tuple(FlowTraces(flow, (trace,), 1) for flow, trace in success),
        tuple(FlowTraces(flow, (trace,), 1) for flow, trace in failure),
    )


def _sha256_tree(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


# ---------------------------------------------------------------- flows and paths


def test_start_location_with_and_without_an_interface() -> None:
    assert rc.start_location(_flow()) == "@enter(edge[GigabitEthernet0/1])"
    assert rc.start_location(dataclasses.replace(_flow(), ingress_interface=None)) == "edge"


def test_schema_flow_converts_the_batfish_flow() -> None:
    flow = rc.schema_flow(_flow())
    assert (str(flow.src_ip), str(flow.dst_ip), flow.protocol, flow.dst_port) == (
        "10.1.10.0",
        "10.1.200.10",
        "TCP",
        443,
    )
    assert flow.start_location == "@enter(edge[GigabitEthernet0/1])"


@pytest.mark.parametrize(
    "flow",
    [_flow(src="not-an-ip"), _flow(protocol="tcp"), _flow(port=70000)],
)
def test_schema_flow_refuses_values_the_format_cannot_hold(flow: Flow) -> None:
    with pytest.raises(RootCauseError, match="flow from Batfish"):
        rc.schema_flow(flow)


def test_failing_flow_for_a_deny_rule_uses_the_differential_row() -> None:
    row = DifferentialFlow(_flow(), (PERMIT_NEW,), 1, (PERMIT_OLD,), 1)
    empty = RuleReachability("R1", (), ())
    pair = rc.failing_flow(Expect.DENY, empty, empty, RuleDifferential("R1", (row,)))
    assert (pair.flow, pair.old, pair.new) == (_flow(), PERMIT_OLD, PERMIT_NEW)


def test_failing_flow_for_an_allow_rule_matches_reachability_rows() -> None:
    old = _reach("R2", [(WWW_FLOW, WWW_OLD)], [])
    new = _reach("R2", [(_flow(dst="198.51.100.10"), WWW_OLD)], [(WWW_FLOW, WWW_NEW)])
    pair = rc.failing_flow(Expect.ALLOW, old, new, None)
    assert (pair.flow, pair.old, pair.new) == (WWW_FLOW, WWW_OLD, WWW_NEW)


def test_failing_flow_ignores_flows_whose_outcome_did_not_turn_bad() -> None:
    # Same success in both snapshots, and a flow only in the new snapshot: nothing explains it.
    old = _reach("R2", [(WWW_FLOW, WWW_OLD)], [])
    new = _reach("R2", [(WWW_FLOW, WWW_OLD)], [(_flow(dst="198.51.100.11"), WWW_NEW)])
    with pytest.raises(RootCauseError, match="no flow has a trace in both snapshots"):
        rc.failing_flow(Expect.ALLOW, old, new, RuleDifferential("R2", ()))


def test_failing_flow_keeps_the_first_flow_in_the_fixed_order() -> None:
    low, high = _flow(src="10.1.10.0"), _flow(src="10.1.10.9")
    rows = [
        DifferentialFlow(high, (PERMIT_NEW,), 1, (PERMIT_OLD,), 1),
        DifferentialFlow(low, (PERMIT_NEW,), 1, (PERMIT_OLD,), 1),
    ]
    empty = RuleReachability("R1", (), ())
    pair = rc.failing_flow(Expect.DENY, empty, empty, RuleDifferential("R1", tuple(rows)))
    assert pair.flow == low


@settings(max_examples=60, deadline=None)
@given(st.permutations(range(4)), st.permutations(range(2)))
def test_failing_flow_does_not_depend_on_row_or_trace_order(
    rows: list[int], traces: list[int]
) -> None:
    flows = [_flow(src=f"10.1.10.{n}", port=440 + n) for n in range(4)]
    news = [PERMIT_NEW, Trace("ACCEPTED", PERMIT_NEW.hops)]
    differential = RuleDifferential(
        "R1",
        tuple(
            DifferentialFlow(flows[i], tuple(news[t] for t in traces), 2, (PERMIT_OLD,), 1)
            for i in rows
        ),
    )
    empty = RuleReachability("R1", (), ())
    pair = rc.failing_flow(Expect.DENY, empty, empty, differential)
    assert pair.flow == flows[0]
    assert pair.new.disposition == "ACCEPTED"


def test_hop_action_is_the_last_deciding_step() -> None:
    assert rc.hop_action(PERMIT_NEW.hops[0]) == "FORWARDED"
    assert rc.hop_action(PERMIT_NEW.hops[2]) == "DELIVERED_TO_SUBNET"
    assert rc.hop_action(PERMIT_OLD.hops[0]) == "DENIED"
    assert rc.hop_action(Hop("x", (_received(), SENT))) == "TRANSMITTED"


def test_hop_action_refuses_a_hop_without_steps() -> None:
    with pytest.raises(RootCauseError, match="has no step"):
        rc.hop_action(Hop("edge", ()))


def test_hop_filter_prefers_a_denying_filter() -> None:
    hop = Hop(
        "edge", (_filter("PERMITTED", "A"), _filter("DENIED", "B"), _filter("PERMITTED", "C"))
    )
    assert rc.hop_filter(hop) == "B"
    assert rc.hop_filter(Hop("edge", (_filter("PERMITTED", "A"), _filter("PERMITTED", "C")))) == "C"
    assert rc.hop_filter(ACC_HOP) is None


def test_trace_path_gives_one_hop_per_device() -> None:
    path = rc.trace_path(PERMIT_NEW)
    assert [(h.device, h.in_interface, h.action, h.filter) for h in path] == [
        ("edge", GI1, "FORWARDED", "GUEST_IN"),
        ("core", None, "FORWARDED", None),
        ("dc", None, "DELIVERED_TO_SUBNET", None),
    ]


@pytest.mark.parametrize(
    ("trace", "message"),
    [
        (Trace("DENIED_IN", ()), "0 hops"),
        (Trace("LOOP", tuple(ACC_HOP for _ in range(65))), "65 hops"),
        (Trace("DENIED_IN", (Hop("Edge!", (_received(),)),)), "trace hop"),
        (Trace("DENIED_IN", (Hop("edge", (_received("Gi0/1"),)),)), "trace hop"),
    ],
)
def test_trace_path_refuses_what_the_format_cannot_hold(trace: Trace, message: str) -> None:
    with pytest.raises(RootCauseError, match=message):
        rc.trace_path(trace)


# ---------------------------------------------------------------- responsible ACL line


def test_acl_fail_permit_names_the_added_line_and_removes_it() -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    lookup = _exp8_lookup("permit")
    finding = rc.find_acl_line(Expect.DENY, pair, _pair_configs("permit"), lookup)
    line = finding.responsible
    assert line is not None
    assert (line.kind, line.change, line.device, line.file) == (
        ResponsibleKind.ACL_LINE,
        LineChange.ADDED,
        "edge",
        EDGE_FILE,
    )
    assert (line.block, line.old_line, line.new_line, line.text) == (
        "ip access-list extended GUEST_IN",
        None,
        37,
        PERMIT_5,
    )
    assert finding.fix_action == FixAction.REMOVE_LINE
    assert finding.edits == (LineEdit(EDGE_FILE, 37, EditAction.REMOVE, expected=f" {PERMIT_5}"),)
    assert lookup.calls == [
        ("old", "edge", "GUEST_IN", "@enter(edge[GigabitEthernet0/1])"),
        ("new", "edge", "GUEST_IN", "@enter(edge[GigabitEthernet0/1])"),
    ]


def test_acl_fail_deny_www_names_the_added_deny() -> None:
    pair = rc.FlowPair(WWW_FLOW, WWW_OLD, WWW_NEW)
    finding = rc.find_acl_line(
        Expect.ALLOW, pair, _pair_configs("deny_www"), _exp8_lookup("deny_www")
    )
    assert finding.responsible is not None
    assert (finding.responsible.change, finding.responsible.text) == (LineChange.ADDED, DENY_15_WWW)
    assert finding.fix_action == FixAction.REMOVE_LINE


def _acl_config(name: str, *entries: str) -> ParsedConfig:
    body = "".join(f" {entry}\n" for entry in entries)
    return parse_config(f"hostname edge\n!\nip access-list extended GUEST_IN\n{body}!\nend\n", name)


def _acl_lookup(old: str | None, new: str | None, file: str | None = EDGE_FILE) -> Lookup:
    return Lookup(
        {
            "old": None if old is None else FilterMatch("DENY", old, file),
            "new": None if new is None else FilterMatch("PERMIT", new, file),
        }
    )


def test_acl_line_changed_in_place_is_restored() -> None:
    old = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any", "20 permit ip any any")}
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "10 permit ip any any", "20 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY, pair, (old, new), _acl_lookup("10 deny ip any any", "10 permit ip any any")
    )
    assert finding.responsible is not None
    assert (finding.responsible.change, finding.responsible.old_line) == (LineChange.CHANGED, 4)
    assert finding.fix_action == FixAction.RESTORE_LINE
    assert finding.edits == (
        LineEdit(EDGE_FILE, 4, EditAction.REPLACE, " 10 deny ip any any", " 10 permit ip any any"),
    )


def test_acl_line_removed_is_put_back_before_its_successor() -> None:
    old = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any", "20 permit ip any any")}
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "20 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY, pair, (old, new), _acl_lookup("10 deny ip any any", "20 permit ip any any")
    )
    assert finding.responsible is not None
    assert finding.responsible.change == LineChange.REMOVED
    assert (finding.responsible.old_line, finding.responsible.new_line) == (4, None)
    assert finding.edits == (
        LineEdit(EDGE_FILE, 4, EditAction.INSERT_BEFORE, " 10 deny ip any any"),
    )


def test_acl_line_removed_at_the_end_goes_after_the_last_entry() -> None:
    old = {EDGE_FILE: _acl_config(EDGE_FILE, "5 permit ip any any", "10 deny ip any any")}
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "5 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY, pair, (old, new), _acl_lookup("10 deny ip any any", None)
    )
    assert finding.edits == (
        LineEdit(EDGE_FILE, 5, EditAction.INSERT_BEFORE, " 10 deny ip any any"),
    )


def test_acl_removed_with_its_block_gives_the_line_but_no_fix() -> None:
    old = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any")}
    new = {EDGE_FILE: parse_config("hostname edge\n!\nend\n", EDGE_FILE)}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY, pair, (old, new), _acl_lookup("10 deny ip any any", None)
    )
    assert finding.responsible is not None
    assert finding.responsible.change == LineChange.REMOVED
    assert (finding.fix_action, finding.edits) == (None, ())


def test_acl_lines_that_did_not_change_give_not_found() -> None:
    config = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any", "20 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY,
        pair,
        (config, config),
        _acl_lookup("10 deny ip any any", "20 permit ip any any"),
    )
    assert finding.responsible is None
    assert finding.not_found_reason is not None
    assert "matches lines that did not change" in finding.not_found_reason
    assert "elsewhere" in finding.not_found_reason


def test_acl_without_any_testfilters_row_gives_not_found() -> None:
    config = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(Expect.DENY, pair, (config, config), Lookup({}))
    assert finding.not_found_reason is not None
    assert "old: no line, new: no line" in finding.not_found_reason


@pytest.mark.parametrize(
    ("lookup", "message"),
    [
        (_acl_lookup("99 deny ip any any", None), "is not in ACL GUEST_IN of configs/edge.cfg"),
        (_acl_lookup("10 deny ip any any", None, "configs/core.cfg"), "names file"),
    ],
)
def test_acl_line_that_cannot_be_mapped_gives_not_found(lookup: Lookup, message: str) -> None:
    config = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(Expect.DENY, pair, (config, config), lookup)
    assert finding.responsible is None
    assert finding.not_found_reason is not None
    assert message in finding.not_found_reason


def test_acl_line_listed_twice_gives_not_found() -> None:
    config = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any", "10 deny ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(
        Expect.DENY, pair, (config, config), _acl_lookup("10 deny ip any any", None)
    )
    assert finding.not_found_reason is not None
    assert "is more than once" in finding.not_found_reason


def test_acl_trace_without_a_denying_filter_gives_not_found() -> None:
    pair = rc.FlowPair(_flow(), Trace("DENIED_IN", (Hop("edge", (_received(),)),)), PERMIT_NEW)
    finding = rc.find_acl_line(Expect.DENY, pair, _pair_configs("permit"), Lookup({}))
    assert finding.not_found_reason == "the blocked trace names no ACL that denied the flow"


def test_acl_on_a_device_without_a_config_file_gives_not_found() -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    finding = rc.find_acl_line(Expect.DENY, pair, ({}, {}), Lookup({}))
    assert finding.not_found_reason == "no single config file of device 'edge'"


def test_acl_filter_without_an_interface_asks_without_a_start() -> None:
    step = Step("Filter", "DENIED", filter="GUEST_IN", filter_type="EGRESS_FILTER")
    pair = rc.FlowPair(_flow(), Trace("DENIED_OUT", (Hop("edge", (step,)),)), PERMIT_NEW)
    lookup = Lookup({})
    rc.find_acl_line(Expect.DENY, pair, _pair_configs("permit"), lookup)
    assert lookup.calls[0][3] is None


# ---------------------------------------------------------------- responsible route


def test_route_fail_route_null_names_the_changed_route_and_restores_it() -> None:
    pair = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, NULL_NEW)
    finding = rc.find_route_line(pair, _pair_configs("route_null"))
    line = finding.responsible
    assert line is not None
    assert (line.kind, line.change, line.device, line.file, line.block) == (
        ResponsibleKind.ROUTE,
        LineChange.CHANGED,
        "core",
        CORE_FILE,
        "ip route 10.1.200.0 255.255.255.0 Null0",
    )
    assert (line.old_line, line.new_line, line.text) == (
        38,
        38,
        "ip route 10.1.200.0 255.255.255.0 Null0",
    )
    assert finding.fix_action == FixAction.RESTORE_ROUTE
    assert finding.fix_lines == ("ip route 10.1.200.0 255.255.255.0 10.1.255.6",)
    assert finding.edits == (
        LineEdit(
            CORE_FILE,
            38,
            EditAction.REPLACE,
            "ip route 10.1.200.0 255.255.255.0 10.1.255.6",
            "ip route 10.1.200.0 255.255.255.0 Null0",
        ),
    )


def test_route_fail_route_removed_names_the_removed_route_and_puts_it_back() -> None:
    pair = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, REMOVED_NEW)
    finding = rc.find_route_line(pair, _pair_configs("route_removed"))
    line = finding.responsible
    assert line is not None
    assert (line.change, line.old_line, line.new_line, line.text) == (
        LineChange.REMOVED,
        38,
        None,
        "ip route 10.1.200.0 255.255.255.0 10.1.255.6",
    )
    assert finding.edits == (
        LineEdit(
            CORE_FILE, 38, EditAction.INSERT_BEFORE, "ip route 10.1.200.0 255.255.255.0 10.1.255.6"
        ),
    )


def _route_config(*routes: str) -> ParsedConfig:
    return parse_config("hostname core\n" + "".join(f"{r}\n" for r in routes) + "end\n", CORE_FILE)


def _route_pair(old: Route | None, new: Route | None) -> rc.FlowPair:
    def hop(route: Route | None) -> Hop:
        routes = () if route is None else (route,)
        return Hop("core", (_received(None), Step("Routing", "FORWARDED", routes=routes)))

    return rc.FlowPair(
        ROUTE_FLOW, Trace("DELIVERED_TO_SUBNET", (hop(old),)), Trace("NO_ROUTE", (hop(new),))
    )


def test_route_added_is_removed() -> None:
    old = {CORE_FILE: _route_config("ip route 0.0.0.0 0.0.0.0 10.1.255.1")}
    new = {
        CORE_FILE: _route_config(
            "ip route 0.0.0.0 0.0.0.0 10.1.255.1", "ip route 10.1.200.0 255.255.255.0 Null0 250"
        )
    }
    pair = _route_pair(
        Route("static", "0.0.0.0/0", "ip 10.1.255.1"), Route("static", "10.1.200.0/24", "discard")
    )
    finding = rc.find_route_line(pair, (old, new))
    assert finding.responsible is not None
    assert (finding.responsible.change, finding.responsible.new_line) == (LineChange.ADDED, 3)
    assert finding.fix_action == FixAction.REMOVE_LINE


def test_route_removed_goes_back_before_the_next_surviving_line() -> None:
    old = {CORE_FILE: _route_config("ip route 10.1.200.0 255.255.255.0 10.1.255.6")}
    new = {CORE_FILE: _route_config()}
    pair = _route_pair(Route("static", "10.1.200.0/24", "ip 10.1.255.6"), None)
    finding = rc.find_route_line(pair, (old, new))
    assert finding.edits == (
        LineEdit(
            CORE_FILE, 2, EditAction.INSERT_BEFORE, "ip route 10.1.200.0 255.255.255.0 10.1.255.6"
        ),
    )


def test_route_removed_with_no_surviving_successor_gives_the_line_without_a_fix() -> None:
    route = "ip route 10.1.200.0 255.255.255.0 10.1.255.6"
    old = {CORE_FILE: parse_config(f"hostname core\n{route}\n", CORE_FILE)}
    new = {CORE_FILE: parse_config("hostname core\n", CORE_FILE)}
    pair = _route_pair(Route("static", "10.1.200.0/24", "ip 10.1.255.6"), None)
    finding = rc.find_route_line(pair, (old, new))
    assert finding.responsible is not None
    assert finding.responsible.change == LineChange.REMOVED
    assert finding.fix_action is None


def test_route_by_interface_next_hop_is_found() -> None:
    old = {CORE_FILE: _route_config(f"ip route 10.1.200.0 255.255.255.0 {GI1}")}
    new = {CORE_FILE: _route_config()}
    pair = _route_pair(Route("static", "10.1.200.0/24", f"interface {GI1}"), None)
    finding = rc.find_route_line(pair, (old, new))
    assert finding.responsible is not None


@pytest.mark.parametrize(
    "route",
    [
        Route("ospf", "10.1.200.0/24", "ip 10.1.255.6"),
        Route("static", "not-a-prefix", "ip 10.1.255.6"),
        Route("static", "10.1.200.0/24", "vrf other"),
        Route("static", "10.1.200.0/24", "ip"),
    ],
)
def test_routes_without_a_single_static_line_give_not_found(route: Route) -> None:
    config = {
        CORE_FILE: _route_config(
            "ip route 10.1.200.0 255.255.255.0 10.1.255.6", "ip route bad mask 10.1.255.6"
        )
    }
    finding = rc.find_route_line(_route_pair(route, None), (config, config))
    assert finding.responsible is None
    assert finding.not_found_reason is not None
    assert "no single static ip route line" in finding.not_found_reason


def test_route_divergence_needs_a_routing_difference_on_a_shared_hop() -> None:
    same = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, ROUTE_OLD)
    assert rc.find_route_line(same, _pair_configs("route_null")).not_found_reason == (
        "the old and new paths use the same routes on every shared hop"
    )
    parted = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, Trace("NO_ROUTE", (Hop("dc", (_received(),)),)))
    assert rc.find_route_line(parted, _pair_configs("route_null")).responsible is None


def test_route_with_several_routes_or_no_file_gives_not_found() -> None:
    two = Step(
        "Routing",
        "FORWARDED",
        routes=(
            Route("static", "10.1.200.0/24", "ip 1.1.1.1"),
            Route("static", "10.1.200.0/24", "ip 2.2.2.2"),
        ),
    )
    old = Trace("DELIVERED_TO_SUBNET", (ACC_HOP, Hop("core", (two,))))
    pair = rc.FlowPair(ROUTE_FLOW, old, NULL_NEW)
    assert "several routes" in str(
        rc.find_route_line(pair, _pair_configs("route_null")).not_found_reason
    )
    pair = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, NULL_NEW)
    assert rc.find_route_line(pair, ({}, {})).not_found_reason == (
        "no single config file of device 'core'"
    )


def test_responsible_line_that_does_not_fit_the_format_raises() -> None:
    line = ConfigLine(10_000_001, "ip route 10.1.200.0 255.255.255.0 10.1.255.6", "\n")
    block = Block(line.text, BlockKind.ROUTING, (line,))
    config = ParsedConfig(CORE_FILE, (line,), (block,), (0,))
    pair = _route_pair(Route("static", "10.1.200.0/24", "ip 10.1.255.6"), None)
    with pytest.raises(RootCauseError, match="responsible line does not fit"):
        rc.find_route_line(pair, ({CORE_FILE: config}, {CORE_FILE: _route_config()}))


# ---------------------------------------------------------------- fix verification


def _verdicts(**letters: str) -> tuple[RuleVerdict, ...]:
    out = []
    for rule in RULE_IDS:
        letter = letters.get(str(rule), "P")
        verdict = {"P": Verdict.PASS, "F": Verdict.FAIL, "U": Verdict.UNKNOWN}[letter]
        expect = Expect.DENY if rule in {RuleId.R1, RuleId.R5} else Expect.ALLOW
        checks = PASSED
        if verdict == Verdict.UNKNOWN:
            checks = Checks(C1=CheckStatus.FAIL, C2=CheckStatus.SKIPPED, C3=CheckStatus.SKIPPED)
        out.append(_verdict(rule, expect, verdict, checks=checks))
    return tuple(out)


NEW_R1_FAIL = {v.rule: v.verdict for v in _verdicts(R1="F")}


def test_fix_status_verified_when_the_rule_passes_and_nothing_breaks() -> None:
    status, note = rc.fix_status(RuleId.R1, _verdicts(), NEW_R1_FAIL)
    assert status == FixStatus.VERIFIED
    assert "R1 passes" in note


def test_fix_status_not_verified_when_the_rule_still_fails_or_is_unknown() -> None:
    status, note = rc.fix_status(RuleId.R1, _verdicts(R1="F"), NEW_R1_FAIL)
    assert (status, note) == (FixStatus.NOT_VERIFIED, "on the patched copy R1 is FAIL, not PASS")
    status, note = rc.fix_status(RuleId.R1, _verdicts(R1="U"), NEW_R1_FAIL)
    assert note.startswith("on the patched copy R1 is UNKNOWN, not PASS: C1 to C3 passed")


def test_fix_status_not_verified_when_the_fix_breaks_another_rule() -> None:
    status, note = rc.fix_status(RuleId.R1, _verdicts(R2="F", R4="F"), NEW_R1_FAIL)
    assert status == FixStatus.NOT_VERIFIED
    assert note == "the fix breaks R2, R4: PASS on the new snapshot, FAIL on the patched copy"


def test_fix_status_not_verified_when_a_verdict_is_missing() -> None:
    status, note = rc.fix_status(RuleId.R1, _verdicts()[1:], NEW_R1_FAIL)
    assert (status, note) == (FixStatus.NOT_VERIFIED, "the patched copy gave no verdict for R1")


def _verifier(judge: rc.Judge, work: Path, folder: Path, limit: float = 5.0) -> rc.FixVerifier:
    return rc.FixVerifier(folder, work, judge, NEW_R1_FAIL, limit)


PERMIT_FIX = (LineEdit(EDGE_FILE, 37, EditAction.REMOVE, expected=f" {PERMIT_5}"),)


def test_verifier_judges_a_patched_copy_and_leaves_the_input_unchanged(tmp_path: Path) -> None:
    folder = FIXTURES / "permit"
    before = _sha256_tree(folder)
    seen: list[str] = []

    def judge(copy: Path) -> tuple[RuleVerdict, ...]:
        assert copy.is_relative_to(tmp_path)
        seen.append((copy / EDGE_FILE).read_text(encoding="utf-8"))
        return _verdicts()

    status, _ = _verifier(judge, tmp_path, folder).verify(RuleId.R1, PERMIT_FIX)
    assert status == FixStatus.VERIFIED
    assert PERMIT_5 not in seen[0]
    assert DENY_10 in seen[0]
    assert _sha256_tree(folder) == before
    assert list(tmp_path.iterdir()) == []


def test_verifier_times_out_without_changing_anything(tmp_path: Path) -> None:
    release = threading.Event()

    def slow(copy: Path) -> tuple[RuleVerdict, ...]:
        release.wait(5)
        return _verdicts()

    try:
        status, note = _verifier(slow, tmp_path, FIXTURES / "permit", 0.01).verify(
            RuleId.R1, PERMIT_FIX
        )
    finally:
        release.set()
    assert (status, note) == (FixStatus.NOT_VERIFIED, "timed out after 0.01 s")


def test_verifier_reports_a_batfish_failure_as_not_verified(tmp_path: Path) -> None:
    def broken(copy: Path) -> tuple[RuleVerdict, ...]:
        raise BatfishServiceError("Batfish at 127.0.0.1:9996 failed")

    status, note = _verifier(broken, tmp_path, FIXTURES / "permit").verify(RuleId.R1, PERMIT_FIX)
    assert status == FixStatus.NOT_VERIFIED
    assert note == "the patched copy could not be checked: Batfish at 127.0.0.1:9996 failed"


def test_verifier_reports_a_stale_edit_as_not_verified(tmp_path: Path) -> None:
    stale = (LineEdit(EDGE_FILE, 37, EditAction.REMOVE, expected="something else"),)
    status, note = _verifier(lambda _: _verdicts(), tmp_path, FIXTURES / "permit").verify(
        RuleId.R1, stale
    )
    assert status == FixStatus.NOT_VERIFIED
    assert note.startswith("the patched copy could not be checked: ")


def test_verifier_timeout_logs_the_abandoned_worker_with_case_and_rule(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    copies: list[Path] = []

    def slow(copy: Path) -> tuple[RuleVerdict, ...]:
        copies.append(copy)
        started.set()
        release.wait(5)
        try:
            # The patched copy is gone once verify() returned: a late read fails.
            (copy / EDGE_FILE).read_text(encoding="utf-8")
        finally:
            finished.set()
        return _verdicts()

    verifier = rc.FixVerifier(
        FIXTURES / "permit", tmp_path, slow, NEW_R1_FAIL, 0.5, case_id="lab-case7"
    )
    caplog.set_level("DEBUG", logger="changetwin.root_cause")
    try:
        status, note = verifier.verify(RuleId.R1, PERMIT_FIX)
        assert started.is_set()
        assert (status, note) == (FixStatus.NOT_VERIFIED, "timed out after 0.5 s")
        assert not copies[0].exists(), "the copy is deleted before verify returns"
        assert list(tmp_path.iterdir()) == []
    finally:
        release.set()
    assert finished.wait(5)
    for thread in threading.enumerate():
        if thread.name.startswith("fix-verify"):
            thread.join(5)
    timeouts = [
        r for r in caplog.records if r.levelname == "WARNING" and "timed out" in r.getMessage()
    ]
    assert [r.getMessage() for r in timeouts] == [
        "case lab-case7 rule R1: fix verification timed out after 0.5 s; the worker thread is "
        "abandoned and its result will be discarded"
    ]
    late = [
        r for r in caplog.records if "abandoned fix check ended with an error" in r.getMessage()
    ]
    assert len(late) == 1
    assert late[0].levelname == "WARNING"
    assert late[0].getMessage().startswith("case lab-case7 rule R1: ")


def _done(result: object = None, error: BaseException | None = None) -> Future[Any]:
    future: Future[Any] = Future()
    if error is not None:
        future.set_exception(error)
    else:
        future.set_result(result)
    return future


def test_abandoned_outcome_is_logged_for_every_ending(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG", logger="changetwin.root_cause")
    cancelled: Future[Any] = Future()
    assert cancelled.cancel()
    rc.log_abandoned_outcome("c1", RuleId.R2, cancelled)
    rc.log_abandoned_outcome("c1", RuleId.R2, _done(_verdicts()))
    rc.log_abandoned_outcome("c1", RuleId.R2, _done(error=OSError("snapshot folder is gone")))
    mine = [r for r in caplog.records if r.name == "changetwin.root_cause"]
    assert [(r.levelname, r.getMessage()) for r in mine] == [
        ("DEBUG", "case c1 rule R2: the abandoned fix check never started"),
        ("DEBUG", "case c1 rule R2: the abandoned fix check ended (result discarded)"),
        (
            "WARNING",
            "case c1 rule R2: the abandoned fix check ended with an error (result discarded): "
            "snapshot folder is gone",
        ),
    ]


def test_verifier_does_not_swallow_an_unexpected_judge_error(tmp_path: Path) -> None:
    def buggy(copy: Path) -> tuple[RuleVerdict, ...]:
        raise ValueError("a bug in the judge")

    with pytest.raises(ValueError, match="a bug in the judge"):
        _verifier(buggy, tmp_path, FIXTURES / "permit").verify(RuleId.R1, PERMIT_FIX)
    assert list(tmp_path.iterdir()) == []


def test_verifier_failure_log_names_the_case(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(copy: Path) -> tuple[RuleVerdict, ...]:
        raise BatfishServiceError("Batfish failed")

    verifier = rc.FixVerifier(FIXTURES / "permit", tmp_path, broken, NEW_R1_FAIL, case_id="c9")
    with caplog.at_level("WARNING", logger="changetwin.root_cause"):
        verifier.verify(RuleId.R1, PERMIT_FIX)
    assert [
        r.getMessage()
        for r in caplog.records
        if r.name == "changetwin.root_cause" and r.levelname == "WARNING"
    ] == ["case c9 rule R1: fix verification failed: Batfish failed"]


# ---------------------------------------------------------------- the root cause


def test_root_cause_for_the_acl_fixture_is_complete_and_verified(tmp_path: Path) -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    verifier = _verifier(lambda _: _verdicts(), tmp_path, FIXTURES / "permit")
    cause = rc.build_root_cause(
        _verdict(), pair, _pair_configs("permit"), _exp8_lookup("permit"), verifier
    )
    assert RootCause.model_validate(cause.model_dump()) == cause
    assert (cause.old_disposition, cause.new_disposition) == ("DENIED_IN", "DELIVERED_TO_SUBNET")
    assert [h.device for h in cause.new_path] == ["edge", "core", "dc"]
    assert cause.responsible is not None
    assert cause.responsible.text == PERMIT_5
    assert cause.fix is not None
    assert (cause.fix.action, cause.fix.status) == (FixAction.REMOVE_LINE, FixStatus.VERIFIED)
    assert cause.not_found_reason is None


def test_root_cause_for_the_route_fixture_without_a_verifier_is_not_verified() -> None:
    verdict = _verdict(RuleId.R4, Expect.ALLOW)
    pair = rc.FlowPair(ROUTE_FLOW, ROUTE_OLD, NULL_NEW)
    cause = rc.build_root_cause(verdict, pair, _pair_configs("route_null"), Lookup({}), None)
    assert cause.fix is not None
    assert (cause.fix.status, cause.fix.status_reason) == (
        FixStatus.NOT_VERIFIED,
        "verification was not run",
    )
    assert cause.new_disposition == "NULL_ROUTED"


def test_root_cause_with_a_fix_that_breaks_another_rule_is_not_verified(tmp_path: Path) -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    verifier = _verifier(lambda _: _verdicts(R2="F"), tmp_path, FIXTURES / "permit")
    cause = rc.build_root_cause(
        _verdict(), pair, _pair_configs("permit"), _exp8_lookup("permit"), verifier
    )
    assert cause.fix is not None
    assert cause.fix.status == FixStatus.NOT_VERIFIED
    assert cause.fix.status_reason is not None
    assert cause.fix.status_reason.startswith("the fix breaks R2")


def test_root_cause_not_found_is_recorded_without_a_fix() -> None:
    config = _configs(T1)
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    cause = rc.build_root_cause(_verdict(), pair, (config, config), Lookup({}), None)
    assert cause.responsible is None
    assert cause.fix is None
    assert cause.not_found_reason is not None


@pytest.mark.parametrize(
    "verdict",
    [
        _verdict(verdict=Verdict.PASS),
        _verdict(workflow=Workflow.BATFISH_ONLY),
        _verdict(checks=Checks(C1=CheckStatus.PASS, C2=CheckStatus.PASS, C3=CheckStatus.FAIL)),
    ],
)
def test_root_cause_is_built_only_for_a_gated_changetwin_fail(verdict: RuleVerdict) -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    with pytest.raises(RootCauseError, match="only for a changetwin FAIL whose gate passed"):
        rc.build_root_cause(verdict, pair, _pair_configs("permit"), Lookup({}), None)


def test_root_cause_refuses_an_unknown_disposition() -> None:
    pair = rc.FlowPair(_flow(), PERMIT_OLD, Trace("TELEPORTED", PERMIT_NEW.hops))
    with pytest.raises(RootCauseError, match="unknown Batfish disposition"):
        rc.build_root_cause(_verdict(), pair, _pair_configs("permit"), _exp8_lookup("permit"), None)


# ---------------------------------------------------------------- unintended impact


@cache
def _t1() -> tuple[object, object]:
    network = load_network(T1, base=ROOT / "networks")
    return network.inventory, network.rules


def _row(flow: Flow, old: str, new: str) -> DifferentialFlow:
    return DifferentialFlow(flow, (Trace(new, (ACC_HOP,)),), 1, (Trace(old, (ACC_HOP,)),), 1)


def _impact(answers: Sequence[RuleDifferential], gate: str | None = None) -> rc.Impact:
    inventory, rules = _t1()
    return rc.impact_report(answers, inventory, rules, gate)  # type: ignore[arg-type]


def test_impact_of_printer_dns_deny_is_a_side_effect() -> None:
    # exp9: printer->dns newly_blocked 10.1.30.0->10.1.201.0 UDP/53, new DENIED_IN, old EXITS.
    flow = _flow(
        node="edge",
        src="10.1.30.0",
        dst="10.1.201.0",
        port=53,
        protocol="UDP",
    )
    flow = dataclasses.replace(flow, ingress_interface="GigabitEthernet0/3")
    impact = _impact([RuleDifferential("printer", (_row(flow, "EXITS_NETWORK", "DENIED_IN"),))])
    assert (impact.status, impact.flows_found) == (ImpactStatus.COMPLETE, 1)
    item = impact.flows[0]
    assert (item.src_zone, item.dst_zone, item.direction, item.covered_by) == (
        "printer",
        "dns",
        ImpactDirection.NEWLY_BLOCKED,
        None,
    )
    assert (item.old_dispositions, item.new_dispositions) == (("EXITS_NETWORK",), ("DENIED_IN",))


def test_impact_of_permit_is_covered_by_r1() -> None:
    row = _row(_flow(), "DENIED_IN", "DELIVERED_TO_SUBNET")
    impact = _impact([RuleDifferential("guest", (row,))])
    assert (impact.flows[0].direction, impact.flows[0].covered_by) == (
        ImpactDirection.NEWLY_ALLOWED,
        RuleId.R1,
    )


def test_impact_covered_by_checks_zone_address_and_application() -> None:
    printer_staff = _row(
        _flow(src="10.1.30.0", dst="10.1.20.5", port=None, protocol="ICMP"),
        "DENIED_IN",
        "DELIVERED_TO_SUBNET",
    )
    staff_dns = _row(
        _flow(src="10.1.20.0", dst="10.1.201.53", port=53, protocol="TCP"),
        "EXITS_NETWORK",
        "DENIED_IN",
    )
    staff_web = _row(
        _flow(src="10.1.20.0", dst="10.1.201.53", port=80), "EXITS_NETWORK", "DENIED_IN"
    )
    impact = _impact(
        [
            RuleDifferential("printer", (printer_staff,)),
            RuleDifferential("staff", (staff_dns, staff_web)),
        ]
    )
    assert [f.covered_by for f in impact.flows] == [RuleId.R5, RuleId.R3, None]


def test_impact_lists_each_flow_once_and_skips_unchanged_success() -> None:
    row = _row(_flow(), "DENIED_IN", "DELIVERED_TO_SUBNET")
    same = _row(_flow(dst="10.1.200.11"), "DENIED_IN", "NO_ROUTE")
    impact = _impact([RuleDifferential("guest", (row, row, same))])
    assert impact.flows_found == 1
    assert [(g.src_zone, g.dst_zone, g.count) for g in impact.groups] == [("guest", "payroll", 1)]


def test_impact_is_capped_at_50_flows_and_counts_the_rest() -> None:
    rows = tuple(
        _row(_flow(src=f"10.1.10.{n}"), "DENIED_IN", "DELIVERED_TO_SUBNET")
        for n in range(IMPACT_ROWS)
    )
    impact = _impact([RuleDifferential("guest", rows)])
    assert (impact.status, impact.flows_found, len(impact.flows)) == (
        ImpactStatus.CAPPED,
        IMPACT_ROWS,
        50,
    )
    assert impact.groups[0].count == IMPACT_ROWS


def test_impact_with_a_failed_gate_is_incomplete_input() -> None:
    impact = _impact([], "C1: device file missing (new): core")
    assert (impact.status, impact.status_reason, impact.flows_found) == (
        ImpactStatus.INCOMPLETE_INPUT,
        "C1: device file missing (new): core",
        0,
    )


def test_impact_destination_outside_every_zone_has_no_zone() -> None:
    row = _row(_flow(dst="198.51.100.10", port=80), "EXITS_NETWORK", "DENIED_IN")
    assert _impact([RuleDifferential("guest", (row,))]).flows[0].dst_zone is None


def test_impact_refuses_an_unknown_zone_and_an_empty_trace_list() -> None:
    with pytest.raises(RootCauseError, match="is not a zone"):
        _impact([RuleDifferential("lobby", ())])
    empty = DifferentialFlow(_flow(), (), 0, (Trace("DENIED_IN", (ACC_HOP,)),), 1)
    with pytest.raises(RootCauseError, match="impact flow does not fit"):
        _impact(
            [
                RuleDifferential(
                    "guest",
                    (DifferentialFlow(_flow(), (Trace("ACCEPTED", (ACC_HOP,)),), 1, (), 0),),
                )
            ]
        )
    assert _impact([RuleDifferential("guest", (empty,))]).flows_found == 0


@pytest.mark.parametrize("status", [ImpactStatus.TIMED_OUT, ImpactStatus.ERROR])
def test_impact_unavailable_lists_nothing(status: ImpactStatus) -> None:
    impact = rc.impact_unavailable(status, "timed out after 120 s")
    assert (impact.status, impact.flows_found, impact.flows) == (status, 0, ())


def test_impact_unavailable_refuses_a_status_that_lists_flows() -> None:
    with pytest.raises(RootCauseError, match="needs timed_out or error"):
        rc.impact_unavailable(ImpactStatus.COMPLETE, "x")


# ---------------------------------------------------------------- property tests

_TEXT = st.text(min_size=0, max_size=300)


@settings(max_examples=80, deadline=None)
@given(_TEXT, _TEXT)
def test_every_not_found_reason_validates(old: str, new: str) -> None:
    config = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    lookup = Lookup(
        {"old": FilterMatch("DENY", old, None), "new": FilterMatch("PERMIT", new, None)}
    )
    finding = rc.find_acl_line(Expect.DENY, pair, (config, config), lookup)
    cause = rc.build_root_cause(_verdict(), pair, (config, config), lookup, None)
    assert cause.not_found_reason is None or REASON.validate_python(cause.not_found_reason)
    if finding.not_found_reason is not None:
        assert len(finding.not_found_reason) > 0


@settings(max_examples=80, deadline=None)
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=200))
def test_every_config_line_shown_in_a_result_validates(entry: str) -> None:
    line = entry.replace("\n", " ").replace("\r", " ")
    old = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any")}
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "10 deny ip any any", f"20 {line}")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    lookup = Lookup(
        {
            "old": FilterMatch("DENY", "10 deny ip any any", None),
            "new": FilterMatch("PERMIT", f"20 {line}", None),
        }
    )
    cause = rc.build_root_cause(_verdict(), pair, (old, new), lookup, None)
    if cause.responsible is not None:
        assert CONFIG_TEXT.validate_python(cause.responsible.text)
        assert not CONTROL.search(cause.responsible.text)
        assert cause.fix is not None
        for shown in cause.fix.lines:
            assert CONFIG_TEXT.validate_python(shown)
    else:
        assert REASON.validate_python(cause.not_found_reason)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(0, 255),
            st.sampled_from(["DENIED_IN", "NO_ROUTE", "DELIVERED_TO_SUBNET", "EXITS_NETWORK"]),
            st.sampled_from(["DENIED_IN", "LOOP", "ACCEPTED", "DELIVERED_TO_SUBNET"]),
        ),
        max_size=70,
    )
)
def test_impact_report_always_validates(rows: list[tuple[int, str, str]]) -> None:
    answers = [
        RuleDifferential(
            "guest",
            tuple(_row(_flow(src=f"10.1.10.{n}"), old, new) for n, old, new in rows),
        )
    ]
    impact = _impact(answers)
    assert rc.Impact.model_validate(impact.model_dump()) == impact
    assert impact.flows_found == sum(g.count for g in impact.groups)


# ---------------------------------------------------------------- demo cases (saved evidence)


@cache
def _demo(case: str) -> tuple[RuleVerdict, ...]:
    folder = CASES / "demo" / case
    inputs = load_case_inputs(folder, base=CASES)
    facts = load_evidence_facts(EVIDENCE / case)
    views = [
        SnapshotView(
            snapshot,
            facts.snapshot(snapshot.value),
            read_snapshot(folder / snapshot.value),
            dependency_sets(
                inputs.inventory(snapshot),
                inputs.rules,
                read_configs(folder / snapshot.value, base=CASES).texts,
            ),
        )
        for snapshot in SNAPSHOT_ORDER
    ]
    return decide(Workflow.CHANGETWIN, inputs.rules, facts, evaluate_gate(RULE_IDS, views))


@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_cases_have_no_changetwin_fail_so_no_root_cause(case: str) -> None:
    # Recorded on the saved evidence: cases 1-4 are UNKNOWN by the gate and case 5 passes or is
    # UNKNOWN (R5, C3), so no demo rule gets a root cause; the pilot FAILs come in Phase 3.
    verdicts = _demo(case)
    assert all(v.verdict != Verdict.FAIL for v in verdicts)
    for verdict in verdicts:
        pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
        with pytest.raises(RootCauseError, match="only for a changetwin FAIL"):
            rc.build_root_cause(verdict, pair, ({}, {}), Lookup({}), None)


def test_demo_case_1_failing_flow_comes_from_the_saved_traces() -> None:
    # Batfish-only FAILs R4 in case 1 (INSUFFICIENT_INFO, C1): the flow chooser still reads the
    # saved traces in a fixed order, but the gate refuses the root cause (finding 3).
    facts = load_evidence_facts(EVIDENCE / "case1")
    pair = rc.failing_flow(
        Expect.ALLOW, facts.old.rule("R4"), facts.new.rule("R4"), facts.rule_differential("R4")
    )
    assert pair.new.disposition == "INSUFFICIENT_INFO"
    assert _demo("case1")[3].verdict == Verdict.UNKNOWN


def test_acl_only_in_the_new_snapshot_is_an_added_line() -> None:
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "5 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    lookup = _acl_lookup(None, "5 permit ip any any")
    finding = rc.find_acl_line(Expect.DENY, pair, ({}, new), lookup)
    assert finding.responsible is not None
    assert finding.responsible.change == LineChange.ADDED


def test_removed_acl_line_skips_successors_that_were_removed_too() -> None:
    old = {
        EDGE_FILE: _acl_config(
            EDGE_FILE, "10 deny ip any any", "15 deny tcp any any", "20 permit ip any any"
        )
    }
    new = {EDGE_FILE: _acl_config(EDGE_FILE, "20 permit ip any any")}
    pair = rc.FlowPair(_flow(), PERMIT_OLD, PERMIT_NEW)
    lookup = _acl_lookup("10 deny ip any any", "20 permit ip any any")
    finding = rc.find_acl_line(Expect.DENY, pair, (old, new), lookup)
    assert finding.edits == (
        LineEdit(EDGE_FILE, 4, EditAction.INSERT_BEFORE, " 10 deny ip any any"),
    )


def test_route_line_with_a_bad_prefix_is_not_a_match() -> None:
    config = {CORE_FILE: _route_config("ip route bad mask 10.1.255.6")}
    pair = _route_pair(Route("static", "10.1.200.0/24", "ip 10.1.255.6"), None)
    assert rc.find_route_line(pair, (config, config)).responsible is None


def test_route_file_only_in_the_new_snapshot() -> None:
    new = {CORE_FILE: _route_config("ip route 10.1.200.0 255.255.255.0 Null0")}
    pair = _route_pair(None, Route("static", "10.1.200.0/24", "discard"))
    finding = rc.find_route_line(pair, ({}, new))
    assert finding.responsible is not None
    assert finding.responsible.change == LineChange.ADDED
