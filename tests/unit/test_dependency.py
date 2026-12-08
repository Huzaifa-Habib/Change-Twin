"""Tests for changetwin.dependency: graph, simple-path elements, config reader, dependency sets.

- Unit: :func:`read_config_summary`, :class:`BlockRef`, :func:`path_elements` on small graphs.
- Property (Hypothesis): on generated small multigraphs, :func:`path_elements` returns exactly the
  devices and links found by listing every simple path with ``networkx.all_simple_edge_paths``;
  on generated inventories, every returned link lies on a simple path and the source and
  destination devices are always included.
- Regression: dependency sets of R1 to R6 on T1, T2 and T3, checked by hand against the
  topology drawings in PROJECT_SPEC section 2 and the configs (``grep`` counts of routing lines).
- Functional: demo cases 1 and 2 (the R1 set holds ``core`` and the core-dc link).
"""

from __future__ import annotations

import doctest
from collections import Counter
from pathlib import Path

import networkx as nx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import dependency as dependency_module
from changetwin.dependency import (
    BlockKind,
    BlockRef,
    DependencySet,
    InterfaceRef,
    build_graph,
    dependency_set,
    dependency_sets,
    path_elements,
    read_config_summary,
    rule_endpoints,
)
from changetwin.errors import ChangeTwinError, DependencyError
from changetwin.inventory import load_case_inputs, load_network, read_configs
from changetwin.schema import Inventory, Rule, RuleId

ROOT = Path(__file__).resolve().parents[2]
NETWORKS = ROOT / "networks"
DEMO = ROOT / "cases" / "demo"
GI = "GigabitEthernet0/"


def _ifs(*names: str) -> tuple[InterfaceRef, ...]:
    """``"core:1"`` -> InterfaceRef("core", "GigabitEthernet0/1"), sorted."""
    refs = []
    for name in names:
        device, port = name.split(":")
        refs.append(InterfaceRef(device, f"{GI}{port}"))
    return tuple(sorted(refs))


def _network(name: str) -> tuple[Inventory, dict[RuleId, DependencySet]]:
    network = load_network(NETWORKS / name, base=NETWORKS)
    configs = read_configs(NETWORKS / name, base=NETWORKS)
    return network.inventory, dict(dependency_sets(network.inventory, network.rules, configs.texts))


def _link_pairs(deps: DependencySet) -> set[frozenset[str]]:
    return {frozenset((link.a, link.b)) for link in deps.links}


# ---------------------------------------------------------------- block references


@pytest.mark.parametrize(
    ("header", "kind"),
    [
        ("interface GigabitEthernet0/1", BlockKind.INTERFACE),
        ("ip access-list extended GUEST_IN", BlockKind.ACL),
        ("ip access-list standard MGMT", BlockKind.ACL),
        ("access-list 101", BlockKind.ACL),
        ("router ospf 1", BlockKind.ROUTING),
        ("ip route 0.0.0.0 0.0.0.0 203.0.113.2", BlockKind.ROUTING),
        ("hostname edge", BlockKind.OTHER),
        ("ip routing", BlockKind.OTHER),
        ("line vty 0 4", BlockKind.OTHER),
    ],
)
def test_block_kind_from_header(header: str, kind: BlockKind) -> None:
    assert BlockRef("edge", header).kind is kind


def test_interface_ref_names_its_block() -> None:
    ref = InterfaceRef("edge", "GigabitEthernet0/1")
    assert ref.block == BlockRef("edge", "interface GigabitEthernet0/1")


def test_refs_are_frozen_and_ordered() -> None:
    first, second = BlockRef("a", "router ospf 1"), BlockRef("b", "ip route x")
    assert sorted([second, first]) == [first, second]
    with pytest.raises(AttributeError):
        first.device = "c"  # type: ignore[misc]


# ---------------------------------------------------------------- config reader

