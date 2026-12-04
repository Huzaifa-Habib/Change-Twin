"""Integration test: Batfish parses lab network T2 cleanly, sees its inventory and routes each rule.

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996). Run with
``nox -s integration``. The assertions compare Batfish's answers as returned; nothing is edited.

The traceroute checks are a sanity check of the baseline design, one start location per rule:
the full "ok" definition over every flow (PROJECT_SPEC section 6) is the baseline check in
Phase 1 task 4. The expected dispositions and paths below were written from the design in
``networks/T2/README.md`` and then confirmed by a real run (quoted in the README).
"""

from __future__ import annotations

from collections.abc import Iterator
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from changetwin.schema import Inventory, Rule, RuleId, RulesFile, load_inventory, load_rules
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
T2_DIR = REPO_ROOT / "networks" / "T2"
NETWORK_PREFIX = "changetwin-t2"
DEVICES = ("edge", "core1", "core2", "floor1", "floor2", "dc", "mgmt")
EXPECTED_FILES = sorted(f"configs/{device}.cfg" for device in DEVICES)
HOST_OFFSET = 10
"""Test hosts are the zone subnet's ``.10`` (gateways are ``.1``)."""

EXPECTED_TRACES: dict[RuleId, tuple[str, set[tuple[str, ...]]]] = {
    RuleId.R1: ("DENIED_IN", {("floor1",)}),
    RuleId.R2: ("EXITS_NETWORK", {("floor1", "core1", "edge"), ("floor1", "core2", "edge")}),
    RuleId.R3: ("DELIVERED_TO_SUBNET", {("floor2", "core1", "dc"), ("floor2", "core2", "dc")}),
    RuleId.R4: ("DELIVERED_TO_SUBNET", {("floor2", "core1", "dc"), ("floor2", "core2", "dc")}),
    RuleId.R5: ("DENIED_IN", {("floor1",)}),
}
"""Per zone rule: the disposition of every trace, and the set of device paths (one per trace)."""

EXPECTED_R6_PATHS: dict[str, tuple[str, ...]] = {
    "edge": ("mgmt", "core1", "edge"),
    "core1": ("mgmt", "core1"),
    "core2": ("mgmt", "core1", "core2"),
    "floor1": ("mgmt", "core1", "floor1"),
    "floor2": ("mgmt", "core1", "floor2"),
    "dc": ("mgmt", "core1", "dc"),
    "mgmt": ("mgmt",),
}
"""R6: one shortest OSPF path per loopback (no equal-cost pair from core1), each ``ACCEPTED``."""

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def session() -> Iterator[Any]:
    """A pybatfish session with the T2 snapshot loaded in a per-run network.

    The network is named ``changetwin-t2-<12 hex>`` and is deleted when the module ends,
    also on failure, so runs sharing one Batfish cannot overwrite each other (issue #49).
    """
    from pybatfish.client.session import Session  # noqa: PLC0415

    bf = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(bf, NETWORK_PREFIX):
        bf.init_snapshot(str(validate_snapshot_dir(T2_DIR, REPO_ROOT)), name="t2", overwrite=True)
        yield bf


@pytest.fixture(scope="module")
def inventory() -> Inventory:
    return load_inventory(T2_DIR / "inventory.json")


@pytest.fixture(scope="module")
def rules() -> RulesFile:
    return load_rules(T2_DIR / "rules.yaml")


def _start(inventory: Inventory, rule: Rule) -> tuple[str, str]:
    zone = next(zone for zone in inventory.zones if zone.name == rule.src)
    source = str(zone.cidr.network_address + HOST_OFFSET)
    return f"@enter({zone.device}[{zone.interface}])", source


def _destination(value: object) -> str:
    if isinstance(value, IPv4Network):
        return str(value.network_address + HOST_OFFSET)
    return str(value)


