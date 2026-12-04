"""Integration test: the local Batfish parses lab network T3 cleanly, sees the inventory's links,
and routes one sample flow per rule the way the T3 design says (PROJECT_SPEC section 2).

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996). Run with
``nox -s integration``. The assertions compare Batfish's answers as returned; nothing is edited.
These traceroutes are sanity checks of the design only; the rule verdicts themselves are the
baseline check (Phase 1 task 4).
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from changetwin.schema import RuleId, load_inventory, load_rules
from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    EXIT_OK,
    PASSED,
    fetch_parse_status,
    judge_parse_status,
    main,
    temporary_network,
    validate_snapshot_dir,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
T3_DIR = REPO_ROOT / "networks" / "T3"
DEVICES = ("hq-edge", "hq-core", "hq-dc", "hq-mgmt", "wan-hq", "wan-br", "br-core", "br-acc")
EXPECTED_FILES = sorted(f"configs/{device}.cfg" for device in DEVICES)
NETWORK_PREFIX = "changetwin-t3"
WAN_HQ = ("wan-hq", "GigabitEthernet0/1")
WAN_BR = ("wan-br", "GigabitEthernet0/1")
DEFAULT_ROUTE = "0.0.0.0/0"
DEFAULT_ORIGINATE = " default-information originate"

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class SampleFlow:
    """One sample flow for a rule: where it enters and what it carries."""

    start: str
    src_ip: str
    apps: tuple[str, ...]


# One host inside each source zone (gateway is .1). An empty ``apps`` means any traffic.
SAMPLE_FLOWS = {
    RuleId.R1: SampleFlow("br-acc[GigabitEthernet0/1]", "10.3.10.10", ("https",)),
    RuleId.R2: SampleFlow("br-acc[GigabitEthernet0/1]", "10.3.10.10", ("http", "https")),
    RuleId.R3: SampleFlow("br-acc[GigabitEthernet0/2]", "10.3.20.10", ("dns",)),
    RuleId.R4: SampleFlow("br-acc[GigabitEthernet0/2]", "10.3.20.10", ("https",)),
    RuleId.R5: SampleFlow("br-acc[GigabitEthernet0/3]", "10.3.30.10", ()),
    RuleId.R6: SampleFlow("hq-mgmt[GigabitEthernet0/1]", "10.3.99.10", ("ssh",)),
}
BRANCH_TO_HQ_PATH = ["br-acc", "br-core", "wan-br", "wan-hq", "hq-core", "hq-dc"]


@pytest.fixture(scope="module")
def session() -> Iterator[Any]:
    """A pybatfish session with the T3 snapshot loaded in a per-run network.

    The network is named ``changetwin-t3-<12 hex>`` and is deleted when the module ends,
    also on failure, so runs sharing one Batfish cannot overwrite each other (issue #49).
    """
    from pybatfish.client.session import Session  # noqa: PLC0415

    bf = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(bf, NETWORK_PREFIX):
        bf.init_snapshot(str(validate_snapshot_dir(T3_DIR, REPO_ROOT)), name="t3", overwrite=True)
        yield bf


def _traces(
    bf: Any, rule: RuleId, dst_ip: str, *, ignore_filters: bool = False, snapshot: str = "t3"
) -> list[Any]:
    """Run one traceroute for a rule's sample flow and return every trace of its single flow."""
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    flow = SAMPLE_FLOWS[rule]
    headers = HeaderConstraints(
        srcIps=flow.src_ip, dstIps=dst_ip, applications=list(flow.apps) or None
    )
    frame = (
        bf.q.traceroute(
            startLocation=f"@enter({flow.start})", headers=headers, ignoreFilters=ignore_filters
        )
        .answer(snapshot=snapshot)
        .frame()
    )
    assert len(frame) == 1
    return list(frame.iloc[0].Traces)


def _nodes(trace: Any) -> list[str]:
    return [hop.node for hop in trace.hops]


def _denying_filters(trace: Any) -> list[str]:
    """The names of the filters that denied the flow in this trace."""
    return [
        str(step.detail.filter)
        for hop in trace.hops
        for step in hop.steps
        if step.action == "DENIED"
    ]


def _crosses_wan(trace: Any) -> bool:
    """True when the trace leaves one WAN router on the WAN interface and enters the other on it."""
    ends = {WAN_HQ, WAN_BR}
    for here, there in zip(trace.hops, trace.hops[1:], strict=False):
        out = [s.detail.outputInterface for s in here.steps if s.action == "TRANSMITTED"]
        into = [s.detail.inputInterface for s in there.steps if s.action == "RECEIVED"]
        if (
            out
            and into
            and (here.node, out[0]) in ends
            and (there.node, into[0]) in ends
            and here.node != there.node
        ):
            return True
    return False


def _rule_dst(rule: RuleId) -> str:
    """The rule's first destination; for a subnet (R5), host .10 inside it."""
    target = load_rules(T3_DIR / "rules.yaml").by_id(rule).dst_ips[0]
    if isinstance(target, IPv4Network):
        return str(target.network_address + 10)
    return str(target)


# ---------------------------------------------------------------- parsing and topology


def test_every_t3_file_passed() -> None:
    rows = fetch_parse_status(validate_snapshot_dir(T3_DIR, REPO_ROOT), DEFAULT_HOST, DEFAULT_PORT)
    assert sorted(str(row["File_Name"]) for row in rows) == EXPECTED_FILES
    assert all(row["Status"] == PASSED for row in rows)
    assert judge_parse_status(rows).ok


def test_smoke_cli_exits_zero_on_t3() -> None:
    assert main([str(T3_DIR)]) == EXIT_OK


def test_t3_has_no_init_issues_or_parse_warnings(session: Any) -> None:
    assert session.q.initIssues().answer().frame().empty
    assert session.q.parseWarning().answer().frame().empty


def test_layer3_edges_equal_inventory_links(session: Any) -> None:
    frame = session.q.layer3Edges().answer().frame()
    seen = {
        (
            (row.Interface.hostname, row.Interface.interface),
            (row.Remote_Interface.hostname, row.Remote_Interface.interface),
        )
        for row in frame.itertuples()
    }
    inventory = load_inventory(T3_DIR / "inventory.json")
    expected = set()
    for link in inventory.links:
        expected.add(((link.a, link.a_if), (link.b, link.b_if)))
        expected.add(((link.b, link.b_if), (link.a, link.a_if)))
    assert seen == expected
    assert len(frame) == len(expected)


# ---------------------------------------------------------------- routing design


def test_branch_routers_learn_the_default_from_wan_br_as_ospf_external(session: Any) -> None:
    frame = session.q.routes(nodes="/^br-/", network=DEFAULT_ROUTE).answer().frame()
    assert sorted(frame.Node) == ["br-acc", "br-core"]
    assert set(frame.Protocol) == {"ospfE2"}


def test_head_office_learns_branch_loopbacks_from_wan_hq(session: Any) -> None:
    frame = session.q.routes(nodes="hq-core").answer().frame()
    learned = set(frame[frame.Protocol == "ospfE2"].Network)
    assert {"10.3.250.6/32", "10.3.250.7/32", "10.3.250.8/32"} <= learned
    assert {"10.3.10.0/24", "10.3.20.0/24", "10.3.30.0/24"} <= learned


def test_redistribute_static_alone_does_not_carry_wan_br_default(
    session: Any, tmp_path: Path
) -> None:
    """Re-run the README finding: drop default-information originate on wan-br, and the branch
    loses its default route, so branch-to-head-office traffic has no route at br-acc."""
    variant = tmp_path / "t3-no-default-originate"
    shutil.copytree(T3_DIR / "configs", variant / "configs")
    wan_br = variant / "configs" / "wan-br.cfg"
    lines = wan_br.read_text(encoding="utf-8").splitlines()
    assert lines.count(DEFAULT_ORIGINATE) == 1
    assert " redistribute static subnets" in lines
    wan_br.write_text(
        "\n".join(line for line in lines if line != DEFAULT_ORIGINATE) + "\n", encoding="utf-8"
    )
    session.init_snapshot(str(variant), name="t3-no-dio", overwrite=True)
    try:
        frame = session.q.routes(network=DEFAULT_ROUTE).answer(snapshot="t3-no-dio").frame()
        assert "br-core" not in set(frame.Node)
        assert "br-acc" not in set(frame.Node)
        assert "wan-br" in set(frame.Node)
        traces = _traces(session, RuleId.R3, _rule_dst(RuleId.R3), snapshot="t3-no-dio")
        assert [(t.disposition, _nodes(t)) for t in traces] == [("NO_ROUTE", ["br-acc"])]
    finally:
        session.delete_snapshot("t3-no-dio")


# ---------------------------------------------------------------- sanity traceroutes per rule


def test_r1_guest_to_payroll_is_denied_by_guest_in(session: Any) -> None:
    traces = _traces(session, RuleId.R1, _rule_dst(RuleId.R1))
    assert [(t.disposition, _nodes(t)) for t in traces] == [("DENIED_IN", ["br-acc"])]
    assert _denying_filters(traces[0]) == ["GUEST_IN"]


def test_r1_path_without_the_acl_crosses_the_wan(session: Any) -> None:
    traces = _traces(session, RuleId.R1, _rule_dst(RuleId.R1), ignore_filters=True)
    assert [t.disposition for t in traces] == ["DELIVERED_TO_SUBNET"]
    assert _nodes(traces[0]) == BRANCH_TO_HQ_PATH
    assert _crosses_wan(traces[0])


def test_r2_guest_internet_leaves_through_hq_edge_over_the_wan(session: Any) -> None:
    traces = _traces(session, RuleId.R2, _rule_dst(RuleId.R2))
    assert [t.disposition for t in traces] == ["EXITS_NETWORK"]
    assert _nodes(traces[0])[-1] == "hq-edge"
    assert _crosses_wan(traces[0])


@pytest.mark.parametrize("rule", [RuleId.R3, RuleId.R4])
def test_staff_to_head_office_servers_is_delivered_over_the_wan(session: Any, rule: RuleId) -> None:
    traces = _traces(session, rule, _rule_dst(rule))
    assert [t.disposition for t in traces] == ["DELIVERED_TO_SUBNET"]
    assert _nodes(traces[0]) == BRANCH_TO_HQ_PATH
    assert _crosses_wan(traces[0])


def test_r5_printer_to_staff_is_denied_by_printer_in(session: Any) -> None:
    traces = _traces(session, RuleId.R5, _rule_dst(RuleId.R5))
    assert [(t.disposition, _nodes(t)) for t in traces] == [("DENIED_IN", ["br-acc"])]
    assert _denying_filters(traces[0]) == ["PRINTER_IN"]
    # Without the ACL the flow is delivered on br-acc itself, so PRINTER_IN is what denies it.
    open_traces = _traces(session, RuleId.R5, _rule_dst(RuleId.R5), ignore_filters=True)
    assert [t.disposition for t in open_traces] == ["DELIVERED_TO_SUBNET"]


def test_r6_mgmt_reaches_every_loopback_at_both_sites(session: Any) -> None:
    r6 = load_rules(T3_DIR / "rules.yaml").by_id(RuleId.R6)
    assert r6.dst_devices is not None
    branch = {"wan-br", "br-core", "br-acc"}
    for device, ip in zip(r6.dst_devices, r6.dst_ips, strict=True):
        traces = _traces(session, RuleId.R6, str(ip))
        assert [t.disposition for t in traces] == ["ACCEPTED"], device
        assert _nodes(traces[0])[-1] == device
        assert _crosses_wan(traces[0]) == (device in branch), device
