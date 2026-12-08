"""Dependency sets for module M1: what each rule's verdict depends on (PROJECT_SPEC section 6).

For one rule, the dependency set holds:

- every **device** and **link** on any simple path from the source zone's device to the
  destination device(s), in the NetworkX graph built from the inventory;
- the **interfaces** on those links, plus the source and destination zone interfaces;
- the **ACL blocks** applied (``ip access-group NAME in|out``) on those interfaces;
- every **routing block** (``router …`` and each ``ip route …`` line) on the path devices.

The coverage gate (M3) checks that every dependency device has a config file (C1), every
dependency link is in ``layer3Edges`` (C2) and no warning falls in a dependency block (C3).

**How the paths are found.** Listing every simple path grows exponentially with the size of the
network, so this module does not list them. It uses a standard graph result instead: split the
graph into its *biconnected components* ("blocks": pieces that stay connected when any one device
is removed, or single bridge links). In a biconnected component, for any two devices and any link
there is a simple path between the two devices that uses the link. Blocks and devices form a tree
(the block-cut tree), so the simple paths from ``s`` to ``t`` use exactly the blocks on the one tree
path between ``s`` and ``t``. The devices and links of those blocks are the answer. The unit tests
compare this with a brute-force listing of every simple path on generated graphs (Hypothesis).

**Config blocks.** A block is named by :class:`BlockRef`, the device and the block's first line
as written (trailing spaces and ``\\r`` removed): ``ip access-list extended GUEST_IN``,
``router ospf 1``, ``interface GigabitEthernet0/1``. Each ``ip route`` line starts its own block
(PROJECT_SPEC section 6: an unindented line starts a block). Numbered ``access-list N`` lines form
one block named ``access-list N``. The small reader in :func:`read_config_summary` only finds block
headers and ``ip access-group`` lines; the full block parser of Phase 2 task 1
(``changetwin/ios_blocks.py``) replaces it, keeping the same :class:`BlockRef` names.

Example:
    >>> from pathlib import Path
    >>> from changetwin.inventory import load_network, read_configs
    >>> network = load_network(Path("networks/T1"), base=Path("networks"))
    >>> configs = read_configs(Path("networks/T1"), base=Path("networks"))
    >>> deps = dependency_set(network.inventory, network.rules.by_id(RuleId.R1), configs.texts)
    >>> deps.devices
    ('core', 'dc', 'edge')
    >>> [block.header for block in deps.acl_blocks]
    ['ip access-list extended GUEST_IN']
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final, cast

import networkx as nx

from changetwin.errors import DependencyError
from changetwin.schema import Inventory, Link, Rule, RuleId, RulesFile

__all__ = [
    "BlockKind",
    "BlockRef",
    "ConfigSummary",
    "DependencySet",
    "InterfaceRef",
    "PathElements",
    "build_graph",
    "dependency_set",
    "dependency_sets",
    "path_elements",
    "read_config_summary",
    "rule_endpoints",
]

LOGGER = logging.getLogger(__name__)

_INTERFACE_RE: Final = re.compile(r"^interface (\S+)$")
_ACCESS_GROUP_RE: Final = re.compile(r"^\s+ip access-group (\S+) (?:in|out)\s*$")
_NAMED_ACL_RE: Final = re.compile(r"^ip access-list (?:standard|extended) (\S+)$")
_NUMBERED_ACL_RE: Final = re.compile(r"^access-list (\d+)\s")
_ROUTING_RE: Final = re.compile(r"^(?:router \S|ip route \S)")
_BLOCK_NODE: Final = "block"
_DEVICE_NODE: Final = "device"


# ---------------------------------------------------------------- references


class BlockKind(StrEnum):
    """What a config block is, from its first line."""

    INTERFACE = "interface"
    ACL = "acl"
    ROUTING = "routing"
    OTHER = "other"


def _kind_of(header: str) -> BlockKind:
    """Classify a block header."""
    if _INTERFACE_RE.match(header):
        return BlockKind.INTERFACE
    if _NAMED_ACL_RE.match(header) or header.startswith("access-list "):
        return BlockKind.ACL
    if _ROUTING_RE.match(header):
        return BlockKind.ROUTING
    return BlockKind.OTHER


@dataclass(frozen=True, order=True)
class BlockRef:
    """One config block of one device, named by its first line.

    Attributes:
        device: The device (config file name without ``.cfg``).
        header: The block's first line as written, without trailing spaces, e.g.
            ``ip access-list extended GUEST_IN``. For numbered ACLs it is ``access-list N``.
    """

    device: str
    header: str

    @property
    def kind(self) -> BlockKind:
        """The block's kind, read from its header."""
        return _kind_of(self.header)