SAMPLE = """!RANCID-CONTENT-TYPE: cisco
hostname r1
!
interface GigabitEthernet0/1
 description guest
 ip access-group GUEST_IN in
 ip access-group GUEST_OUT out
 ip access-group GUEST_IN in
!
interface GigabitEthernet0/2
 ip access-group 101 in

 ip access-group IGNORED in
interface GigabitEthernet0/3
 ip access-group MISSING in
ip access-list extended GUEST_IN
 10 deny ip any any
ip access-list standard GUEST_OUT
 10 permit any
access-list 101 permit ip any any
access-list 101 deny ip any any
router ospf 1
 network 10.0.0.0 0.255.255.255 area 0
ip route 0.0.0.0 0.0.0.0 10.0.0.1
ip route 0.0.0.0 0.0.0.0 10.0.0.1
end
"""


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_read_config_summary(newline: str) -> None:
    summary = read_config_summary(SAMPLE.replace("\n", newline))
    assert dict(summary.applied_acls) == {
        "GigabitEthernet0/1": ("GUEST_IN", "GUEST_OUT"),
        "GigabitEthernet0/2": ("101",),
        "GigabitEthernet0/3": ("MISSING",),
    }
    assert dict(summary.acl_headers) == {
        "GUEST_IN": "ip access-list extended GUEST_IN",
        "GUEST_OUT": "ip access-list standard GUEST_OUT",
        "101": "access-list 101",
    }
    assert summary.routing_headers == ("router ospf 1", "ip route 0.0.0.0 0.0.0.0 10.0.0.1")


def test_read_config_summary_ignores_access_group_outside_an_interface() -> None:
    summary = read_config_summary("router ospf 1\n ip access-group X in\n")
    assert dict(summary.applied_acls) == {}


@given(st.text(alphabet=st.sampled_from("ab !\r\n\tipnterface"), max_size=200))
def test_read_config_summary_never_fails_and_headers_are_real_lines(text: str) -> None:
    summary = read_config_summary(text)
    lines = {line.rstrip() for line in text.splitlines()}
    assert set(summary.routing_headers) <= lines


# ---------------------------------------------------------------- path_elements, unit


def _graph(edges: list[tuple[str, str]], nodes: tuple[str, ...] = ()) -> nx.MultiGraph[str]:
    graph: nx.MultiGraph[str] = nx.MultiGraph()
    graph.add_nodes_from(nodes)
    for key, (a, b) in enumerate(edges):
        graph.add_edge(a, b, key=key)
    return graph


def test_path_elements_on_a_chain_with_a_side_branch() -> None:
    graph = _graph([("a", "b"), ("b", "c"), ("b", "d")])
    found = path_elements(graph, "a", ["c"])
    assert found.devices == {"a", "b", "c"}
    assert found.link_keys == {0, 1}


def test_path_elements_on_a_ring_takes_both_ways() -> None:
    graph = _graph([("a", "b"), ("b", "c"), ("c", "d"), ("d", "a"), ("c", "e")])
    found = path_elements(graph, "a", ["c"])
    assert found.devices == {"a", "b", "c", "d"}
    assert found.link_keys == {0, 1, 2, 3}


def test_path_elements_keeps_parallel_links() -> None:
    found = path_elements(_graph([("a", "b"), ("a", "b")]), "a", ["b"])
    assert found.link_keys == {0, 1}


def test_path_elements_same_device_and_no_path() -> None:
    graph = _graph([("a", "b")], nodes=("z",))
    assert path_elements(graph, "a", ["a"]).devices == {"a"}
    assert path_elements(graph, "a", ["a"]).link_keys == frozenset()
    found = path_elements(graph, "a", ["z"])
    assert found.devices == {"a", "z"}
    assert found.link_keys == frozenset()


def test_path_elements_unknown_device() -> None:
    with pytest.raises(DependencyError, match="not in the inventory graph: x, y"):
        path_elements(_graph([("a", "b")]), "x", ["y", "a"])


# ---------------------------------------------------------------- path_elements, property

NODE_NAMES = tuple(f"d{i}" for i in range(7))


@st.composite
def graphs(draw: st.DrawFn) -> tuple[nx.MultiGraph[str], str, list[str]]:
    count = draw(st.integers(min_value=1, max_value=len(NODE_NAMES)))
    nodes = NODE_NAMES[:count]
    pair = st.tuples(st.sampled_from(nodes), st.sampled_from(nodes)).filter(lambda p: p[0] != p[1])
    edges = draw(st.lists(pair, max_size=10)) if count > 1 else []
    source = draw(st.sampled_from(nodes))
    targets = draw(st.lists(st.sampled_from(nodes), min_size=1, max_size=3))
    return _graph(edges, nodes), source, targets


