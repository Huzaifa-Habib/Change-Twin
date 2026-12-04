"""Static checks of lab network T2 (``networks/T2``) and of both rules files. They need no Batfish.

The configs are read with a small line parser written for these tests only. It understands just
the commands T2 uses (``hostname``, ``interface``, ``ip address``, ``ip access-group``,
``ip access-list extended``, ``router ospf`` with ``router-id``, ``network``, ``passive-interface``
and ``default-information originate``, and ``ip route``). The real block parser is
``changetwin/ios_blocks.py`` (Phase 2).

The path checks use a plain breadth-first search over the inventory links, so they need no
NetworkX (that arrives with ``changetwin/dependency.py`` in Phase 2).
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

import pytest

from changetwin.schema import (
    Expect,
    Inventory,
    RuleId,
    RulesFile,
    Topology,
    check_rules_against_inventory,
    load_inventory,
    load_rules,
)

NETWORKS_DIR = Path(__file__).resolve().parents[2] / "networks"
T2_DIR = NETWORKS_DIR / "T2"
CONFIG_DIR = T2_DIR / "configs"
EXPECTED_DEVICES = ("edge", "core1", "core2", "floor1", "floor2", "dc", "mgmt")
CORES = ("core1", "core2")
RANCID_HEADER = "!RANCID-CONTENT-TYPE: cisco"
LOOPBACK = "Loopback0"
LOOPBACK_NET = IPv4Network("10.2.250.0/24")
LINK_NET = IPv4Network("10.2.255.0/24")
ISP_NET = IPv4Network("203.0.113.0/30")
ISP_NEXT_HOP = IPv4Address("203.0.113.2")
DEFAULT_ROUTE = IPv4Network("0.0.0.0/0")
INTERNET_ZONE = "internet"
OSPF_AREA = 0
HOST_WILDCARD = "0.0.0.0"  # noqa: S104 - an OSPF wildcard mask (one host), not a bind address
FORBIDDEN_WORDS = ("password", "secret", "community")
FULL_INTERFACE_NAME = re.compile(r"^(GigabitEthernet\d+/\d+|Loopback\d+)$")
ACL_PLACEMENT = {"GUEST_IN": ("floor1", "guest"), "PRINTER_IN": ("floor1", "printer")}
SPEC_LINKS = {
    frozenset(pair)
    for pair in (
        ("edge", "core1"),
        ("edge", "core2"),
        ("core1", "core2"),
        ("floor1", "core1"),
        ("floor1", "core2"),
        ("floor2", "core1"),
        ("floor2", "core2"),
        ("dc", "core1"),
        ("dc", "core2"),
        ("mgmt", "core1"),
    )
}
"""The ten T2 links listed in PROJECT_SPEC section 2."""

Graph = dict[str, set[str]]


@dataclass
class OspfNetwork:
    """One ``network <address> <wildcard> area <n>`` statement."""

    address: IPv4Address
    wildcard: IPv4Address
    area: int

    def covers(self, ip: IPv4Address) -> bool:
        """Tell whether IOS would enable OSPF on an interface with this address."""
        care = ~int(self.wildcard) & 0xFFFFFFFF
        return int(ip) & care == int(self.address) & care


@dataclass
class ParsedConfig:
    """What the test parser reads from one config file."""

    hostname: str | None = None
    addresses: dict[str, IPv4Interface] = field(default_factory=dict)
    access_groups_in: dict[str, str] = field(default_factory=dict)
    acls: set[str] = field(default_factory=set)
    ospf_processes: list[str] = field(default_factory=list)
    ospf_router_id: IPv4Address | None = None
    ospf_networks: list[OspfNetwork] = field(default_factory=list)
    ospf_passive: set[str] = field(default_factory=set)
    ospf_default_originate: bool = False
    static_routes: list[tuple[IPv4Network, IPv4Address]] = field(default_factory=list)


def _read_ospf_line(parsed: ParsedConfig, words: list[str]) -> None:
    if words[0] == "router-id" and len(words) == 2:  # noqa: PLR2004
        parsed.ospf_router_id = IPv4Address(words[1])
    elif words[0] == "network" and len(words) == 5 and words[3] == "area":  # noqa: PLR2004
        parsed.ospf_networks.append(
            OspfNetwork(IPv4Address(words[1]), IPv4Address(words[2]), int(words[4]))
        )
    elif words[0] == "passive-interface" and len(words) == 2:  # noqa: PLR2004
        parsed.ospf_passive.add(words[1])
    elif words == ["default-information", "originate"]:
        parsed.ospf_default_originate = True


def parse_config(text: str) -> ParsedConfig:
    """Read the commands T2 uses from IOS text (see the module docstring)."""
    parsed = ParsedConfig()
    interface: str | None = None
    in_ospf = False
    for line in text.splitlines():
        if not line.startswith(" "):
            interface = None
            in_ospf = False
        words = line.split()
        if not words or words[0].startswith("!"):
            continue
        if line.startswith(" "):
            if in_ospf:
                _read_ospf_line(parsed, words)
            elif interface is not None and words[:2] == ["ip", "address"] and len(words) == 4:  # noqa: PLR2004
                parsed.addresses[interface] = IPv4Interface(f"{words[2]}/{words[3]}")
            elif (
                interface is not None and words[:2] == ["ip", "access-group"] and words[-1] == "in"
            ):
                parsed.access_groups_in[interface] = words[2]
            continue
        if words[0] == "hostname" and len(words) == 2:  # noqa: PLR2004
            parsed.hostname = words[1]
        elif words[0] == "interface" and len(words) == 2:  # noqa: PLR2004
            interface = words[1]
        elif words[:2] == ["router", "ospf"] and len(words) == 3:  # noqa: PLR2004
            parsed.ospf_processes.append(words[2])
            in_ospf = True
        elif words[:3] == ["ip", "access-list", "extended"] and len(words) == 4:  # noqa: PLR2004
            parsed.acls.add(words[3])
        elif words[:2] == ["ip", "route"] and len(words) == 5:  # noqa: PLR2004
            network = IPv4Network(f"{words[2]}/{words[3]}")
            parsed.static_routes.append((network, IPv4Address(words[4])))
    return parsed


def _config_text(device: str) -> str:
    return (CONFIG_DIR / f"{device}.cfg").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def inventory() -> Inventory:
    return load_inventory(T2_DIR / "inventory.json")


@pytest.fixture(scope="module")
def rules() -> RulesFile:
    return load_rules(T2_DIR / "rules.yaml")


@pytest.fixture(scope="module")
def configs() -> dict[str, ParsedConfig]:
    return {device: parse_config(_config_text(device)) for device in EXPECTED_DEVICES}


def _inventory_interfaces(inv: Inventory) -> dict[str, set[str]]:
    ports: dict[str, set[str]] = {device: set() for device in inv.devices}
    for link in inv.links:
        ports[link.a].add(link.a_if)
        ports[link.b].add(link.b_if)
    for zone in inv.zones:
        ports[zone.device].add(zone.interface)
    return ports


def build_graph(inv: Inventory) -> Graph:
    """Return the inventory as an undirected adjacency map (device to neighbours)."""
    graph: Graph = {device: set() for device in inv.devices}
    for link in inv.links:
        graph[link.a].add(link.b)
        graph[link.b].add(link.a)
    return graph


def shortest_path(
    graph: Graph,
    start: str,
    end: str,
    banned_nodes: frozenset[str] = frozenset(),
    banned_edge: frozenset[str] | None = None,
) -> list[str] | None:
    """Breadth-first search for a shortest path that avoids some nodes and at most one edge."""
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == end:
            path = [node]
            while (step := previous[path[-1]]) is not None:
                path.append(step)
            return path[::-1]
        for neighbour in sorted(graph[node]):
            if neighbour in previous or neighbour in banned_nodes:
                continue
            if banned_edge is not None and frozenset((node, neighbour)) == banned_edge:
                continue
            previous[neighbour] = node
            queue.append(neighbour)
    return None


def two_disjoint_paths(graph: Graph, start: str, end: str) -> tuple[list[str], list[str]] | None:
    """Find two paths from ``start`` to ``end`` that share no device or link except the ends.

    A greedy search: take a shortest path, ban its inner devices (and its link, if it is a direct
    link), and search again. If it returns a pair, the pair really is disjoint, which is all the
    tests need.
    """
    first = shortest_path(graph, start, end)
    if first is None:
        return None
    inner = frozenset(first[1:-1])
    direct = frozenset((start, end)) if len(first) == 2 else None  # noqa: PLR2004
    second = shortest_path(graph, start, end, banned_nodes=inner, banned_edge=direct)
    if second is None:
        return None
    return first, second


def _zone_devices(inv: Inventory) -> dict[str, str]:
    return {zone.name: zone.device for zone in inv.zones}


# ---------------------------------------------------------------- the parser itself


def test_parser_reads_ospf_and_static_routes() -> None:
    text = (
        "hostname r9\n"
        "interface GigabitEthernet0/1\n"
        " ip address 10.9.0.1 255.255.255.252\n"
        " ip access-group ACL_X in\n"
        "!\n"
        "router ospf 7\n"
        " router-id 10.9.250.1\n"
        " passive-interface GigabitEthernet0/2\n"
        " network 10.9.0.0 0.0.0.3 area 0\n"
        " default-information originate\n"
        "!\n"
        "ip route 0.0.0.0 0.0.0.0 192.0.2.1\n"
        "ip access-list extended ACL_X\n"
        " 10 permit ip any any\n"
    )
    parsed = parse_config(text)
    assert parsed.hostname == "r9"
    assert parsed.addresses == {"GigabitEthernet0/1": IPv4Interface("10.9.0.1/30")}
    assert parsed.access_groups_in == {"GigabitEthernet0/1": "ACL_X"}
    assert parsed.acls == {"ACL_X"}
    assert parsed.ospf_processes == ["7"]
    assert parsed.ospf_router_id == IPv4Address("10.9.250.1")
    assert parsed.ospf_passive == {"GigabitEthernet0/2"}
    assert parsed.ospf_default_originate
    assert parsed.ospf_networks == [OspfNetwork(IPv4Address("10.9.0.0"), IPv4Address("0.0.0.3"), 0)]
    assert parsed.static_routes == [(DEFAULT_ROUTE, IPv4Address("192.0.2.1"))]


def test_parser_ignores_lines_outside_their_block() -> None:
    text = (
        "interface GigabitEthernet0/1\n"
        "!\n"
        "ip address 10.9.0.1 255.255.255.0\n"
        "router ospf 1\n"
        "!\n"
        "network 10.9.0.0 0.0.0.255 area 0\n"
    )
    parsed = parse_config(text)
    assert parsed.addresses == {}
    assert parsed.ospf_networks == []


@pytest.mark.parametrize(
    ("statement", "ip", "expected"),
    [
        (("10.2.255.0", "0.0.0.3"), "10.2.255.1", True),
        (("10.2.255.0", "0.0.0.3"), "10.2.255.2", True),
        (("10.2.255.0", "0.0.0.3"), "10.2.255.5", False),
        (("10.2.250.1", HOST_WILDCARD), "10.2.250.1", True),
        (("10.2.250.1", HOST_WILDCARD), "10.2.250.2", False),
        (("10.2.10.0", "0.0.0.255"), "10.2.10.1", True),
    ],
)
def test_ospf_network_wildcard_match(statement: tuple[str, str], ip: str, expected: bool) -> None:
    network = OspfNetwork(IPv4Address(statement[0]), IPv4Address(statement[1]), 0)
    assert network.covers(IPv4Address(ip)) is expected


def test_disjoint_path_search_on_a_square_and_a_chain() -> None:
    square: Graph = {"a": {"b", "c"}, "b": {"a", "d"}, "c": {"a", "d"}, "d": {"b", "c"}}
    assert two_disjoint_paths(square, "a", "d") == (["a", "b", "d"], ["a", "c", "d"])
    chain: Graph = {"a": {"b"}, "b": {"a", "c"}, "c": {"b"}}
    assert two_disjoint_paths(chain, "a", "c") is None
    assert two_disjoint_paths({"a": set(), "b": set()}, "a", "b") is None
    triangle: Graph = {"a": {"b", "c"}, "b": {"a", "c"}, "c": {"a", "b"}}
    assert two_disjoint_paths(triangle, "a", "b") == (["a", "b"], ["a", "c", "b"])


# ---------------------------------------------------------------- files and naming


def test_config_folder_holds_exactly_the_seven_devices() -> None:
    assert sorted(path.name for path in CONFIG_DIR.iterdir()) == sorted(
        f"{device}.cfg" for device in EXPECTED_DEVICES
    )


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_file_starts_with_rancid_header(device: str) -> None:
    assert _config_text(device).splitlines()[0] == RANCID_HEADER


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_file_name_equals_hostname(device: str, configs: dict[str, ParsedConfig]) -> None:
    assert configs[device].hostname == device


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_no_secret_bearing_words(device: str) -> None:
    lowered = _config_text(device).lower()
    for word in FORBIDDEN_WORDS:
        assert word not in lowered, f"{device}.cfg contains '{word}'"


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_interfaces_are_written_in_full(device: str, configs: dict[str, ParsedConfig]) -> None:
    for name in configs[device].addresses:
        assert FULL_INTERFACE_NAME.match(name), f"{device}: {name}"
    for name in configs[device].ospf_passive:
        assert FULL_INTERFACE_NAME.match(name), f"{device}: passive {name}"


# ---------------------------------------------------------------- inventory


def test_inventory_loads_and_lists_the_seven_devices(inventory: Inventory) -> None:
    assert inventory.topology == Topology.T2
    assert inventory.devices == EXPECTED_DEVICES


def test_inventory_links_are_the_spec_links(inventory: Inventory) -> None:
    pairs = [frozenset((link.a, link.b)) for link in inventory.links]
    assert len(pairs) == len(set(pairs))
    assert set(pairs) == SPEC_LINKS


def test_inventory_interfaces_equal_config_interfaces(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    expected = _inventory_interfaces(inventory)
    for device, parsed in configs.items():
        physical = {name for name in parsed.addresses if name != LOOPBACK}
        assert physical == expected[device], device


def test_each_link_is_one_shared_slash_30(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for link in inventory.links:
        a_addr = configs[link.a].addresses[link.a_if]
        b_addr = configs[link.b].addresses[link.b_if]
        assert a_addr.network.prefixlen == 30, link  # noqa: PLR2004
        assert a_addr.network == b_addr.network, link
        assert a_addr.ip != b_addr.ip, link
        assert a_addr.network.subnet_of(LINK_NET), link


def test_link_subnets_are_all_different(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    nets = [configs[link.a].addresses[link.a_if].network for link in inventory.links]
    assert len(set(nets)) == len(nets)


def test_each_zone_gateway_is_dot_one_of_its_cidr(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for zone in inventory.zones:
        address = configs[zone.device].addresses[zone.interface]
        assert address.network == zone.cidr, zone.name
        assert address.ip == zone.cidr.network_address + 1, zone.name


def test_internet_zone_is_the_isp_link(inventory: Inventory) -> None:
    internet = next(zone for zone in inventory.zones if zone.name == INTERNET_ZONE)
    assert internet.cidr == ISP_NET
    assert internet.device == "edge"


def test_zone_placement_follows_the_spec(inventory: Inventory) -> None:
    assert _zone_devices(inventory) == {
        "internet": "edge",
        "guest": "floor1",
        "printer": "floor1",
        "staff": "floor2",
        "payroll": "dc",
        "dns": "dc",
        "mgmt": "mgmt",
    }


def test_each_router_has_its_own_loopback(configs: dict[str, ParsedConfig]) -> None:
    for number, device in enumerate(EXPECTED_DEVICES, start=1):
        loopback = configs[device].addresses[LOOPBACK]
        assert loopback.network.prefixlen == 32, device  # noqa: PLR2004
        assert loopback.ip == IPv4Address(f"10.2.250.{number}"), device
        assert loopback.ip in LOOPBACK_NET, device


def test_acls_are_defined_and_applied_inbound_on_their_zone(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    zones = {zone.name: zone for zone in inventory.zones}
    for acl, (device, zone_name) in ACL_PLACEMENT.items():
        assert acl in configs[device].acls, f"{acl} not defined on {device}"
        interface = zones[zone_name].interface
        assert configs[device].access_groups_in.get(interface) == acl, acl


def test_every_applied_acl_is_defined(configs: dict[str, ParsedConfig]) -> None:
    for device, parsed in configs.items():
        for interface, acl in parsed.access_groups_in.items():
            assert acl in parsed.acls, f"{device} {interface}: {acl} is applied but not defined"


def test_acls_exist_only_on_floor1(configs: dict[str, ParsedConfig]) -> None:
    holders = {device for device, parsed in configs.items() if parsed.acls}
    assert holders == {"floor1"}


# ---------------------------------------------------------------- OSPF design


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_one_ospf_process_with_router_id_equal_to_the_loopback(
    device: str, configs: dict[str, ParsedConfig]
) -> None:
    parsed = configs[device]
    assert parsed.ospf_processes == ["1"], device
    assert parsed.ospf_router_id == parsed.addresses[LOOPBACK].ip, device


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_every_ospf_network_statement_is_area_0(
    device: str, configs: dict[str, ParsedConfig]
) -> None:
    assert configs[device].ospf_networks, device
    for statement in configs[device].ospf_networks:
        assert statement.area == OSPF_AREA, (device, statement)


def _covered(parsed: ParsedConfig, interface: str) -> bool:
    ip = parsed.addresses[interface].ip
    return any(statement.covers(ip) for statement in parsed.ospf_networks)


def test_every_link_end_is_covered_by_ospf(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for link in inventory.links:
        assert _covered(configs[link.a], link.a_if), (link.a, link.a_if)
        assert _covered(configs[link.b], link.b_if), (link.b, link.b_if)


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_every_loopback_is_covered_by_ospf(device: str, configs: dict[str, ParsedConfig]) -> None:
    assert _covered(configs[device], LOOPBACK), device


def test_every_internal_zone_is_in_ospf_and_passive(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for zone in inventory.zones:
        if zone.name == INTERNET_ZONE:
            continue
        parsed = configs[zone.device]
        assert _covered(parsed, zone.interface), zone.name
        assert zone.interface in parsed.ospf_passive, zone.name


def test_the_isp_link_is_not_in_ospf(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    internet = next(zone for zone in inventory.zones if zone.name == INTERNET_ZONE)
    assert not _covered(configs[internet.device], internet.interface)


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_every_ospf_statement_matches_an_interface(
    device: str, configs: dict[str, ParsedConfig]
) -> None:
    parsed = configs[device]
    for statement in parsed.ospf_networks:
        assert any(statement.covers(addr.ip) for addr in parsed.addresses.values()), (
            device,
            statement,
        )


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_passive_interfaces_exist(device: str, configs: dict[str, ParsedConfig]) -> None:
    parsed = configs[device]
    assert parsed.ospf_passive <= set(parsed.addresses), device


def test_only_edge_has_a_static_route_and_it_is_the_isp_default(
    configs: dict[str, ParsedConfig],
) -> None:
    for device, parsed in configs.items():
        if device == "edge":
            assert parsed.static_routes == [(DEFAULT_ROUTE, ISP_NEXT_HOP)]
        else:
            assert parsed.static_routes == [], device


def test_only_edge_originates_the_default_route(configs: dict[str, ParsedConfig]) -> None:
    originators = {device for device, parsed in configs.items() if parsed.ospf_default_originate}
    assert originators == {"edge"}


# ---------------------------------------------------------------- rules and paths


@pytest.mark.parametrize("topology", ["T1", "T2"])
def test_rules_file_loads_and_matches_its_inventory(topology: str) -> None:
    folder = NETWORKS_DIR / topology
    rules = load_rules(folder / "rules.yaml")
    inventory = load_inventory(folder / "inventory.json")
    assert rules.topology == Topology(topology)
    check_rules_against_inventory(rules, inventory)


@pytest.mark.parametrize("topology", ["T1", "T2"])
def test_rules_follow_the_spec_table(topology: str) -> None:
    rules = load_rules(NETWORKS_DIR / topology / "rules.yaml")
    table = {
        RuleId.R1: ("guest", "payroll", ("https",), Expect.DENY, 3, True),
        RuleId.R2: ("guest", "internet", ("http", "https"), Expect.ALLOW, 1, False),
        RuleId.R3: ("staff", "dns", ("dns",), Expect.ALLOW, 3, True),
        RuleId.R4: ("staff", "payroll", ("https",), Expect.ALLOW, 2, True),
        RuleId.R5: ("printer", "staff", (), Expect.DENY, 2, False),
        RuleId.R6: ("mgmt", None, ("ssh",), Expect.ALLOW, 3, True),
    }
    for rule_id, (src, dst, apps, expect, priority, protected) in table.items():
        rule = rules.by_id(rule_id)
        assert (rule.src, rule.dst) == (src, dst), rule_id
        assert tuple(str(app) for app in rule.apps) == apps, rule_id
        assert (rule.expect, rule.priority, rule.protected) == (expect, priority, protected)


@pytest.mark.parametrize("topology", ["T1", "T2"])
def test_rule_addresses_follow_the_address_plan(topology: str) -> None:
    x = topology[1]
    rules = load_rules(NETWORKS_DIR / topology / "rules.yaml")
    inventory = load_inventory(NETWORKS_DIR / topology / "inventory.json")
    assert [str(ip) for ip in rules.by_id(RuleId.R1).dst_ips] == [f"10.{x}.200.10"]
    assert [str(ip) for ip in rules.by_id(RuleId.R2).dst_ips] == ["198.51.100.10"]
    assert [str(ip) for ip in rules.by_id(RuleId.R3).dst_ips] == [f"10.{x}.201.53"]
    assert [str(ip) for ip in rules.by_id(RuleId.R4).dst_ips] == [f"10.{x}.200.10"]
    assert [str(ip) for ip in rules.by_id(RuleId.R5).dst_ips] == [f"10.{x}.20.0/24"]
    r6 = rules.by_id(RuleId.R6)
    assert r6.dst_devices == inventory.devices
    assert [str(ip) for ip in r6.dst_ips] == [
        f"10.{x}.250.{n}" for n in range(1, len(inventory.devices) + 1)
    ]


def test_r6_addresses_are_the_router_loopbacks(
    rules: RulesFile, configs: dict[str, ParsedConfig]
) -> None:
    r6 = rules.by_id(RuleId.R6)
    assert r6.dst_devices is not None
    for device, ip in zip(r6.dst_devices, r6.dst_ips, strict=True):
        assert configs[device].addresses[LOOPBACK].ip == ip, device


def _zone_rules(rules: RulesFile) -> list[RuleId]:
    return [rule.id for rule in rules.rules if rule.dst is not None]


@pytest.mark.parametrize("rule_id", [RuleId.R1, RuleId.R2, RuleId.R3, RuleId.R4, RuleId.R5])
def test_zone_rule_has_two_disjoint_paths_one_per_core(
    rule_id: RuleId, rules: RulesFile, inventory: Inventory
) -> None:
    assert rule_id in _zone_rules(rules)
    rule = rules.by_id(rule_id)
    devices = _zone_devices(inventory)
    assert rule.dst is not None
    graph = build_graph(inventory)
    pair = two_disjoint_paths(graph, devices[rule.src], devices[rule.dst])
    assert pair is not None, rule_id
    first, second = pair
    assert not set(first[1:-1]) & set(second[1:-1]), rule_id
    inner_cores = {node for path in pair for node in path[1:-1] if node in CORES}
    assert inner_cores == set(CORES), (rule_id, pair)


def test_mgmt_is_single_homed_to_core1(inventory: Inventory) -> None:
    assert build_graph(inventory)["mgmt"] == {"core1"}


@pytest.mark.parametrize("device", [d for d in EXPECTED_DEVICES if d not in {"mgmt", "core1"}])
def test_r6_has_two_disjoint_paths_beyond_core1(
    device: str, rules: RulesFile, inventory: Inventory
) -> None:
    r6 = rules.by_id(RuleId.R6)
    assert r6.dst_devices is not None
    assert device in r6.dst_devices
    pair = two_disjoint_paths(build_graph(inventory), "core1", device)
    assert pair is not None, device
    first, second = pair
    assert not set(first[1:-1]) & set(second[1:-1]), device
    assert "core2" in {node for path in pair for node in path}, (device, pair)