@dataclass(frozen=True, order=True)
class InterfaceRef:
    """One interface of one device.

    Attributes:
        device: The device.
        interface: The interface name, written in full (``GigabitEthernet0/1``).
    """

    device: str
    interface: str

    @property
    def block(self) -> BlockRef:
        """The ``interface …`` block of this interface."""
        return BlockRef(self.device, f"interface {self.interface}")


# ---------------------------------------------------------------- graph and paths


@dataclass(frozen=True)
class PathElements:
    """Devices and links on any simple path between a source and its targets.

    Attributes:
        devices: Devices on at least one simple path, always including the source and targets.
        link_keys: Edge keys (inventory link indices) of the links on at least one simple path.
    """

    devices: frozenset[str]
    link_keys: frozenset[int]


def build_graph(inventory: Inventory) -> nx.MultiGraph[str]:
    """Build the undirected network graph of an inventory.

    Args:
        inventory: A validated inventory.

    Returns:
        A multigraph with one node per device and one edge per link. Each edge's key is the link's
        index in ``inventory.links``, so parallel links stay apart.
    """
    graph: nx.MultiGraph[str] = nx.MultiGraph()
    graph.add_nodes_from(inventory.devices)
    for index, link in enumerate(inventory.links):
        graph.add_edge(link.a, link.b, key=index)
    return graph


def _block_cut_tree(
    simple: nx.Graph[str],
) -> tuple[list[frozenset[str]], nx.Graph[tuple[str, str]]]:
    """Return the biconnected components and the tree joining them to their devices."""
    # networkx yields one set of nodes per component; the types-networkx stub says
    # ``list[set[node]]``, which is wrong (networkx docs, ``biconnected_components``).
    components = cast("Iterable[set[str]]", nx.biconnected_components(simple))
    blocks = [frozenset(component) for component in components]
    tree: nx.Graph[tuple[str, str]] = nx.Graph()
    tree.add_nodes_from((_DEVICE_NODE, node) for node in simple.nodes)
    for index, block in enumerate(blocks):
        for node in block:
            tree.add_edge((_BLOCK_NODE, str(index)), (_DEVICE_NODE, node))
    return blocks, tree


def path_elements(graph: nx.MultiGraph[str], source: str, targets: Iterable[str]) -> PathElements:
    """Find the devices and links on any simple path from ``source`` to each target.

    A target equal to ``source`` adds only that device. A target with no path to ``source`` adds
    only itself: the gate then sees the devices but no links for it.

    Args:
        graph: The network graph from :func:`build_graph` (or any multigraph with int keys).
        source: The source device.
        targets: The destination devices.

    Returns:
        The devices and link keys on the simple paths.

    Raises:
        DependencyError: If ``source`` or a target is not a node of the graph.
    """
    wanted = [source, *targets]
    unknown = sorted({node for node in wanted if node not in graph})
    if unknown:
        msg = f"device not in the inventory graph: {', '.join(unknown)}"
        raise DependencyError(msg)
    blocks, tree = _block_cut_tree(nx.Graph(graph))
    selected: set[int] = set()
    for target in wanted[1:]:
        if target == source:
            continue
        try:
            tree_path = nx.shortest_path(tree, (_DEVICE_NODE, source), (_DEVICE_NODE, target))
        except nx.NetworkXNoPath:
            LOGGER.info("no path from %s to %s", source, target)
            continue
        selected.update(int(name) for kind, name in tree_path if kind == _BLOCK_NODE)
    devices = set(wanted)
    for index in selected:
        devices |= blocks[index]
    link_keys = {
        key
        for a, b, key in graph.edges(keys=True)
        if any(a in blocks[index] and b in blocks[index] for index in selected)
    }
    return PathElements(devices=frozenset(devices), link_keys=frozenset(link_keys))