def _brute_force(
    graph: nx.MultiGraph[str], source: str, targets: list[str]
) -> tuple[set[str], set[int]]:
    devices = {source, *targets}
    keys: set[int] = set()
    for target in targets:
        if target == source:
            continue
        for path in nx.all_simple_edge_paths(graph, source, target):
            for a, b, key in path:
                devices.update((a, b))
                keys.add(key)
    return devices, keys


@given(graphs())
def test_path_elements_equals_every_simple_path(
    case: tuple[nx.MultiGraph[str], str, list[str]],
) -> None:
    graph, source, targets = case
    found = path_elements(graph, source, targets)
    devices, keys = _brute_force(graph, source, targets)
    assert found.link_keys == keys  # every returned link is on a simple path, and none is missed
    assert found.devices == devices
    assert {source, *targets} <= found.devices


@st.composite
def inventories(draw: st.DrawFn) -> tuple[Inventory, Rule]:
    graph, source, targets = draw(graphs())
    nodes = list(graph.nodes)
    ports: Counter[str] = Counter()

    def port(device: str) -> str:
        ports[device] += 1
        return f"GigabitEthernet0/{ports[device]}"

    links = [{"a": a, "a_if": port(a), "b": b, "b_if": port(b)} for a, b in graph.edges()]
    use_zone = draw(st.booleans())
    dst_device = targets[0]
    zones = [{"name": "src", "cidr": "10.0.1.0/24", "device": source, "interface": "Loopback1"}]
    rule: dict[str, object] = {
        "id": "R1",
        "name": "generated",
        "src": "src",
        "apps": [],
        "expect": "DENY",
        "priority": 1,
        "protected": False,
    }
    if use_zone:
        zones.append(
            {"name": "dst", "cidr": "10.0.2.0/24", "device": dst_device, "interface": "Loopback2"}
        )
        rule |= {"dst": "dst", "dst_ips": ["10.0.2.10"]}
    else:
        unique = list(dict.fromkeys(targets))
        rule |= {"dst_devices": unique, "dst_ips": [f"10.9.9.{i + 1}" for i in range(len(unique))]}
    inventory = Inventory.model_validate(
        {"topology": "T1", "devices": nodes, "links": links, "zones": zones}
    )
    return inventory, Rule.model_validate(rule)


@given(inventories())
def test_dependency_set_links_lie_on_simple_paths(case: tuple[Inventory, Rule]) -> None:
    inventory, rule = case
    deps = dependency_set(inventory, rule, {})
    source, targets, _ = rule_endpoints(inventory, rule)
    graph = build_graph(inventory)
    _, keys = _brute_force(graph, source.device, targets)
    on_paths = {inventory.links[key] for key in keys}
    assert set(deps.links) == on_paths
    assert source.device in deps.devices
    assert set(targets) <= set(deps.devices)
    assert source in deps.interfaces
    assert deps.devices_without_config == deps.devices
    assert deps.acl_blocks == deps.routing_blocks == ()


# ---------------------------------------------------------------- rejection


def test_rule_with_an_unknown_zone_is_rejected() -> None:
    inventory, _ = _network("T1")
    rule = Rule.model_validate(
        {
            "id": "R1",
            "name": "x",
            "src": "lab",
            "dst": "hr",
            "dst_ips": ["10.1.200.10"],
            "apps": [],
            "expect": "DENY",
            "priority": 1,
            "protected": False,
        }
    )
    with pytest.raises(
        DependencyError, match="rule R1: zone 'lab' is not in the inventory; zone 'hr'"
    ):
        dependency_set(inventory, rule, {})


def test_rule_with_an_unknown_device_is_rejected() -> None:
    inventory, _ = _network("T1")
    rule = Rule.model_validate(
        {
            "id": "R6",
            "name": "x",
            "src": "mgmt",
            "dst_devices": ["edge", "core9"],
            "dst_ips": ["10.1.250.1", "10.1.250.9"],
            "apps": ["ssh"],
            "expect": "ALLOW",
            "priority": 3,
            "protected": True,
        }
    )
    with pytest.raises(ChangeTwinError, match="device 'core9' is not in the inventory"):
        dependency_set(inventory, rule, {})


# ---------------------------------------------------------------- regression: hand-checked sets

