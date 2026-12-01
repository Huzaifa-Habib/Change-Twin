"""Static checks of lab network T1 (``networks/T1``). They need no Batfish.

The configs are read with a small line parser written for these tests only. It understands just
the commands T1 uses (``hostname``, ``interface``, ``ip address``, ``ip access-group`` and
``ip access-list extended``). The real block parser is ``changetwin/ios_blocks.py`` (Phase 2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

import pytest

from changetwin.schema import Inventory, Topology, load_inventory

T1_DIR = Path(__file__).resolve().parents[2] / "networks" / "T1"
CONFIG_DIR = T1_DIR / "configs"
EXPECTED_DEVICES = ("edge", "core", "dc", "acc", "mgmt")
RANCID_HEADER = "!RANCID-CONTENT-TYPE: cisco"
LOOPBACK = "Loopback0"
LOOPBACK_NET = IPv4Network("10.1.250.0/24")
LINK_NET = IPv4Network("10.1.255.0/24")
ISP_NET = IPv4Network("203.0.113.0/30")
FORBIDDEN_WORDS = ("password", "secret", "community")
FULL_INTERFACE_NAME = re.compile(r"^(GigabitEthernet\d+/\d+|Loopback\d+)$")
ACL_PLACEMENT = {"GUEST_IN": ("edge", "guest"), "PRINTER_IN": ("edge", "printer")}


@dataclass
class ParsedConfig:
    """What the test parser reads from one config file."""

    hostname: str | None = None
    addresses: dict[str, IPv4Interface] = field(default_factory=dict)
    access_groups_in: dict[str, str] = field(default_factory=dict)
    acls: set[str] = field(default_factory=set)


def parse_config(text: str) -> ParsedConfig:
    """Read hostname, interface addresses, inbound ACLs and ACL names from IOS text."""
    parsed = ParsedConfig()
    current: str | None = None
    for line in text.splitlines():
        if not line.startswith(" "):
            current = None
        words = line.split()
        if not words or words[0].startswith("!"):
            continue
        if words[0] == "hostname" and len(words) == 2:  # noqa: PLR2004
            parsed.hostname = words[1]
        elif words[0] == "interface" and len(words) == 2:  # noqa: PLR2004
            current = words[1]
        elif words[:3] == ["ip", "access-list", "extended"] and len(words) == 4:  # noqa: PLR2004
            parsed.acls.add(words[3])
        elif current is not None and words[:2] == ["ip", "address"] and len(words) == 4:  # noqa: PLR2004
            parsed.addresses[current] = IPv4Interface(f"{words[2]}/{words[3]}")
        elif current is not None and words[:2] == ["ip", "access-group"] and words[-1] == "in":
            parsed.access_groups_in[current] = words[2]
    return parsed


def _config_text(device: str) -> str:
    return (CONFIG_DIR / f"{device}.cfg").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def inventory() -> Inventory:
    return load_inventory(T1_DIR / "inventory.json")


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


# ---------------------------------------------------------------- the parser itself


def test_parser_reads_one_interface_block() -> None:
    text = (
        "hostname r9\n"
        "interface GigabitEthernet0/1\n"
        " ip address 10.9.0.1 255.255.255.0\n"
        " ip access-group ACL_X in\n"
        "!\n"
        "ip access-list extended ACL_X\n"
        " 10 permit ip any any\n"
    )
    parsed = parse_config(text)
    assert parsed.hostname == "r9"
    assert parsed.addresses == {"GigabitEthernet0/1": IPv4Interface("10.9.0.1/24")}
    assert parsed.access_groups_in == {"GigabitEthernet0/1": "ACL_X"}
    assert parsed.acls == {"ACL_X"}


def test_parser_ignores_address_lines_outside_an_interface() -> None:
    parsed = parse_config("interface GigabitEthernet0/1\n!\nip address 10.9.0.1 255.255.255.0\n")
    assert parsed.addresses == {}


# ---------------------------------------------------------------- files and naming


def test_config_folder_holds_exactly_the_five_devices() -> None:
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


# ---------------------------------------------------------------- inventory


def test_inventory_loads_and_lists_the_five_devices(inventory: Inventory) -> None:
    assert inventory.topology == Topology.T1
    assert inventory.devices == EXPECTED_DEVICES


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
    internet = next(zone for zone in inventory.zones if zone.name == "internet")
    assert internet.cidr == ISP_NET
    assert internet.device == "edge"


def test_each_router_has_its_own_loopback(configs: dict[str, ParsedConfig]) -> None:
    for number, device in enumerate(EXPECTED_DEVICES, start=1):
        loopback = configs[device].addresses[LOOPBACK]
        assert loopback.network.prefixlen == 32, device  # noqa: PLR2004
        assert loopback.ip == IPv4Address(f"10.1.250.{number}"), device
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
