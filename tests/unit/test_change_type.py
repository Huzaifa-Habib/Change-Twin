"""Unit, module, functional and property tests for :mod:`changetwin.change_type` (Phase 2 task 12).

No Batfish is needed. The functional tests run on the five demo cases and the three lab networks.
"""

from __future__ import annotations

import ast
import hashlib
import logging
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import change_type
from changetwin.change_type import (
    MAX_LISTED_FINDINGS,
    BlockRef,
    LineClass,
    ScopeFinding,
    classify_change,
    classify_line,
    classify_snapshots,
    derive_change_type,
)
from changetwin.errors import ChangeTwinError, ConfigTextError, OutOfScopeChangeError
from changetwin.ios_blocks import BlockKind, ParsedConfig, parse_config, read_snapshot
from changetwin.schema import ChangeType, load_case

ROOT = Path(__file__).parents[2]
MODULE_FILE = Path(change_type.__file__)
DEMO = ROOT / "cases" / "demo"
NETWORKS = ROOT / "networks"
EDGE = "configs/edge.cfg"
CORE = "configs/core.cfg"
MAX_MESSAGE_CHARS = 2_000
MAX_SECONDS = 5.0
"""Generous bound for one classification of a 1 MB line; linear work takes milliseconds."""

BASE = (
    "!RANCID-CONTENT-TYPE: cisco\n"
    "hostname edge\n"
    "!\n"
    "interface GigabitEthernet0/1\n"
    " description guest\n"
    " ip address 10.1.10.1 255.255.255.0\n"
    " ip access-group GUEST_IN in\n"
    " no shutdown\n"
    "!\n"
    "ip access-list extended GUEST_IN\n"
    " 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255\n"
    " 20 permit tcp 10.1.10.0 0.0.0.255 any eq 443\n"
    "!\n"
    "router ospf 1\n"
    " router-id 10.1.250.1\n"
    " network 10.1.10.0 0.0.0.255 area 0\n"
    "!\n"
    "ip route 0.0.0.0 0.0.0.0 203.0.113.2\n"
    "!\n"
    "end\n"
)


def snap(text: str, file: str = EDGE) -> dict[str, ParsedConfig]:
    """Return a one-file snapshot."""
    return {file: parse_config(text, file)}


def changed(
    old_part: str, new_part: str
) -> tuple[dict[str, ParsedConfig], dict[str, ParsedConfig]]:
    """Return (old, new) snapshots of BASE with one text replaced."""
    assert old_part in BASE
    return snap(BASE), snap(BASE.replace(old_part, new_part, 1))


def appended(extra: str) -> tuple[dict[str, ParsedConfig], dict[str, ParsedConfig]]:
    """Return (old, new) snapshots where the new one has ``extra`` blocks before ``end``."""
    return changed("end\n", extra + "!\nend\n")


def refused(old: dict[str, ParsedConfig], new: dict[str, ParsedConfig]) -> str:
    """Return the message of the OutOfScopeChangeError that classify_change raises."""
    with pytest.raises(OutOfScopeChangeError) as info:
        classify_change(old, new)
    return str(info.value)


def sha256_tree(root: Path) -> dict[str, str]:
    """Return the SHA-256 of every file under root."""
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# ---------------------------------------------------------------- module and architecture


def test_public_names_exist_and_are_documented() -> None:
    assert change_type.__doc__
    for name in change_type.__all__:
        value = getattr(change_type, name)
        if callable(value):
            assert value.__doc__, f"{name} has no docstring"


def test_module_imports_only_stdlib_and_m1_formats() -> None:
    """Architecture: no api/, web/, ml/, tools/ or Batfish import."""
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    outside = {
        module
        for module in imported
        if module.split(".")[0] not in sys.stdlib_module_names and module != "__future__"
    }
    assert outside == {
        "changetwin.errors",
        "changetwin.ios_blocks",
        "changetwin.masking",
        "changetwin.schema",
    }


def test_module_has_no_eval_exec_or_print() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert not names & {"eval", "exec", "print", "compile", "__import__"}


def test_error_is_a_changetwin_error() -> None:
    assert issubclass(OutOfScopeChangeError, ChangeTwinError)


# ---------------------------------------------------------------- classify_line

ACL = LineClass.ACL
ROUTE = LineClass.ROUTE
NEUTRAL = LineClass.NEUTRAL
OOS = LineClass.OUT_OF_SCOPE
UNKNOWN = LineClass.UNKNOWN
NAMED = "ip access-list extended GUEST_IN"
OSPF = "router ospf 1"
GI = "interface GigabitEthernet0/1"