T1_ROUTES = {"edge": 12, "core": 11, "dc": 1, "acc": 1, "mgmt": 1}
T2_ROUTES = {"edge": 2, "core1": 1, "core2": 1, "floor1": 1, "floor2": 1, "dc": 1, "mgmt": 1}
T3_ROUTES = {
    "hq-edge": 2,
    "hq-core": 1,
    "hq-dc": 1,
    "hq-mgmt": 1,
    "wan-hq": 9,
    "wan-br": 2,
    "br-core": 1,
    "br-acc": 1,
}

# Each entry: devices, link end pairs, interfaces (device:port of GigabitEthernet0/port), ACLs.
T1_EXPECTED = {
    RuleId.R1: (
        {"edge", "core", "dc"},
        {("edge", "core"), ("core", "dc")},
        ("edge:0", "core:0", "core:1", "dc:0", "edge:1", "dc:1"),
        {("edge", "GUEST_IN")},
    ),
    RuleId.R2: ({"edge"}, set(), ("edge:1", "edge:4"), {("edge", "GUEST_IN")}),
    RuleId.R3: (
        {"acc", "core", "dc"},
        {("core", "acc"), ("core", "dc")},
        ("core:1", "core:2", "acc:0", "dc:0", "acc:1", "dc:2"),
        set(),
    ),
    RuleId.R4: (
        {"acc", "core", "dc"},
        {("core", "acc"), ("core", "dc")},
        ("core:1", "core:2", "acc:0", "dc:0", "acc:1", "dc:1"),
        set(),
    ),
    RuleId.R5: (
        {"edge", "core", "acc"},
        {("edge", "core"), ("core", "acc")},
        ("edge:0", "core:0", "core:2", "acc:0", "edge:3", "acc:1"),
        {("edge", "PRINTER_IN")},
    ),
    RuleId.R6: (
        {"edge", "core", "dc", "acc", "mgmt"},
        {("edge", "core"), ("core", "dc"), ("core", "acc"), ("core", "mgmt")},
        ("edge:0", "core:0", "core:1", "core:2", "core:3", "dc:0", "acc:0", "mgmt:0", "mgmt:1"),
        set(),
    ),
}

# T2: edge, core1, core2, floor1, floor2 and dc form one biconnected block (every link but
# mgmt-core1), so a simple path between any two of them may pass through any other, e.g.
# floor1-core1-floor2-core2-dc. Every rule except R6 therefore holds the whole block.
T2_BLOCK = {"edge", "core1", "core2", "floor1", "floor2", "dc"}
T2_BLOCK_LINKS = {
    ("edge", "core1"),
    ("edge", "core2"),
    ("core1", "core2"),
    ("floor1", "core1"),
    ("floor1", "core2"),
    ("floor2", "core1"),
    ("floor2", "core2"),
    ("dc", "core1"),
    ("dc", "core2"),
}
T2_BLOCK_IFS = (
    "edge:0",
    "edge:1",
    "core1:0",
    "core1:1",
    "core1:2",
    "core1:3",
    "core1:4",
    "core2:0",
    "core2:1",
    "core2:2",
    "core2:3",
    "core2:4",
    "floor1:0",
    "floor1:1",
    "floor2:0",
    "floor2:1",
    "dc:0",
    "dc:1",
)
T2_EXPECTED = {
    RuleId.R1: (
        T2_BLOCK,
        T2_BLOCK_LINKS,
        (*T2_BLOCK_IFS, "floor1:2", "dc:2"),
        {("floor1", "GUEST_IN")},
    ),
    RuleId.R2: (
        T2_BLOCK,
        T2_BLOCK_LINKS,
        (*T2_BLOCK_IFS, "floor1:2", "edge:2"),
        {("floor1", "GUEST_IN")},
    ),
    RuleId.R3: (T2_BLOCK, T2_BLOCK_LINKS, (*T2_BLOCK_IFS, "floor2:2", "dc:3"), set()),
    RuleId.R4: (T2_BLOCK, T2_BLOCK_LINKS, (*T2_BLOCK_IFS, "floor2:2", "dc:2"), set()),
    RuleId.R5: (
        T2_BLOCK,
        T2_BLOCK_LINKS,
        (*T2_BLOCK_IFS, "floor1:3", "floor2:2"),
        {("floor1", "PRINTER_IN")},
    ),
    RuleId.R6: (
        T2_BLOCK | {"mgmt"},
        T2_BLOCK_LINKS | {("mgmt", "core1")},
        (*T2_BLOCK_IFS, "core1:5", "mgmt:0", "mgmt:1"),
        set(),
    ),
}