def _traceroute(session: Any, start: str, src: str, dst: str, app: str | None) -> list[Any]:
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps=src, dstIps=dst, applications=[app] if app is not None else None
    )
    frame = session.q.traceroute(startLocation=start, headers=headers).answer().frame()
    assert len(frame) == 1
    row = frame.iloc[0]
    traces = list(row.Traces)
    assert row.TraceCount == len(traces)
    return traces


def _summary(traces: list[Any]) -> tuple[set[str], set[tuple[str, ...]]]:
    dispositions = {str(trace.disposition) for trace in traces}
    paths = {tuple(hop.node for hop in trace.hops) for trace in traces}
    return dispositions, paths


# ---------------------------------------------------------------- parsing


def test_every_t2_file_passed() -> None:
    rows = fetch_parse_status(validate_snapshot_dir(T2_DIR, REPO_ROOT), DEFAULT_HOST, DEFAULT_PORT)
    assert sorted(str(row["File_Name"]) for row in rows) == EXPECTED_FILES
    assert all(row["Status"] == PASSED for row in rows)
    assert judge_parse_status(rows).ok


def test_smoke_cli_exits_zero_on_t2() -> None:
    assert main([str(T2_DIR)]) == EXIT_OK


def test_t2_has_no_init_issues_parse_warnings_or_undefined_references(session: Any) -> None:
    assert session.q.initIssues().answer().frame().empty
    assert session.q.parseWarning().answer().frame().empty
    assert session.q.undefinedReferences().answer().frame().empty


# ---------------------------------------------------------------- topology


def _inventory_edges(inventory: Inventory) -> set[tuple[tuple[str, str], tuple[str, str]]]:
    expected = set()
    for link in inventory.links:
        expected.add(((link.a, link.a_if), (link.b, link.b_if)))
        expected.add(((link.b, link.b_if), (link.a, link.a_if)))
    return expected


def test_layer3_edges_equal_inventory_links(session: Any, inventory: Inventory) -> None:
    frame = session.q.layer3Edges().answer().frame()
    seen = {
        (
            (row.Interface.hostname, row.Interface.interface),
            (row.Remote_Interface.hostname, row.Remote_Interface.interface),
        )
        for row in frame.itertuples()
    }
    expected = _inventory_edges(inventory)
    assert seen == expected
    assert len(frame) == len(expected)


def test_ospf_sessions_are_established_on_every_link(session: Any, inventory: Inventory) -> None:
    frame = session.q.ospfSessionCompatibility().answer().frame()
    seen = {
        (
            (row.Interface.hostname, row.Interface.interface),
            (row.Remote_Interface.hostname, row.Remote_Interface.interface),
        )
        for row in frame.itertuples()
    }
    assert seen == _inventory_edges(inventory)
    assert set(frame["Session_Status"]) == {"ESTABLISHED"}


# ---------------------------------------------------------------- one traceroute per rule


@pytest.mark.parametrize("rule_id", sorted(EXPECTED_TRACES))
def test_zone_rule_traceroute(
    rule_id: RuleId, session: Any, inventory: Inventory, rules: RulesFile
) -> None:
    rule = rules.by_id(rule_id)
    start, src = _start(inventory, rule)
    disposition, paths = EXPECTED_TRACES[rule_id]
    apps: list[str | None] = [str(app) for app in rule.apps] or [None]
    for dst_ip in rule.dst_ips:
        for app in apps:
            traces = _traceroute(session, start, src, _destination(dst_ip), app)
            assert _summary(traces) == ({disposition}, paths), (rule_id, dst_ip, app)
            assert len(traces) == len(paths), (rule_id, dst_ip, app)


def test_r6_traceroute_reaches_every_loopback(
    session: Any, inventory: Inventory, rules: RulesFile
) -> None:
    rule = rules.by_id(RuleId.R6)
    assert rule.dst_devices is not None
    start, src = _start(inventory, rule)
    for device, dst_ip in zip(rule.dst_devices, rule.dst_ips, strict=True):
        traces = _traceroute(session, start, src, str(dst_ip), "ssh")
        assert _summary(traces) == ({"ACCEPTED"}, {EXPECTED_R6_PATHS[device]}), device