LINE_CASES: list[tuple[BlockKind, str, str, LineClass]] = [
    # ACL blocks
    (BlockKind.ACL, NAMED, NAMED, ACL),
    (BlockKind.ACL, NAMED, " 10 permit ip any any", ACL),
    (BlockKind.ACL, NAMED, " deny ip any any log", ACL),
    (BlockKind.ACL, NAMED, " remark guest must not reach payroll", ACL),
    (BlockKind.ACL, NAMED, " 5 REMARK upper case", ACL),
    (BlockKind.ACL, NAMED, " !", NEUTRAL),
    (BlockKind.ACL, NAMED, " evaluate REFLECTED", UNKNOWN),
    (BlockKind.ACL, NAMED, " 10", UNKNOWN),
    (BlockKind.ACL, NAMED, " ip nat inside source static 1.1.1.1 2.2.2.2", OOS),
    (BlockKind.ACL, "ip access-list extended A B", "ip access-list extended A B", UNKNOWN),
    (BlockKind.ACL, "access-list 10", "access-list 10 permit 10.0.0.0 0.255.255.255", ACL),
    (BlockKind.ACL, "access-list 199", "access-list 199 deny ip any any", ACL),
    (BlockKind.ACL, "access-list 1300", "access-list 1300 remark x", ACL),
    (BlockKind.ACL, "access-list 2699", "access-list 2699 permit any", ACL),
    (BlockKind.ACL, "access-list 10", "access-list 10 dynamic X permit ip any any", UNKNOWN),
    (BlockKind.ACL, "access-list 10", "access-list 10", UNKNOWN),
    (BlockKind.ACL, "access-list 700", "access-list 700 permit 0000.1111.2222", UNKNOWN),
    (BlockKind.ACL, "access-list 200", "access-list 200 permit 0x0800 0x0000", UNKNOWN),
    (BlockKind.ACL, "access-list 0", "access-list 0 permit any", UNKNOWN),
    (BlockKind.ACL, "access-list 10", " permit any", UNKNOWN),
    (
        BlockKind.ROUTING,
        "ip route 1.1.1.1 255.255.255.255 2.2.2.2",
        " network 1.0.0.0 0.0.0.0 area 0",
        UNKNOWN,
    ),
    (BlockKind.ACL, "access-list " + "1" * 5000, "access-list 1 permit any", UNKNOWN),
    # routing blocks
    (BlockKind.ROUTING, OSPF, OSPF, ROUTE),
    (BlockKind.ROUTING, OSPF, " network 10.1.10.0 0.0.0.255 area 0", ROUTE),
    (BlockKind.ROUTING, OSPF, " passive-interface GigabitEthernet0/1", ROUTE),
    (BlockKind.ROUTING, OSPF, " no passive-interface GigabitEthernet0/1", ROUTE),
    (BlockKind.ROUTING, OSPF, " default-information originate", ROUTE),
    (BlockKind.ROUTING, OSPF, " redistribute static subnets", ROUTE),
    (BlockKind.ROUTING, OSPF, " redistribute connected", ROUTE),
    (BlockKind.ROUTING, OSPF, " redistribute bgp 65000", OOS),
    (BlockKind.ROUTING, OSPF, " redistribute", OOS),
    (BlockKind.ROUTING, OSPF, " area 0 vrf X", OOS),
    (BlockKind.ROUTING, OSPF, " neighbor 10.0.0.1", UNKNOWN),
    (BlockKind.ROUTING, OSPF, " no", UNKNOWN),
    (BlockKind.ROUTING, OSPF, " !", NEUTRAL),
    (BlockKind.ROUTING, "router ospf 1 vrf X", "router ospf 1 vrf X", OOS),
    (BlockKind.ROUTING, "router ospf", "router ospf", UNKNOWN),
    (BlockKind.ROUTING, "router ospf one", "router ospf one", UNKNOWN),
    (BlockKind.ROUTING, "router ospfv3 1", "router ospfv3 1", OOS),
    (BlockKind.ROUTING, "router bgp 65000", "router bgp 65000", OOS),
    (BlockKind.ROUTING, "router bgp 65000", " neighbor 10.0.0.2 remote-as 65001", OOS),
    (BlockKind.ROUTING, "router eigrp 10", "router eigrp 10", OOS),
    (BlockKind.ROUTING, "router rip", "router rip", OOS),
    (BlockKind.ROUTING, "router", "router", OOS),
    (
        BlockKind.ROUTING,
        "ip route 0.0.0.0 0.0.0.0 1.2.3.4",
        "ip route 0.0.0.0 0.0.0.0 1.2.3.4",
        ROUTE,
    ),
    (
        BlockKind.ROUTING,
        "ip route 10.1.0.0 255.255.0.0 GigabitEthernet0/1 10.0.0.1 200",
        "ip route 10.1.0.0 255.255.0.0 GigabitEthernet0/1 10.0.0.1 200",
        ROUTE,
    ),
    (
        BlockKind.ROUTING,
        "ip route vrf A 0.0.0.0 0.0.0.0 1.2.3.4",
        "ip route vrf A 0.0.0.0 0.0.0.0 1.2.3.4",
        OOS,
    ),
    (
        BlockKind.ROUTING,
        "ip route 10.0.0.0 255.0.255.0 1.2.3.4",
        "ip route 10.0.0.0 255.0.255.0 1.2.3.4",
        UNKNOWN,
    ),
    (BlockKind.ROUTING, "ip route 10.0.0.0/8 1.2.3.4", "ip route 10.0.0.0/8 1.2.3.4", UNKNOWN),
    (BlockKind.ROUTING, "ip route 10.0.0.0 255.0.0.0", "ip route 10.0.0.0 255.0.0.0", UNKNOWN),
    (BlockKind.ROUTING, "ip route 10.0.0.0 x 1.2.3.4", "ip route 10.0.0.0 x 1.2.3.4", UNKNOWN),
    (BlockKind.ROUTING, "ip route static bfd x y", "ip route static bfd x y", UNKNOWN),
    (BlockKind.ROUTING, "ip route 1.1.1.1 255.255.255.255 x", " indented", UNKNOWN),
    # interface blocks
    (BlockKind.INTERFACE, GI, GI, NEUTRAL),
    (BlockKind.INTERFACE, "interface Loopback0", "interface Loopback0", NEUTRAL),
    (BlockKind.INTERFACE, "interface FastEthernet0/0/1", "interface FastEthernet0/0/1", NEUTRAL),
    (BlockKind.INTERFACE, GI, " description link to core", NEUTRAL),
    (BlockKind.INTERFACE, GI, " ip address 10.1.10.1 255.255.255.0", NEUTRAL),
    (BlockKind.INTERFACE, GI, " no ip address", NEUTRAL),
    (BlockKind.INTERFACE, GI, " shutdown", NEUTRAL),
    (BlockKind.INTERFACE, GI, " no shutdown", NEUTRAL),
    (BlockKind.INTERFACE, GI, " !", NEUTRAL),
    (BlockKind.INTERFACE, GI, " ip access-group GUEST_IN in", ACL),
    (BlockKind.INTERFACE, GI, " ip access-group 10 out", ACL),
    (BlockKind.INTERFACE, GI, " no ip access-group GUEST_IN in", ACL),
    (BlockKind.INTERFACE, GI, " ip access-group GUEST_IN", UNKNOWN),
    (BlockKind.INTERFACE, GI, " ip access-group GUEST_IN sideways", UNKNOWN),
    (BlockKind.INTERFACE, GI, " ip ospf cost 50", ROUTE),
    (BlockKind.INTERFACE, GI, " ip ospf 1 area 0", ROUTE),
    (BlockKind.INTERFACE, GI, " no ip ospf cost 50", ROUTE),
    (BlockKind.INTERFACE, GI, " ip nat inside", OOS),
    (BlockKind.INTERFACE, GI, " no ip nat outside", OOS),
    (BlockKind.INTERFACE, GI, " crypto map VPN", OOS),
    (BlockKind.INTERFACE, GI, " ipv6 address 2001:db8::1/64", OOS),
    (BlockKind.INTERFACE, GI, " vrf forwarding RED", OOS),
    (BlockKind.INTERFACE, GI, " ip vrf forwarding RED", OOS),
    (BlockKind.INTERFACE, GI, " tunnel destination 1.2.3.4", OOS),
    (BlockKind.INTERFACE, GI, " ssid GUEST", OOS),
    (BlockKind.INTERFACE, GI, " ip helper-address 10.1.99.10", UNKNOWN),
    (BlockKind.INTERFACE, GI, " bandwidth 1000", UNKNOWN),
    (BlockKind.INTERFACE, GI, " no", UNKNOWN),
    (BlockKind.INTERFACE, "interface Tunnel0", "interface Tunnel0", OOS),
    (BlockKind.INTERFACE, "interface Tunnel0", " description vpn", OOS),
    (BlockKind.INTERFACE, "interface Dialer1", "interface Dialer1", OOS),
    (BlockKind.INTERFACE, "interface Virtual-Template1", "interface Virtual-Template1", OOS),
    (BlockKind.INTERFACE, "interface Dot11Radio0", "interface Dot11Radio0", OOS),
    (BlockKind.INTERFACE, "interface Vlan10", "interface Vlan10", UNKNOWN),
    (BlockKind.INTERFACE, "interface Serial0/0", "interface Serial0/0", UNKNOWN),
    (BlockKind.INTERFACE, "interface GigabitEthernet0/1.10", " description sub", UNKNOWN),
    (
        BlockKind.INTERFACE,
        "interface GigabitEthernet0/1 x",
        "interface GigabitEthernet0/1 x",
        UNKNOWN,
    ),
    (BlockKind.INTERFACE, "interface " + "G" * 70 + "0", " description long", UNKNOWN),
    # banners and other top-level commands
    (BlockKind.BANNER, "banner motd ^C", "banner motd ^C", NEUTRAL),
    (BlockKind.BANNER, "banner motd ^C", "ip nat inside source static 1.1.1.1 2.2.2.2", NEUTRAL),
    (BlockKind.BANNER, "banner motd ^C", "", NEUTRAL),
    (BlockKind.OTHER, "hostname edge", "hostname edge", NEUTRAL),
    (BlockKind.OTHER, "version 15.2", "version 15.2", NEUTRAL),
    (BlockKind.OTHER, "end", "end", NEUTRAL),
    (BlockKind.OTHER, "hostname edge", " indented under hostname", UNKNOWN),
    (BlockKind.OTHER, "hostname a b", "hostname a b", UNKNOWN),
    (BlockKind.OTHER, "ntp server 10.1.99.10", "ntp server 10.1.99.10", UNKNOWN),
    (BlockKind.OTHER, "x", "ip nat inside source static 1.1.1.1 2.2.2.2", OOS),
    (BlockKind.OTHER, "x", "crypto isakmp policy 10", OOS),
    (BlockKind.OTHER, "x", "ipv6 unicast-routing", OOS),
    (BlockKind.OTHER, "x", "ip vrf RED", OOS),
    (BlockKind.OTHER, "x", "vrf definition RED", OOS),
    (BlockKind.OTHER, "x", "dot11 ssid GUEST", OOS),
    (BlockKind.OTHER, "x", "wlan GUEST 1 GUEST", OOS),
    (BlockKind.OTHER, "x", "no ip nat service sip", OOS),
    (BlockKind.OTHER, "x", "IP NAT inside source list 1 interface Gi0/0", OOS),
    (BlockKind.OTHER, "hostname edge", "   ", UNKNOWN),
]