# T3 is a tree, so each rule has exactly one simple path.
T3_WAN = {("br-acc", "br-core"), ("br-core", "wan-br"), ("wan-br", "wan-hq"), ("wan-hq", "hq-core")}
T3_WAN_IFS = (
    "br-acc:0",
    "br-core:0",
    "br-core:1",
    "wan-br:0",
    "wan-br:1",
    "wan-hq:0",
    "wan-hq:1",
    "hq-core:3",
)
T3_TO_DC = {"br-acc", "br-core", "wan-br", "wan-hq", "hq-core", "hq-dc"}
T3_EXPECTED = {
    RuleId.R1: (
        T3_TO_DC,
        T3_WAN | {("hq-core", "hq-dc")},
        (*T3_WAN_IFS, "hq-core:1", "hq-dc:0", "br-acc:1", "hq-dc:1"),
        {("br-acc", "GUEST_IN")},
    ),
    RuleId.R2: (
        T3_TO_DC - {"hq-dc"} | {"hq-edge"},
        T3_WAN | {("hq-core", "hq-edge")},
        (*T3_WAN_IFS, "hq-core:0", "hq-edge:0", "br-acc:1", "hq-edge:4"),
        {("br-acc", "GUEST_IN")},
    ),
    RuleId.R3: (
        T3_TO_DC,
        T3_WAN | {("hq-core", "hq-dc")},
        (*T3_WAN_IFS, "hq-core:1", "hq-dc:0", "br-acc:2", "hq-dc:2"),
        set(),
    ),
    RuleId.R4: (
        T3_TO_DC,
        T3_WAN | {("hq-core", "hq-dc")},
        (*T3_WAN_IFS, "hq-core:1", "hq-dc:0", "br-acc:2", "hq-dc:1"),
        set(),
    ),
    RuleId.R5: ({"br-acc"}, set(), ("br-acc:2", "br-acc:3"), {("br-acc", "PRINTER_IN")}),
    RuleId.R6: (
        set(T3_ROUTES),
        T3_WAN | {("hq-core", "hq-dc"), ("hq-core", "hq-edge"), ("hq-core", "hq-mgmt")},
        (
            *T3_WAN_IFS,
            "hq-core:0",
            "hq-core:1",
            "hq-core:2",
            "hq-dc:0",
            "hq-edge:0",
            "hq-mgmt:0",
            "hq-mgmt:1",
        ),
        set(),
    ),
}

EXPECTED = {
    "T1": (T1_EXPECTED, T1_ROUTES),
    "T2": (T2_EXPECTED, T2_ROUTES),
    "T3": (T3_EXPECTED, T3_ROUTES),
}


@pytest.mark.parametrize(
    ("name", "rule_id"), [(name, rule_id) for name in sorted(EXPECTED) for rule_id in RuleId]
)
def test_hand_checked_dependency_sets(name: str, rule_id: RuleId) -> None:
    _, sets = _network(name)
    expected, routes = EXPECTED[name]
    devices, links, interfaces, acls = expected[rule_id]
    deps = sets[rule_id]
    assert deps.rule is rule_id
    assert set(deps.devices) == devices
    assert _link_pairs(deps) == {frozenset(pair) for pair in links}
    assert deps.interfaces == _ifs(*interfaces)
    assert {(block.device, block.header.split()[-1]) for block in deps.acl_blocks} == acls
    assert all(block.header.startswith("ip access-list extended ") for block in deps.acl_blocks)
    assert deps.undefined_acls == ()
    assert deps.devices_without_config == ()
    assert dict(Counter(block.device for block in deps.routing_blocks)) == {
        device: routes[device] for device in devices
    }
    assert all(block.kind is BlockKind.ROUTING for block in deps.routing_blocks)


def test_t1_r1_routing_blocks_are_the_ip_route_lines() -> None:
    _, sets = _network("T1")
    headers = {block.header for block in sets[RuleId.R1].routing_blocks if block.device == "dc"}
    assert headers == {"ip route 0.0.0.0 0.0.0.0 10.1.255.5"}


def test_t2_routing_blocks_are_ospf_plus_the_edge_default() -> None:
    _, sets = _network("T2")
    edge = {block.header for block in sets[RuleId.R2].routing_blocks if block.device == "edge"}
    assert edge == {"router ospf 1", "ip route 0.0.0.0 0.0.0.0 203.0.113.2"}