def rule_endpoints(
    inventory: Inventory, rule: Rule
) -> tuple[InterfaceRef, list[str], list[InterfaceRef]]:
    """Find a rule's source interface, destination devices and destination zone interfaces.

    Args:
        inventory: The inventory of the snapshot.
        rule: One rule.

    Returns:
        ``(source zone interface, destination devices, destination zone interfaces)``. A rule with
        ``dst_devices`` has no destination zone interface.

    Raises:
        DependencyError: If the source or destination zone, or a destination device, is not in the
            inventory.
    """
    zones = {zone.name: zone for zone in inventory.zones}
    problems: list[str] = []
    names = [rule.src] if rule.dst is None else [rule.src, rule.dst]
    problems.extend(f"zone '{name}' is not in the inventory" for name in names if name not in zones)
    known = set(inventory.devices)
    problems.extend(
        f"device '{device}' is not in the inventory"
        for device in rule.dst_devices or ()
        if device not in known
    )
    if problems:
        msg = f"rule {rule.id}: " + "; ".join(problems)
        raise DependencyError(msg)
    src = zones[rule.src]
    source = InterfaceRef(src.device, src.interface)
    if rule.dst is not None:
        dst = zones[rule.dst]
        return source, [dst.device], [InterfaceRef(dst.device, dst.interface)]
    return source, list(rule.dst_devices or ()), []


# ---------------------------------------------------------------- config reading


@dataclass(frozen=True)
class ConfigSummary:
    """What :func:`dependency_set` needs from one config text.

    Attributes:
        applied_acls: Interface name -> names of the ACLs applied on it (``ip access-group``).
        acl_headers: ACL name -> its block header (``ip access-list extended NAME`` or
            ``access-list N``).
        routing_headers: Headers of the routing blocks (``router …``, each ``ip route …`` line), in
            file order, each once.
    """

    applied_acls: Mapping[str, tuple[str, ...]]
    acl_headers: Mapping[str, str]
    routing_headers: tuple[str, ...]


def read_config_summary(text: str) -> ConfigSummary:
    """Read the block headers and ``ip access-group`` lines of one config.

    This is a minimal reader for the dependency set only. It follows the block rule of
    PROJECT_SPEC section 6: a block starts at a line with no leading space and owns the indented
    lines under it; ``!`` and blank lines end it. Phase 2 task 1 (``changetwin/ios_blocks.py``) is
    the full parser and replaces this function.

    Args:
        text: The config text (LF or CRLF line ends).

    Returns:
        The applied ACLs per interface, the ACL block headers and the routing block headers.
    """
    applied: dict[str, list[str]] = {}
    acl_headers: dict[str, str] = {}
    routing: dict[str, None] = {}
    interface: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.startswith("!"):
            interface = None
            continue
        if line[0].isspace():
            match = _ACCESS_GROUP_RE.match(line)
            if interface is not None and match is not None:
                names = applied.setdefault(interface, [])
                if match.group(1) not in names:
                    names.append(match.group(1))
            continue
        interface = None
        if found := _INTERFACE_RE.match(line):
            interface = found.group(1)
        elif found := _NAMED_ACL_RE.match(line):
            acl_headers[found.group(1)] = line
        elif found := _NUMBERED_ACL_RE.match(line):
            acl_headers[found.group(1)] = f"access-list {found.group(1)}"
        elif _ROUTING_RE.match(line):
            routing[line] = None
    return ConfigSummary(
        applied_acls=MappingProxyType({name: tuple(acls) for name, acls in applied.items()}),
        acl_headers=MappingProxyType(acl_headers),
        routing_headers=tuple(routing),
    )


# ---------------------------------------------------------------- dependency sets


def _undefined_acl_header(name: str) -> str:
    """Name the missing block of an ACL that is applied but not defined."""
    return f"access-list {name}" if name.isdigit() else f"ip access-list {name}"