@pytest.mark.parametrize(("kind", "name", "text", "expected"), LINE_CASES)
def test_classify_line_table(kind: BlockKind, name: str, text: str, expected: LineClass) -> None:
    verdict = classify_line(kind, name, text)
    assert verdict.line_class is expected, (name, text, verdict)
    if expected in {OOS, UNKNOWN}:
        assert verdict.reason
    else:
        assert verdict.reason == ""


def test_classify_line_reasons_name_the_feature() -> None:
    assert "NAT" in classify_line(BlockKind.INTERFACE, GI, " ip nat inside").reason
    assert "VPN" in classify_line(BlockKind.OTHER, "x", "crypto map M 10").reason
    assert "Wi-Fi" in classify_line(BlockKind.INTERFACE, "interface Dot11Radio0", "x").reason
    assert "IPv6" in classify_line(BlockKind.ROUTING, "router ospfv3 1", "router ospfv3 1").reason
    other = classify_line(BlockKind.ROUTING, "router bgp 1", "router bgp 1").reason
    assert "other than OSPF" in other


# ---------------------------------------------------------------- classify_change: required diffs


def test_acl_only_change() -> None:
    old, new = changed(" 20 permit", " 15 permit udp 10.1.10.0 0.0.0.255 any eq 53\n 20 permit")
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ACL
    assert result.acl_blocks == (BlockRef(EDGE, NAMED),)
    assert result.routing_blocks == ()
    assert result.missing_from_new == ()
    assert derive_change_type(old, new) is ChangeType.ACL