def test_printer_in_is_not_in_t1_r1_set() -> None:
    """Demo case 5 relies on this: its warning in PRINTER_IN is unrelated to R1 (C4)."""
    _, sets = _network("T1")
    assert BlockRef("edge", "ip access-list extended PRINTER_IN") not in sets[RuleId.R1].blocks
    assert BlockRef("edge", "ip access-list extended PRINTER_IN") in sets[RuleId.R5].blocks


def test_blocks_hold_interface_acl_and_routing_blocks() -> None:
    _, sets = _network("T1")
    deps = sets[RuleId.R1]
    assert BlockRef("edge", "interface GigabitEthernet0/1") in deps.blocks
    assert deps.blocks == frozenset(
        (*deps.interface_blocks, *deps.acl_blocks, *deps.routing_blocks)
    )
    assert len(deps.interface_blocks) == len(deps.interfaces)


def test_dependency_sets_are_in_rule_order_and_read_only() -> None:
    network = load_network(NETWORKS / "T1", base=NETWORKS)
    sets = dependency_sets(network.inventory, network.rules, {})
    assert list(sets) == list(RuleId)
    with pytest.raises(TypeError):
        sets[RuleId.R1] = sets[RuleId.R2]  # type: ignore[index]


def test_undefined_acl_is_listed() -> None:
    network = load_network(NETWORKS / "T1", base=NETWORKS)
    configs = dict(read_configs(NETWORKS / "T1", base=NETWORKS).texts)
    configs["edge"] = configs["edge"].replace(
        "ip access-list extended GUEST_IN", "ip access-list extended OTHER"
    )
    configs["acc"] += "interface GigabitEthernet0/1\n ip access-group 7 in\n"
    deps = dependency_set(network.inventory, network.rules.by_id(RuleId.R4), configs)
    assert deps.undefined_acls == (BlockRef("acc", "access-list 7"),)
    r1 = dependency_set(network.inventory, network.rules.by_id(RuleId.R1), configs)
    assert r1.acl_blocks == ()
    assert r1.undefined_acls == (BlockRef("edge", "ip access-list GUEST_IN"),)


# ---------------------------------------------------------------- functional: demo cases


def test_demo_case1_r1_needs_core_whose_file_is_missing() -> None:
    case = load_case_inputs(DEMO / "case1", base=DEMO)
    configs = read_configs(DEMO / "case1" / "new", base=DEMO)
    deps = dependency_set(case.inventory_new, case.rules.by_id(RuleId.R1), configs.texts)
    assert "core" in deps.devices
    assert frozenset(("core", "dc")) in _link_pairs(deps)
    assert deps.devices_without_config == ("core",)
    assert not any(block.device == "core" for block in deps.routing_blocks)


def test_demo_case2_r1_needs_the_core_dc_link() -> None:
    case = load_case_inputs(DEMO / "case2", base=DEMO)
    configs = read_configs(DEMO / "case2" / "new", base=DEMO)
    deps = dependency_set(case.inventory_new, case.rules.by_id(RuleId.R1), configs.texts)
    assert "core" in deps.devices
    core_dc = [link for link in deps.links if {link.a, link.b} == {"core", "dc"}]
    assert [(link.a, link.a_if, link.b, link.b_if) for link in core_dc] == [
        ("core", "GigabitEthernet0/1", "dc", "GigabitEthernet0/0")
    ]
    assert InterfaceRef("core", "GigabitEthernet0/1") in deps.interfaces
    assert deps.devices_without_config == ()
    assert "interface GigabitEthernet0/1" not in configs.texts["core"]


@pytest.mark.parametrize("name", ["case3", "case4", "case5"])
def test_demo_cases_3_to_5_r1_set_equals_t1(name: str) -> None:
    case = load_case_inputs(DEMO / name, base=DEMO)
    configs = read_configs(DEMO / name / "new", base=DEMO)
    deps = dependency_set(case.inventory_new, case.rules.by_id(RuleId.R1), configs.texts)
    _, t1 = _network("T1")
    assert deps == t1[RuleId.R1]


# ---------------------------------------------------------------- documentation


def test_module_docstring_example_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    result = doctest.testmod(dependency_module)
    assert result.attempted > 0
    assert result.failed == 0
