"""Static checks of lab network T3 (``networks/T3``). They need no Batfish.

T3 is a head office and a branch joined by one WAN /30. OSPF runs separately at each site and
static routes cross the WAN (PROJECT_SPEC section 2). The configs are read with a small line parser
written for these tests only. It understands just the commands T3 uses (``hostname``,
``interface``, ``ip address``, ``ip access-group``, ``ip access-list extended``, ``router ospf``
with ``router-id``/``network``/``passive-interface``/``redistribute static subnets``/
``default-information originate``, and ``ip route``). The real block parser is
``changetwin/ios_blocks.py`` (Phase 2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

import pytest

from changetwin.schema import (
    Inventory,
    RuleId,
    RulesFile,
    Topology,
    check_rules_against_inventory,
    load_inventory,
    load_rules,
)

T3_DIR = Path(__file__).resolve().parents[2] / "networks" / "T3"
CONFIG_DIR = T3_DIR / "configs"
HQ_DEVICES = ("hq-edge", "hq-core", "hq-dc", "hq-mgmt", "wan-hq")
BRANCH_DEVICES = ("wan-br", "br-core", "br-acc")
EXPECTED_DEVICES = HQ_DEVICES + BRANCH_DEVICES
RANCID_HEADER = "!RANCID-CONTENT-TYPE: cisco"
LOOPBACK = "Loopback0"
LOOPBACK_NET = IPv4Network("10.3.250.0/24")
LINK_NET = IPv4Network("10.3.255.0/24")
ISP_NET = IPv4Network("203.0.113.0/30")
ISP_NEXT_HOP = IPv4Address("203.0.113.2")
DEFAULT_ROUTE = IPv4Network("0.0.0.0/0")
HOST_WILDCARD = str(IPv4Address(0))  # the OSPF wildcard 0.0.0.0, which matches one address
WAN_LINK = ("wan-hq", "GigabitEthernet0/1", "wan-br", "GigabitEthernet0/1")
FORBIDDEN_WORDS = ("password", "secret", "community")
FULL_INTERFACE_NAME = re.compile(r"^(GigabitEthernet\d+/\d+|Loopback\d+)$")
ACL_PLACEMENT = {"GUEST_IN": ("br-acc", "guest"), "PRINTER_IN": ("br-acc", "printer")}
INTERNET_ZONE = "internet"


@dataclass
class ParsedConfig:
    """What the test parser reads from one config file."""

    hostname: str | None = None
    addresses: dict[str, IPv4Interface] = field(default_factory=dict)
    access_groups_in: dict[str, str] = field(default_factory=dict)
    acls: set[str] = field(default_factory=set)
    ospf_processes: set[str] = field(default_factory=set)
    router_id: IPv4Address | None = None
    ospf_networks: list[tuple[IPv4Network, str]] = field(default_factory=list)
    passive: set[str] = field(default_factory=set)
    redistribute_static_subnets: bool = False
    default_information_originate: bool = False
    static_routes: list[tuple[IPv4Network, IPv4Address]] = field(default_factory=list)


def wildcard_network(address: str, wildcard: str) -> IPv4Network:
    """Turn an OSPF ``network <address> <wildcard>`` pair into a network.

    ``ipaddress`` reads ``/0.0.0.0`` as a netmask (``/0``), not as a host wildcard, so the prefix
    length is computed here from the count of wildcard bits.
    """
    bits = int(IPv4Address(wildcard))
    if bits & (bits + 1):
        msg = f"wildcard {wildcard} is not contiguous"
        raise ValueError(msg)
    return IPv4Network(f"{address}/{32 - bits.bit_length()}")


def _parse_ospf_line(parsed: ParsedConfig, words: list[str]) -> None:
    if words[0] == "router-id" and len(words) == 2:  # noqa: PLR2004
        parsed.router_id = IPv4Address(words[1])
    elif words[0] == "network" and len(words) == 5 and words[3] == "area":  # noqa: PLR2004
        parsed.ospf_networks.append((wildcard_network(words[1], words[2]), words[4]))
    elif words[0] == "passive-interface" and len(words) == 2:  # noqa: PLR2004
        parsed.passive.add(words[1])
    elif words == ["redistribute", "static", "subnets"]:
        parsed.redistribute_static_subnets = True
    elif words == ["default-information", "originate"]:
        parsed.default_information_originate = True


def parse_config(text: str) -> ParsedConfig:
    """Read the commands T3 uses from IOS text (see the module docstring)."""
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
        if words[0] == "hostname" and len(words) == 2:  # noqa: PLR2004
            parsed.hostname = words[1]
        elif words[0] == "interface" and len(words) == 2:  # noqa: PLR2004
            interface = words[1]
        elif words[:2] == ["router", "ospf"] and len(words) == 3:  # noqa: PLR2004
            parsed.ospf_processes.add(words[2])
            in_ospf = True
        elif words[:3] == ["ip", "access-list", "extended"] and len(words) == 4:  # noqa: PLR2004
            parsed.acls.add(words[3])
        elif words[:2] == ["ip", "route"] and len(words) == 5:  # noqa: PLR2004
            route = IPv4Network(f"{words[2]}/{words[3]}")
            parsed.static_routes.append((route, IPv4Address(words[4])))
        elif in_ospf:
            _parse_ospf_line(parsed, words)
        elif interface is not None and words[:2] == ["ip", "address"] and len(words) == 4:  # noqa: PLR2004
            parsed.addresses[interface] = IPv4Interface(f"{words[2]}/{words[3]}")
        elif interface is not None and words[:2] == ["ip", "access-group"] and words[-1] == "in":
            parsed.access_groups_in[interface] = words[2]
    return parsed


def _config_text(device: str) -> str:
    return (CONFIG_DIR / f"{device}.cfg").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def inventory() -> Inventory:
    return load_inventory(T3_DIR / "inventory.json")


@pytest.fixture(scope="module")
def rules() -> RulesFile:
    return load_rules(T3_DIR / "rules.yaml")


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


def _covered_by_ospf(parsed: ParsedConfig, address: IPv4Address) -> bool:
    return any(address in network for network, _area in parsed.ospf_networks)


def _is_wan(device: str, interface: str) -> bool:
    return (device, interface) in {(WAN_LINK[0], WAN_LINK[1]), (WAN_LINK[2], WAN_LINK[3])}


def _branch_networks(inv: Inventory, configs: dict[str, ParsedConfig]) -> set[IPv4Network]:
    """Every subnet that lives behind wan-br: branch zones, branch links and branch loopbacks."""
    nets = {zone.cidr for zone in inv.zones if zone.device in BRANCH_DEVICES}
    for link in inv.links:
        if link.a in BRANCH_DEVICES and link.b in BRANCH_DEVICES:
            nets.add(configs[link.a].addresses[link.a_if].network)
    nets |= {configs[device].addresses[LOOPBACK].network for device in BRANCH_DEVICES}
    return nets


# ---------------------------------------------------------------- the parser itself


def test_parser_reads_interfaces_acls_ospf_and_static_routes() -> None:
    text = (
        "hostname r9\n"
        "interface GigabitEthernet0/1\n"
        " ip address 10.9.0.1 255.255.255.0\n"
        " ip access-group ACL_X in\n"
        "!\n"
        "ip access-list extended ACL_X\n"
        " 10 permit ip any any\n"
        "router ospf 7\n"
        " router-id 10.9.250.1\n"
        " passive-interface GigabitEthernet0/1\n"
        " redistribute static subnets\n"
        " network 10.9.0.0 0.0.0.255 area 0\n"
        " default-information originate\n"
        "!\n"
        "ip route 0.0.0.0 0.0.0.0 10.9.0.2\n"
    )
    parsed = parse_config(text)
    assert parsed.hostname == "r9"
    assert parsed.addresses == {"GigabitEthernet0/1": IPv4Interface("10.9.0.1/24")}
    assert parsed.access_groups_in == {"GigabitEthernet0/1": "ACL_X"}
    assert parsed.acls == {"ACL_X"}
    assert parsed.ospf_processes == {"7"}
    assert parsed.router_id == IPv4Address("10.9.250.1")
    assert parsed.passive == {"GigabitEthernet0/1"}
    assert parsed.redistribute_static_subnets
    assert parsed.default_information_originate
    assert parsed.ospf_networks == [(IPv4Network("10.9.0.0/24"), "0")]
    assert parsed.static_routes == [(DEFAULT_ROUTE, IPv4Address("10.9.0.2"))]


def test_parser_ignores_address_lines_outside_an_interface() -> None:
    parsed = parse_config("interface GigabitEthernet0/1\n!\nip address 10.9.0.1 255.255.255.0\n")
    assert parsed.addresses == {}


def test_parser_ignores_ospf_lines_outside_router_ospf() -> None:
    parsed = parse_config("router ospf 1\n!\n network 10.9.0.0 0.0.0.255 area 0\n")
    assert parsed.ospf_networks == []


@pytest.mark.parametrize(
    ("address", "wildcard", "expected"),
    [
        ("10.3.250.1", HOST_WILDCARD, "10.3.250.1/32"),
        ("10.3.255.0", "0.0.0.3", "10.3.255.0/30"),
        ("10.3.10.0", "0.0.0.255", "10.3.10.0/24"),
    ],
)
def test_wildcard_network(address: str, wildcard: str, expected: str) -> None:
    assert wildcard_network(address, wildcard) == IPv4Network(expected)


def test_wildcard_network_rejects_a_non_contiguous_wildcard() -> None:
    with pytest.raises(ValueError, match="not contiguous"):
        wildcard_network("10.3.0.0", "0.0.1.1")


# ---------------------------------------------------------------- files and naming


def test_config_folder_holds_exactly_the_eight_devices() -> None:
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


# ---------------------------------------------------------------- inventory and rules


def test_inventory_loads_and_lists_the_eight_devices(inventory: Inventory) -> None:
    assert inventory.topology == Topology.T3
    assert inventory.devices == EXPECTED_DEVICES


def test_rules_load_and_match_the_inventory(rules: RulesFile, inventory: Inventory) -> None:
    assert rules.topology == Topology.T3
    check_rules_against_inventory(rules, inventory)


def test_r6_targets_every_router_loopback(
    rules: RulesFile, inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    r6 = rules.by_id(RuleId.R6)
    assert r6.dst_devices == inventory.devices
    assert r6.dst_ips == tuple(
        configs[device].addresses[LOOPBACK].ip for device in EXPECTED_DEVICES
    )


def test_zone_rule_addresses_lie_in_their_zone(rules: RulesFile, inventory: Inventory) -> None:
    zones = {zone.name: zone.cidr for zone in inventory.zones}
    for rule in rules.rules:
        if rule.dst is None or rule.dst == INTERNET_ZONE:
            continue
        for ip in rule.dst_ips:
            target = ip if isinstance(ip, IPv4Network) else IPv4Network(ip)
            assert target.subnet_of(zones[rule.dst]), rule.id


def test_internet_test_host_is_outside_every_lab_subnet(rules: RulesFile) -> None:
    r2 = rules.by_id(RuleId.R2)
    assert r2.dst_ips == (IPv4Address("198.51.100.10"),)
    assert not any(isinstance(ip, IPv4Network) for ip in r2.dst_ips)
    assert all(not IPv4Network(ip).subnet_of(IPv4Network("10.0.0.0/8")) for ip in r2.dst_ips)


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


def test_internet_zone_is_the_isp_link_on_hq_edge(inventory: Inventory) -> None:
    internet = next(zone for zone in inventory.zones if zone.name == INTERNET_ZONE)
    assert internet.cidr == ISP_NET
    assert internet.device == "hq-edge"


def test_each_router_has_its_own_loopback(configs: dict[str, ParsedConfig]) -> None:
    for number, device in enumerate(EXPECTED_DEVICES, start=1):
        loopback = configs[device].addresses[LOOPBACK]
        assert loopback.network.prefixlen == 32, device  # noqa: PLR2004
        assert loopback.ip == IPv4Address(f"10.3.250.{number}"), device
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


# ---------------------------------------------------------------- sites and the WAN


def test_wan_slash_30_is_the_only_link_between_the_sites(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    assert set(HQ_DEVICES) | set(BRANCH_DEVICES) == set(inventory.devices)
    assert not set(HQ_DEVICES) & set(BRANCH_DEVICES)
    crossing = [
        (link.a, link.a_if, link.b, link.b_if)
        for link in inventory.links
        if (link.a in HQ_DEVICES) != (link.b in HQ_DEVICES)
    ]
    assert crossing == [WAN_LINK]
    wan = configs[WAN_LINK[0]].addresses[WAN_LINK[1]].network
    assert wan.prefixlen == 30  # noqa: PLR2004
    assert wan == configs[WAN_LINK[2]].addresses[WAN_LINK[3]].network


def test_every_zone_sits_at_its_spec_site(inventory: Inventory) -> None:
    sites = {zone.name: zone.device in HQ_DEVICES for zone in inventory.zones}
    assert sites == {
        "internet": True,
        "payroll": True,
        "dns": True,
        "mgmt": True,
        "guest": False,
        "staff": False,
        "printer": False,
    }


# ---------------------------------------------------------------- OSPF


@pytest.mark.parametrize("device", EXPECTED_DEVICES)
def test_one_ospf_process_in_area_0_with_the_loopback_as_router_id(
    device: str, configs: dict[str, ParsedConfig]
) -> None:
    parsed = configs[device]
    assert parsed.ospf_processes == {"1"}, device
    assert parsed.router_id == parsed.addresses[LOOPBACK].ip, device
    assert {area for _net, area in parsed.ospf_networks} == {"0"}, device


def test_ospf_covers_every_site_link_and_loopback_but_not_the_wan(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for link in inventory.links:
        for device, interface in ((link.a, link.a_if), (link.b, link.b_if)):
            covered = _covered_by_ospf(configs[device], configs[device].addresses[interface].ip)
            assert covered != _is_wan(device, interface), (device, interface)
    for device in EXPECTED_DEVICES:
        assert _covered_by_ospf(configs[device], configs[device].addresses[LOOPBACK].ip), device


def test_ospf_advertises_every_internal_zone_as_passive_and_never_the_isp(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    for zone in inventory.zones:
        parsed = configs[zone.device]
        gateway = parsed.addresses[zone.interface].ip
        if zone.name == INTERNET_ZONE:
            assert not _covered_by_ospf(parsed, gateway)
            assert zone.interface not in parsed.passive
        else:
            assert _covered_by_ospf(parsed, gateway), zone.name
            assert zone.interface in parsed.passive, zone.name


def test_ospf_network_statements_match_a_real_interface(configs: dict[str, ParsedConfig]) -> None:
    for device, parsed in configs.items():
        own = {address.network for address in parsed.addresses.values()}
        for network, _area in parsed.ospf_networks:
            assert network in own, f"{device}: network {network} matches no interface subnet"


def test_passive_interfaces_exist(configs: dict[str, ParsedConfig]) -> None:
    for device, parsed in configs.items():
        assert parsed.passive <= set(parsed.addresses), device


# ---------------------------------------------------------------- static routes and redistribution


def test_static_routes_exist_only_on_hq_edge_and_the_wan_routers(
    configs: dict[str, ParsedConfig],
) -> None:
    with_statics = {device for device, parsed in configs.items() if parsed.static_routes}
    assert with_statics == {"hq-edge", "wan-hq", "wan-br"}


def test_hq_edge_has_a_default_to_the_isp_and_originates_it(
    configs: dict[str, ParsedConfig],
) -> None:
    parsed = configs["hq-edge"]
    assert parsed.static_routes == [(DEFAULT_ROUTE, ISP_NEXT_HOP)]
    assert parsed.default_information_originate
    assert not parsed.redistribute_static_subnets


def test_wan_hq_routes_every_branch_subnet_and_loopback_over_the_wan(
    inventory: Inventory, configs: dict[str, ParsedConfig]
) -> None:
    next_hop = configs[WAN_LINK[2]].addresses[WAN_LINK[3]].ip
    routes = configs["wan-hq"].static_routes
    assert {hop for _net, hop in routes} == {next_hop}
    assert {net for net, _hop in routes} == _branch_networks(inventory, configs)
    assert len(routes) == len(_branch_networks(inventory, configs))


def test_wan_br_has_only_a_default_route_to_wan_hq(configs: dict[str, ParsedConfig]) -> None:
    wan_hq_ip = configs[WAN_LINK[0]].addresses[WAN_LINK[1]].ip
    assert configs["wan-br"].static_routes == [(DEFAULT_ROUTE, wan_hq_ip)]


def test_both_wan_routers_redistribute_static_routes_into_their_site(
    configs: dict[str, ParsedConfig],
) -> None:
    for device in ("wan-hq", "wan-br"):
        assert configs[device].redistribute_static_subnets, device
    redistributing = {d for d, parsed in configs.items() if parsed.redistribute_static_subnets}
    assert redistributing == {"wan-hq", "wan-br"}


def test_wan_br_originates_the_default_into_branch_ospf(configs: dict[str, ParsedConfig]) -> None:
    # Batfish showed that redistribute static subnets alone does not carry wan-br's static default
    # (see networks/T3/README.md); default-information originate is what puts it into branch OSPF.
    originating = {d for d, parsed in configs.items() if parsed.default_information_originate}
    assert originating == {"hq-edge", "wan-br"}