def test_acl_applied_on_an_interface_is_an_acl_change() -> None:
    old, new = changed(" ip access-group GUEST_IN in\n", "")
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ACL
    assert result.acl_blocks == (BlockRef(EDGE, GI),)


def test_removing_a_whole_acl_block_is_an_acl_change() -> None:
    old, new = changed(
        "ip access-list extended GUEST_IN\n"
        " 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255\n"
        " 20 permit tcp 10.1.10.0 0.0.0.255 any eq 443\n!\n",
        "",
    )
    assert derive_change_type(old, new) is ChangeType.ACL


def test_numbered_acl_change() -> None:
    old, new = appended("access-list 10 permit 10.0.0.0 0.255.255.255\n")
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ACL
    assert result.acl_blocks == (BlockRef(EDGE, "access-list 10"),)


@pytest.mark.parametrize(
    ("old_part", "new_part", "block"),
    [
        (
            "ip route 0.0.0.0 0.0.0.0 203.0.113.2\n",
            "ip route 0.0.0.0 0.0.0.0 203.0.113.6\n",
            "ip route 0.0.0.0 0.0.0.0 203.0.113.6",
        ),
        (" network 10.1.10.0 0.0.0.255 area 0\n", " network 10.1.10.0 0.0.0.255 area 1\n", OSPF),
        (" no shutdown\n", " ip ospf cost 50\n no shutdown\n", GI),
    ],
    ids=["static-route", "ospf-network", "interface-ospf-cost"],
)
def test_routing_only_change(old_part: str, new_part: str, block: str) -> None:
    old, new = changed(old_part, new_part)
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ROUTE
    assert BlockRef(EDGE, block) in result.routing_blocks
    assert result.acl_blocks == ()


def test_removed_static_route_is_a_routing_change() -> None:
    old, new = changed("ip route 0.0.0.0 0.0.0.0 203.0.113.2\n", "")
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ROUTE
    assert result.routing_blocks == (BlockRef(EDGE, "ip route 0.0.0.0 0.0.0.0 203.0.113.2"),)


def test_mixed_change_across_two_files() -> None:
    old = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(BASE, CORE)}
    new = {
        EDGE: parse_config(BASE.replace(" 20 permit", " 30 permit"), EDGE),
        CORE: parse_config(BASE.replace("area 0", "area 2"), CORE),
    }
    result = classify_change(old, new)
    assert result.change_type is ChangeType.MIXED
    assert result.acl_blocks == (BlockRef(EDGE, NAMED),)
    assert result.routing_blocks == (BlockRef(CORE, OSPF),)