@dataclass(frozen=True)
class DependencySet:
    """Everything one rule's verdict depends on, in one snapshot (PROJECT_SPEC section 6).

    Every tuple is sorted, so two equal sets compare and serialise equal.

    Attributes:
        rule: The rule id.
        devices: Devices on any simple path from the source zone's device to a destination device.
        links: Inventory links on any of those paths.
        interfaces: The interfaces of those links, plus the source and destination zone interfaces.
        acl_blocks: ACL blocks applied on those interfaces and defined in the device's config.
        undefined_acls: ACLs applied on those interfaces but not defined in the device's config
            (Batfish lets such traffic through without a parse warning; Phase 1 finding 5).
        routing_blocks: Every routing block (``router …``, ``ip route …``) on the path devices.
        devices_without_config: Path devices whose config text was not given (C1 reports them).
    """

    rule: RuleId
    devices: tuple[str, ...]
    links: tuple[Link, ...]
    interfaces: tuple[InterfaceRef, ...]
    acl_blocks: tuple[BlockRef, ...]
    undefined_acls: tuple[BlockRef, ...]
    routing_blocks: tuple[BlockRef, ...]
    devices_without_config: tuple[str, ...]

    @property
    def interface_blocks(self) -> tuple[BlockRef, ...]:
        """The ``interface …`` blocks of the dependency interfaces, sorted."""
        return tuple(sorted(ref.block for ref in self.interfaces))

    @property
    def blocks(self) -> frozenset[BlockRef]:
        """Every dependency block: interface, ACL (defined or not) and routing blocks.

        A warning inside any of these blocks is related to the rule (gate check C3).
        """
        return frozenset(
            (*self.interface_blocks, *self.acl_blocks, *self.undefined_acls, *self.routing_blocks)
        )


def dependency_set(inventory: Inventory, rule: Rule, configs: Mapping[str, str]) -> DependencySet:
    """Build the dependency set of one rule in one snapshot.

    Args:
        inventory: The snapshot's inventory (the engineer's view, which still lists a device whose
            file is missing).
        rule: The rule.
        configs: Device name -> config text, for the devices whose file could be read.

    Returns:
        The rule's dependency set.

    Raises:
        DependencyError: If the rule names a zone or device that is not in the inventory.
    """
    source, targets, dst_interfaces = rule_endpoints(inventory, rule)
    elements = path_elements(build_graph(inventory), source.device, targets)
    links = sorted((inventory.links[key] for key in elements.link_keys), key=Link.sort_key)
    interfaces = {source, *dst_interfaces}
    for link in links:
        interfaces.add(InterfaceRef(link.a, link.a_if))
        interfaces.add(InterfaceRef(link.b, link.b_if))
    summaries = {
        device: read_config_summary(configs[device])
        for device in elements.devices
        if device in configs
    }
    acl_blocks: set[BlockRef] = set()
    undefined: set[BlockRef] = set()
    for ref in interfaces:
        summary = summaries.get(ref.device)
        if summary is None:
            continue
        for name in summary.applied_acls.get(ref.interface, ()):
            header = summary.acl_headers.get(name)
            if header is None:
                undefined.add(BlockRef(ref.device, _undefined_acl_header(name)))
            else:
                acl_blocks.add(BlockRef(ref.device, header))
    routing = {
        BlockRef(device, header)
        for device, summary in summaries.items()
        for header in summary.routing_headers
    }
    return DependencySet(
        rule=rule.id,
        devices=tuple(sorted(elements.devices)),
        links=tuple(links),
        interfaces=tuple(sorted(interfaces)),
        acl_blocks=tuple(sorted(acl_blocks)),
        undefined_acls=tuple(sorted(undefined)),
        routing_blocks=tuple(sorted(routing)),
        devices_without_config=tuple(sorted(elements.devices - summaries.keys())),
    )


def dependency_sets(
    inventory: Inventory, rules: RulesFile, configs: Mapping[str, str]
) -> Mapping[RuleId, DependencySet]:
    """Build the dependency set of every rule in one snapshot.

    Args:
        inventory: The snapshot's inventory.
        rules: The rules file.
        configs: Device name -> config text, for the readable files.

    Returns:
        Rule id -> dependency set, in rule-id order (R1 to R6), read-only.

    Raises:
        DependencyError: If a rule names a zone or device that is not in the inventory.
    """
    ordered = sorted(rules.rules, key=lambda rule: rule.id)
    return MappingProxyType({rule.id: dependency_set(inventory, rule, configs) for rule in ordered})
