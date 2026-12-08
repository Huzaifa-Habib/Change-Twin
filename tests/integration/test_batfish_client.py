"""Integration tests for ``changetwin.batfish_client`` against the running Batfish (M2).

- T1, T2 and T3 (old = new = the lab network): every file ``PASSED``, no warning, ``layer3Edges``
  equal to the inventory links in both directions, every rule holds (DENY: no SUCCESS row; ALLOW:
  no FAILURE row, experiment 4), and no changed flow.
- The five demo cases: the facts collected live equal the facts parsed from the saved
  ``evidence/demo/`` answers (so the saved evidence and the engine agree).
- The ACL and route FAIL fixtures of experiment 8 and the side-effect fixture of experiment 9.
- No network is left behind, after a normal run and after a run that fails half way.

Needs ``docker compose up -d``; run with ``nox -s integration``. Nothing Batfish returns is edited.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from changetwin import batfish_client as bc
from changetwin.schema import Expect, load_inventory, load_rules
from tools.experiments.common import fixture_dir

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
NETWORKS = ROOT / "networks"
CASES = ROOT / "cases" / "demo"
EVIDENCE = ROOT / "evidence" / "demo"
PREFIX = "changetwin-it-client"


def _networks() -> list[str]:
    from pybatfish.client.session import Session  # noqa: PLC0415

    names: list[str] = Session(host=bc.DEFAULT_HOST, port=bc.DEFAULT_PORT).list_networks()
    return names


def _ours(prefix: str) -> list[str]:
    return [name for name in _networks() if name.startswith(f"{prefix}-")]


def _t1_case(new_dir: Path, *, impact: bool = False) -> bc.CaseInput:
    rules = load_rules(NETWORKS / "T1" / "rules.yaml")
    inventory = load_inventory(NETWORKS / "T1" / "inventory.json")
    packets = bc.rule_packets(rules, inventory)
    return bc.CaseInput(
        NETWORKS / "T1",
        new_dir,
        packets,
        packets,
        bc.zone_packets(inventory) if impact else None,
    )


@pytest.fixture(scope="module")
def client() -> bc.BatfishClient:
    return bc.BatfishClient(network_prefix=PREFIX)


@pytest.mark.parametrize("topology", ["T1", "T2", "T3"])
def test_lab_network_facts(client: bc.BatfishClient, topology: str) -> None:
    folder = NETWORKS / topology
    rules = load_rules(folder / "rules.yaml")
    inventory = load_inventory(folder / "inventory.json")
    packets = bc.rule_packets(rules, inventory)
    facts = client.collect(bc.CaseInput(folder, folder, packets, packets))
    for snapshot in (facts.old, facts.new):
        assert {f.status for f in snapshot.files} == {"PASSED"}
        assert snapshot.nodes == tuple(sorted(inventory.devices))
        assert not snapshot.parse_warnings
        assert not snapshot.init_issues
        assert not snapshot.undefined_references
        edges = {
            (
                (e.interface.node, e.interface.interface),
                (e.remote_interface.node, e.remote_interface.interface),
            )
            for e in snapshot.layer3_edges
        }
        expected = {((ln.a, ln.a_if), (ln.b, ln.b_if)) for ln in inventory.links}
        expected |= {(b, a) for a, b in expected}
        assert edges == expected
        for rule in rules.rules:
            reach = snapshot.rule(str(rule.id))
            if rule.expect == Expect.DENY:
                assert reach.success == (), rule.id
                assert reach.failure, rule.id
            else:
                assert reach.failure == (), rule.id
                assert reach.success, rule.id
    assert all(d.changed_flows == 0 for d in facts.differential)
    assert facts.versions.pybatfish
    assert not _ours(PREFIX)


@pytest.mark.parametrize("case", ["case1", "case2", "case3", "case4", "case5"])
def test_demo_case_facts_equal_saved_evidence(client: bc.BatfishClient, case: str) -> None:
    folder = CASES / case
    rules = load_rules(folder / "rules.yaml")
    old_packets = bc.rule_packets(rules, load_inventory(folder / "inventory_old.json"))
    new_packets = bc.rule_packets(rules, load_inventory(folder / "inventory_new.json"))
    live = client.collect(bc.CaseInput(folder / "old", folder / "new", old_packets, new_packets))
    saved = bc.load_evidence_facts(EVIDENCE / case)
    assert live.old == saved.old
    assert live.new == saved.new
    assert live.differential == saved.differential
    assert live.versions.batfish == saved.versions.batfish


def test_acl_fail_fixture_names_the_filter(client: bc.BatfishClient) -> None:
    facts = client.collect(_t1_case(fixture_dir("permit")))
    r1 = facts.new.rule("R1")
    assert r1.success_dispositions == ("DELIVERED_TO_SUBNET",)
    (trace,) = r1.success[0].traces
    assert trace.nodes == ("edge", "core", "dc")
    step = next(s for s in trace.hops[0].steps if s.type == "Filter")
    assert (step.action, step.filter, step.filter_type) == (
        "PERMITTED",
        "GUEST_IN",
        "INGRESS_FILTER",
    )
    old_step = next(s for s in facts.old.rule("R1").traces[0].hops[0].steps if s.type == "Filter")
    assert (old_step.action, old_step.filter) == ("DENIED", "GUEST_IN")
    assert facts.rule_differential("R1").changed_flows == 1


def test_route_fail_fixture_names_the_route(client: bc.BatfishClient) -> None:
    facts = client.collect(_t1_case(fixture_dir("route_null")))
    r4 = facts.new.rule("R4")
    assert r4.failure_dispositions == ("NULL_ROUTED",)
    core = r4.failure[0].traces[0].hops[1]
    routing = next(s for s in core.steps if s.type == "Routing")
    assert (core.node, routing.action) == ("core", "NULL_ROUTED")
    assert routing.routes == (bc.Route("static", "10.1.200.0/24", "discard"),)
    old_core = facts.old.rule("R4").success[0].traces[0].hops[1]
    old_routing = next(s for s in old_core.steps if s.type == "Routing")
    assert old_routing.routes == (bc.Route("static", "10.1.200.0/24", "ip 10.1.255.6"),)


def test_impact_query_finds_side_effect(client: bc.BatfishClient) -> None:
    facts = client.collect(_t1_case(fixture_dir("printer_dns_deny"), impact=True))
    assert facts.impact is not None
    changed = {d.name: d for d in facts.impact if d.changed_flows}
    assert sorted(changed) == ["printer"]
    (row,) = changed["printer"].flows
    assert (row.flow.src_ip, row.flow.dst_ip, row.flow.dst_port) == ("10.1.30.0", "10.1.201.0", 53)
    assert [t.disposition for t in row.snapshot_traces] == ["DENIED_IN"]
    assert all(d.changed_flows == 0 for d in facts.differential)


def test_no_network_left_after_failure(
    client: bc.BatfishClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefix = "changetwin-it-fail"
    seen: list[str] = []
    original = bc.PybatfishBackend.table

    def failing_table(self: bc.PybatfishBackend, question: str, snapshot: str) -> object:
        seen.append(question)
        if question == "layer3Edges":
            seen.extend(_ours(prefix))
            raise ConnectionError("simulated failure half way")
        return original(self, question, snapshot)

    monkeypatch.setattr(bc.PybatfishBackend, "table", failing_table)
    failing = bc.BatfishClient(network_prefix=prefix)
    with pytest.raises(bc.BatfishServiceError):
        failing.collect(_t1_case(NETWORKS / "T1"))
    assert any(name.startswith(f"{prefix}-") for name in seen), "network existed during the run"
    assert not _ours(prefix)


def test_unreachable_service_is_a_service_error() -> None:
    with pytest.raises(bc.BatfishServiceError):
        bc.BatfishClient(port=9).collect(_t1_case(NETWORKS / "T1"))


def test_no_client_network_left_behind() -> None:
    leftovers: list[Any] = [
        n
        for n in _networks()
        if n.startswith(("changetwin-it-client-", "changetwin-it-fail-", "changetwin-run-"))
    ]
    assert leftovers == []