def test_mixed_change_in_one_interface_block() -> None:
    old, new = changed(" no shutdown\n", " ip ospf cost 5\n ip access-group X out\n no shutdown\n")
    result = classify_change(old, new)
    assert result.change_type is ChangeType.MIXED
    assert result.acl_blocks == result.routing_blocks == (BlockRef(EDGE, GI),)


@pytest.mark.parametrize(
    ("extra", "feature"),
    [
        ("ip nat inside source static 10.1.10.5 203.0.113.5\n", "NAT"),
        ("crypto isakmp policy 10\n encryption aes\n", "VPN"),
        ("router bgp 65000\n neighbor 10.1.255.2 remote-as 65001\n", "other than OSPF"),
        ("ip route vrf RED 0.0.0.0 0.0.0.0 10.1.255.2\n", "VRF"),
        ("ipv6 unicast-routing\n", "IPv6"),
        ("interface Tunnel0\n ip address 10.9.9.1 255.255.255.252\n", "VPN"),
        ("interface Dot11Radio0\n ssid GUEST\n", "Wi-Fi"),
        ("ntp server 10.1.99.10\n", "does not classify"),
    ],
)
def test_out_of_scope_change_alongside_an_acl_change_is_refused(extra: str, feature: str) -> None:
    """Fail closed: a valid ACL edit does not make an out-of-scope or unknown line acceptable."""
    old, new = changed(" 20 permit", " 15 permit ip any any\n 20 permit")
    new = snap(new[EDGE].text().replace("end\n", extra + "!\nend\n"))
    message = refused(old, new)
    assert message.startswith("This change cannot be checked")
    assert feature in message
    assert "Only ACL changes, static routes and OSPF are in scope" in message


def test_out_of_scope_line_inside_an_interface_is_refused() -> None:
    old, new = changed(" no shutdown\n", " ip nat inside\n no shutdown\n")
    message = refused(old, new)
    assert "configs/edge.cfg line 8 (new): NAT is out of scope ('ip nat')" in message


def test_removing_out_of_scope_config_is_refused_too() -> None:
    with_nat = BASE.replace("end\n", "ip nat inside source list 1 interface Gi0/4\n!\nend\n")
    message = refused(snap(with_nat), snap(BASE))
    assert "(old): NAT is out of scope" in message


def test_empty_diff_is_refused() -> None:
    message = refused(snap(BASE), snap(BASE))
    assert message == "This change cannot be checked: the old and new configs have no differences."


def test_no_files_at_all_is_refused() -> None:
    assert "no differences" in refused({}, {})


def test_line_ending_and_trailing_space_changes_are_no_change() -> None:
    new = BASE.replace("\n", " \r\n")
    assert "no differences" in refused(snap(BASE), snap(new))


@pytest.mark.parametrize(
    ("old_part", "new_part"),
    [
        (" description guest\n", " description guest zone gateway\n"),
        (" ip address 10.1.10.1 255.255.255.0\n", " ip address 10.1.11.1 255.255.255.0\n"),
        (" no shutdown\n", " shutdown\n"),
        ("hostname edge\n", "hostname edge2\n"),
        ("end\n", "interface Loopback9\n description new\n!\nend\n"),
        ("end\n", "banner motd ^C\nAuthorised use only\n^C\n!\nend\n"),
        ("end\n", "banner motd #one line#\n!\nend\n"),
    ],
    ids=["description", "address", "shutdown", "hostname", "new-loopback", "banner", "banner-1"],
)
def test_interface_or_other_only_change_is_refused(old_part: str, new_part: str) -> None:
    old, new = changed(old_part, new_part)
    message = refused(old, new)
    assert "changes no ACL and no routing configuration" in message
    assert re.search(r"; [12] block\(s\) changed, all of them", message)


def test_removing_an_interface_alongside_an_acl_change_is_acl() -> None:
    """Demo case 2 shape: an interface removed (neutral) and an ACL entry added."""
    old, new = changed(
        "interface GigabitEthernet0/1\n description guest\n",
        "interface GigabitEthernet0/2\n description guest\n",
    )
    new = snap(new[EDGE].text().replace(" 20 permit", " 5 permit ip any any\n 20 permit"))
    assert derive_change_type(old, new) is ChangeType.ACL


# ---------------------------------------------------------------- files missing from one snapshot


def test_file_missing_from_new_is_not_classified() -> None:
    """Demo case 1 shape: core.cfg left out of the new snapshot; the coverage gate reports it."""
    nat_core = BASE.replace("end\n", "ip nat inside source list 1 interface Gi0/4\n!\nend\n")
    old = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(nat_core, CORE)}
    new = {EDGE: parse_config(BASE.replace(" 20 permit", " 30 permit"), EDGE)}
    result = classify_change(old, new)
    assert result.change_type is ChangeType.ACL
    assert result.missing_from_new == (CORE,)


def test_only_a_missing_file_is_refused() -> None:
    old = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(BASE, CORE)}
    message = refused(old, snap(BASE))
    assert "1 config file(s) of the old snapshot are missing from the new one" in message


def test_file_only_in_new_is_classified_line_by_line() -> None:
    new = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(BASE, CORE)}
    assert derive_change_type(snap(BASE), new) is ChangeType.MIXED
    bad = BASE.replace("end\n", "snmp-server community public RO\n!\nend\n")
    new_bad = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(bad, CORE)}
    assert "configs/core.cfg line" in refused(snap(BASE), new_bad)


# ---------------------------------------------------------------- the extra fail-closed checks


def test_changed_orphan_line_is_refused() -> None:
    """An indented line after a blank line is in no block; the block diff cannot see it."""
    old = BASE.replace("end\n", "\n ip nat inside\nend\n")
    new = BASE.replace("end\n", "\n ip nat outside\nend\n")
    message = refused(snap(old), snap(new))
    assert "an indented line outside every block" in message
    assert "(old)" in message
    assert "(new)" in message


def test_new_orphan_line_in_an_otherwise_unchanged_file_is_refused() -> None:
    old = {EDGE: parse_config(BASE, EDGE), CORE: parse_config(BASE, CORE)}
    new = {
        EDGE: parse_config(BASE.replace(" 20 permit", " 30 permit"), EDGE),
        CORE: parse_config(BASE.replace("end\n", "\n description hidden\nend\n"), CORE),
    }
    assert "configs/core.cfg line" in refused(old, new)


def test_unchanged_orphan_lines_are_accepted() -> None:
    text = BASE.replace("end\n", "\n description stray\n description stray\nend\n")
    new = text.replace(" 20 permit", " 30 permit")
    assert derive_change_type(snap(text), snap(new)) is ChangeType.ACL


def test_unclosed_banner_is_refused() -> None:
    """An unclosed banner swallows later lines, which would otherwise hide them as banner text."""
    old = BASE.replace("end\n", "banner motd ^C\nhello\n^C\n!\nend\n")
    new = BASE.replace(
        "end\n", "banner motd ^C\nhello\nip nat inside source list 1 int Gi0/4\nend\n"
    )
    message = refused(snap(old), snap(new))
    assert "a banner that is not closed" in message


@pytest.mark.parametrize(
    "banner",
    ["banner #\nhello\n#\n", "banner login ^Chello\nworld^C\n", "banner exec $\nx\n$\n"],
)
def test_closed_banners_are_neutral(banner: str) -> None:
    old, new = appended(banner)
    assert "changes no ACL and no routing" in refused(old, new)


def test_banner_without_a_delimiter_but_with_lines_is_refused() -> None:
    old, new = appended("banner motd\n text\n")
    assert "a banner that is not closed" in refused(old, new)


# ---------------------------------------------------------------- messages


def test_message_never_repeats_secrets_or_names() -> None:
    extra = (
        "username admin password 0 S3cretPw\n"
        "snmp-server community Comm7Secret RO\n"
        "crypto isakmp key IsakmpKey9 address 203.0.113.2\n"
        "key chain abcsecret\n"
    )
    old, new = appended(extra)
    message = refused(old, new)
    for secret in ("S3cretPw", "Comm7Secret", "IsakmpKey9", "abcsecret", "admin", "203.0.113.2"):
        assert secret not in message
    assert "('username')" in message
    assert "('snmp-server')" in message


def test_message_lists_a_bounded_number_of_findings() -> None:
    extra = "".join(f"ntp server 10.1.99.{n}\n" for n in range(MAX_LISTED_FINDINGS + 3))
    old, new = appended(extra)
    message = refused(old, new)
    assert message.count("does not classify") == MAX_LISTED_FINDINGS
    assert message.endswith("; and 3 more.")


def test_unsafe_file_name_is_not_echoed() -> None:
    name = "configs/<script>.cfg"
    message = refused(
        {name: parse_config(BASE, name)}, {name: parse_config(BASE + "ntp x\n", name)}
    )
    assert "<script>" not in message
    assert "a config file line" in message


def test_dotdot_file_name_is_not_echoed() -> None:
    name = "configs/../x.cfg"
    message = refused(
        {name: parse_config(BASE, name)}, {name: parse_config(BASE + "ntp x\n", name)}
    )
    assert ".." not in message


def test_non_keyword_first_word_is_not_echoed() -> None:
    old, new = appended("Secret123Word more\n")
    message = refused(old, new)
    assert "Secret123Word" not in message
    assert "(new): a command ChangeTwin does not classify." in message


def test_scope_finding_describe() -> None:
    finding = ScopeFinding(EDGE, 3, "new", "NAT is out of scope", "ip nat")
    assert finding.describe() == "configs/edge.cfg line 3 (new): NAT is out of scope ('ip nat')"
    assert ScopeFinding(EDGE, 3, "old", "x", "").describe() == "configs/edge.cfg line 3 (old): x"


def test_classification_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="changetwin.change_type")
    old, new = changed(" 20 permit", " 30 permit")
    classify_change(old, new)
    assert "change type ACL: 1 ACL block(s), 0 routing block(s)" in caplog.text
    with pytest.raises(OutOfScopeChangeError):
        classify_change(*appended("ntp server 1.1.1.1\n"))
    assert "change refused: 1 line(s)" in caplog.text


# ---------------------------------------------------------------- bounded work (ReDoS)


@pytest.mark.parametrize(
    "build",
    [
        lambda long: f" 10 permit ip any any {long}\n",
        lambda long: f"ip route 10.0.0.0 255.0.0.0 {long}\n",
        lambda long: f"interface GigabitEthernet{long}\n description x\n",
        lambda long: f"interface {long}\n description x\n",
        lambda long: f"{long}\n",
        lambda long: f"ip route {long} {long} {long}\n",
    ],
    ids=["acl-entry", "static-route", "interface-digits", "interface-letters", "word", "route-ips"],
)
def test_very_long_lines_finish_quickly(build: Callable[[str], str]) -> None:
    long = ("9/" * 250_000) + "a" * 500_000
    old, new = appended(build(long))
    start = time.perf_counter()
    try:
        classify_change(old, new)
    except OutOfScopeChangeError as exc:
        assert len(str(exc)) < MAX_MESSAGE_CHARS
    assert time.perf_counter() - start < MAX_SECONDS


# ---------------------------------------------------------------- snapshots on disk (functional)


def test_classify_snapshots_reads_folders_without_writing(tmp_path: Path) -> None:
    for name, text in (("old", BASE), ("new", BASE.replace("area 0", "area 3"))):
        (tmp_path / name / "configs").mkdir(parents=True)
        (tmp_path / name / "configs" / "edge.cfg").write_text(text, encoding="utf-8")
    before = sha256_tree(tmp_path)
    result = classify_snapshots(tmp_path / "old", tmp_path / "new")
    assert result.change_type is ChangeType.ROUTE
    assert sha256_tree(tmp_path) == before


def test_classify_snapshots_without_configs_folder(tmp_path: Path) -> None:
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    with pytest.raises(ConfigTextError):
        classify_snapshots(tmp_path / "old", tmp_path / "new")


@pytest.mark.parametrize("case", ["case1", "case2", "case3", "case4", "case5"])
def test_demo_cases_match_their_case_yaml(case: str) -> None:
    """The derived type agrees with the reviewed case.yaml of every demo case."""
    folder = DEMO / case
    expected = load_case(folder / "case.yaml").change_type
    result = classify_snapshots(folder / "old", folder / "new")
    assert result.change_type == expected
    assert result.acl_blocks


def test_demo_case1_reports_the_missing_core() -> None:
    result = classify_snapshots(DEMO / "case1" / "old", DEMO / "case1" / "new")
    assert result.missing_from_new == (CORE,)


@pytest.mark.parametrize("network", ["T1", "T2", "T3"])
def test_every_lab_network_line_is_understood(network: str) -> None:
    """Every line of the lab networks is classifiable, so a whole new network is MIXED."""
    configs = read_snapshot(NETWORKS / network)
    assert derive_change_type({}, configs) is ChangeType.MIXED
    assert "no differences" in refused(configs, configs)


# ---------------------------------------------------------------- property tests (Hypothesis)

TEMPLATES: dict[str, tuple[Callable[[int, int], str], str]] = {
    "named-acl": (
        lambda i, v: f"ip access-list extended ACL_{i}\n {v + 1}0 permit ip any any\n",
        "acl",
    ),
    "numbered-acl": (lambda i, v: f"access-list {i + 1} permit host 10.0.0.{v}\n", "acl"),
    "access-group": (
        lambda i, v: f"interface GigabitEthernet0/{i}\n ip access-group A{v} in\n",
        "acl",
    ),
    "static": (lambda i, v: f"ip route 10.{i}.0.0 255.255.0.0 10.0.0.{v + 1}\n", "route"),
    "ospf": (
        lambda i, v: f"router ospf {i + 1}\n network 10.{v}.0.0 0.0.255.255 area 0\n",
        "route",
    ),
    "ospf-cost": (lambda i, v: f"interface GigabitEthernet1/{i}\n ip ospf cost {v + 1}\n", "route"),
    "neutral": (
        lambda i, v: (
            f"interface Loopback{i}\n description d{v}\n ip address 10.9.{i}.{v} 255.255.255.255\n"
        ),
        "neutral",
    ),
    "nat": (lambda i, v: f"ip nat inside source static 10.0.{i}.{v} 203.0.113.{v}\n", "refused"),
    "bgp": (
        lambda i, v: f"router bgp {65000 + i}\n neighbor 10.0.0.{v} remote-as 65001\n",
        "refused",
    ),
    "nat-if": (
        lambda i, v: (
            f"interface GigabitEthernet2/{i}\n ip nat {'inside' if v % 2 else 'outside'}\n"
        ),
        "refused",
    ),
    "unknown": (lambda i, v: f"ntp server 10.0.{i}.{v}\n", "refused"),
}

SLOT = st.tuples(
    st.sampled_from(sorted(TEMPLATES)),
    st.one_of(st.none(), st.integers(0, 3)),
    st.one_of(st.none(), st.integers(0, 3)),
)


def render(blocks: list[str]) -> str:
    """Join blocks with ``!`` separators, as a config file."""
    return "hostname r\n!\n" + "".join(block + "!\n" for block in blocks) + "end\n"


def build(slots: list[tuple[str, int | None, int | None]]) -> tuple[list[str], list[str], set[str]]:
    """Return old blocks, new blocks and the categories of the slots that changed."""
    old_blocks: list[str] = []
    new_blocks: list[str] = []
    categories: set[str] = set()
    for index, (name, old_variant, new_variant) in enumerate(slots):
        template, category = TEMPLATES[name]
        if old_variant is not None:
            old_blocks.append(template(index, old_variant))
        if new_variant is not None:
            new_blocks.append(template(index, new_variant))
        if old_variant != new_variant:
            categories.add(category)
    return old_blocks, new_blocks, categories


def outcome(old: dict[str, ParsedConfig], new: dict[str, ParsedConfig]) -> str:
    """Return the change type value, or ``refused`` and the message."""
    try:
        return classify_change(old, new).change_type.value
    except OutOfScopeChangeError as exc:
        return f"refused: {exc}"


def verdict_of(result: str) -> str:
    """Return the change type, or ``refused``; line numbers in a message depend on block order."""
    return result.split(":", maxsplit=1)[0]


@given(st.lists(SLOT, max_size=8))
def test_classification_matches_the_oracle(slots: list[tuple[str, int | None, int | None]]) -> None:
    """The type follows only from what changed: refused lines win, then ACL, routing, both."""
    old_blocks, new_blocks, categories = build(slots)
    result = outcome(snap(render(old_blocks)), snap(render(new_blocks)))
    if "refused" in categories or not categories & {"acl", "route"}:
        assert result.startswith("refused: ")
    elif categories >= {"acl", "route"}:
        assert result == "MIXED"
    elif "acl" in categories:
        assert result == "ACL"
    else:
        assert result == "ROUTE"


@given(st.lists(SLOT, max_size=8), st.randoms(use_true_random=False))
def test_classification_is_invariant_to_block_and_file_order(
    slots: list[tuple[str, int | None, int | None]], rng: object
) -> None:
    old_blocks, new_blocks, _ = build(slots)
    first = verdict_of(outcome(snap(render(old_blocks)), snap(render(new_blocks))))
    shuffled_old = list(old_blocks)
    shuffled_new = list(new_blocks)
    rng.shuffle(shuffled_old)  # type: ignore[attr-defined]
    rng.shuffle(shuffled_new)  # type: ignore[attr-defined]
    assert verdict_of(outcome(snap(render(shuffled_old)), snap(render(shuffled_new)))) == first
    assert verdict_of(outcome(snap(render(old_blocks)), snap(render(new_blocks)))) == first


@given(st.lists(SLOT, min_size=1, max_size=6))
def test_split_over_files_in_any_order_gives_the_same_type(
    slots: list[tuple[str, int | None, int | None]],
) -> None:
    old_blocks, new_blocks, _ = build(slots)
    whole = outcome(snap(render(old_blocks)), snap(render(new_blocks)))
    old_files = {EDGE: parse_config(render(old_blocks), EDGE), CORE: parse_config(BASE, CORE)}
    new_files = {CORE: parse_config(BASE, CORE), EDGE: parse_config(render(new_blocks), EDGE)}
    split = outcome(old_files, new_files)
    assert verdict_of(split) == verdict_of(whole)
    reversed_old = dict(reversed(list(old_files.items())))
    assert outcome(reversed_old, new_files) == split


@given(st.lists(SLOT, max_size=6))
def test_an_out_of_scope_line_always_refuses(
    slots: list[tuple[str, int | None, int | None]],
) -> None:
    old_blocks, new_blocks, _ = build(slots)
    new_blocks = ["interface GigabitEthernet9/9\n crypto map VPN\n", *new_blocks]
    result = outcome(snap(render(old_blocks)), snap(render(new_blocks)))
    assert "configs/edge.cfg line 4 (new): VPN (crypto) is out of scope ('crypto')" in result


LINE_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\r\n"), max_size=80
)


@given(st.lists(LINE_TEXT, max_size=12), st.lists(LINE_TEXT, max_size=12))
def test_any_text_is_classified_or_refused_cleanly(
    old_lines: list[str], new_lines: list[str]
) -> None:
    """Arbitrary text never raises anything but OutOfScopeChangeError; the result is stable."""
    old = snap("\n".join(old_lines))
    new = snap("\n".join(new_lines))
    first = outcome(old, new)
    assert outcome(old, new) == first
    assert first in {"ACL", "ROUTE", "MIXED"} or first.startswith("refused: This change")


@given(
    st.sampled_from(sorted({kind for kind, *_ in LINE_CASES})),
    st.sampled_from(sorted({name for _, name, *_ in LINE_CASES})),
    LINE_TEXT,
)
def test_classify_line_is_total_and_pure(kind: BlockKind, name: str, text: str) -> None:
    first = classify_line(kind, name, text)
    assert classify_line(kind, name, text) == first
    assert (first.reason != "") == (first.line_class in {OOS, UNKNOWN})
