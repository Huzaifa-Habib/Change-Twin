"""The ``change_type`` of a user upload, from the block diff of its two snapshots (module M1).

A dataset case says its ``change_type`` in ``case.yaml``. A user upload has no ``case.yaml``, so
the type comes from the diff between the old and the new snapshot (issue #5, ADR 0004,
PROJECT_SPEC section 4, Phase 2 task 12):

- ``ACL`` when the change touches ACL configuration only,
- ``ROUTE`` when it touches routing configuration only (static routes and OSPF),
- ``MIXED`` when it touches both.

An upload whose change touches neither, or touches anything this module does not understand or
that is out of scope (NAT, VPN, Wi-Fi, IPv6, VRFs, routing protocols other than OSPF), is refused
with :class:`~changetwin.errors.OutOfScopeChangeError`. This module **fails closed**: a changed
line is accepted only when it matches one of the short lists below, so an unknown command can never
be classified by accident.

**What each changed line counts as.** Every added and removed line of every changed block
(:func:`changetwin.ios_blocks.diff_snapshots`) is put in one class:

- *ACL*: any entry of an ``ip access-list standard|extended NAME`` block
  (``[seq] permit|deny|remark``), a numbered IPv4 ``access-list N permit|deny|remark`` line
  (N in 1-199 or 1300-2699), and ``ip access-group NAME in|out`` on an interface. Applying an
  ACL to an interface changes which traffic the ACL filters, so it is an ACL change even though
  the ACL block itself is unchanged.
- *ROUTE*: a ``router ospf N`` block and its sub-commands (the OSPF router-mode words in
  :data:`OSPF_COMMANDS`), an IPv4 static route ``ip route PREFIX MASK ...``, and ``ip ospf ...``
  on an interface (cost, area, priority, timers).
- *Neutral* (accepted, but on its own not a change to check): ``hostname``, ``version``, ``end``,
  a closed ``banner``, an indented ``!`` comment, the header of an Ethernet or loopback interface
  (``Ethernet``, ``FastEthernet``, ``GigabitEthernet``, ``TenGigabitEthernet``, ``Loopback``; no
  subinterfaces), and the interface sub-commands ``description``, ``ip address`` and ``shutdown``
  (with or without ``no``). Removing such an interface, as demo case 2 does, is therefore neutral.
- *Out of scope*: NAT, VPN (``crypto``, tunnel, dialer and virtual-template interfaces), Wi-Fi,
  IPv6, VRFs, and any routing protocol other than OSPF and static routes (``router bgp``,
  ``redistribute eigrp``, ``router ospfv3``). See :data:`OUT_OF_SCOPE_COMMANDS`.
- *Unknown*: everything else, for example ``ntp server``, ``ip helper-address``, or an indented
  line under a command that has no sub-mode (a numbered ACL, an ``ip route`` line). Refused.

Three extra fail-closed checks close gaps that a block diff alone would leave open:

- An indented line outside every block (after a blank line, say) is not part of any block, so the
  block diff never sees it, but Batfish may still read it. Any change to such a line is unknown.
- A multi-line ``banner`` that is never closed swallows every later line as banner text. A change
  in a banner that is not closed is unknown.
- A file that is in the old snapshot but not in the new one is **not** classified. A missing file is
  an input gap that the coverage gate reports (C1, UNKNOWN), not a change; demo case 1 leaves
  ``core.cfg`` out this way. A file that is only in the new snapshot is classified line by line.

**Safety.** Config text is untrusted. Lines are split into words with :meth:`str.split`; the only
regular expressions are anchored, have bounded repeats over disjoint character classes and run
only on strings whose length was checked first, so the work is linear in the size of the two
snapshots (whose files the upload limits already bound). Error messages never repeat config text:
they name the file (only when it is a plain path), the line number, the snapshot, a fixed
description from this module and at most two keyword-shaped words of the line, taken after
:func:`changetwin.masking.mask_line`.

Example:
    >>> from changetwin.ios_blocks import parse_config
    >>> acl = "ip access-list extended GUEST_IN\\n {} ip any any\\n"
    >>> old = {"configs/edge.cfg": parse_config(acl.format("10 deny"))}
    >>> new = {"configs/edge.cfg": parse_config(acl.format("10 permit"))}
    >>> derive_change_type(old, new)
    <ChangeType.ACL: 'ACL'>
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from changetwin.errors import OutOfScopeChangeError
from changetwin.ios_blocks import (
    Block,
    BlockChange,
    BlockKind,
    ConfigLine,
    ParsedConfig,
    diff_snapshots,
    read_snapshot,
)
from changetwin.masking import mask_line
from changetwin.schema import ChangeType

__all__ = [
    "MAX_LISTED_FINDINGS",
    "OSPF_COMMANDS",
    "OUT_OF_SCOPE_COMMANDS",
    "BlockRef",
    "ChangeClassification",
    "LineClass",
    "LineVerdict",
    "ScopeFinding",
    "classify_change",
    "classify_line",
    "classify_snapshots",
    "derive_change_type",
]

LOGGER = logging.getLogger(__name__)

MAX_LISTED_FINDINGS: Final = 5
"""How many refused lines an error message lists; the rest are counted."""

OUT_OF_SCOPE_COMMANDS: Final[tuple[tuple[tuple[str, ...], str], ...]] = (
    (("ip", "nat"), "NAT"),
    (("crypto",), "VPN (crypto)"),
    (("tunnel",), "VPN (tunnel)"),
    (("ipv6",), "IPv6"),
    (("vrf",), "VRF"),
    (("ip", "vrf"), "VRF"),
    (("dot11",), "Wi-Fi"),
    (("ssid",), "Wi-Fi"),
    (("wlan",), "Wi-Fi"),
)
"""Leading command words (after an optional ``no``) of out-of-scope features, with their names.

They are checked on every changed line, in every block, before anything else, so for example
``ip nat inside`` on an interface is refused even when the rest of the change is a valid ACL edit.
"""

OSPF_COMMANDS: Final = frozenset(
    {
        "area",
        "auto-cost",
        "default-information",
        "default-metric",
        "distance",
        "distribute-list",
        "log-adjacency-changes",
        "maximum-paths",
        "network",
        "passive-interface",
        "redistribute",
        "router-id",
        "summary-address",
        "timers",
    }
)
"""First words (after an optional ``no``) accepted inside a ``router ospf N`` block."""

_REDISTRIBUTE_IN_SCOPE: Final = frozenset({"static", "connected", "ospf"})
_ACL_ACTIONS: Final = frozenset({"permit", "deny", "remark"})
_NUMBERED_IPV4_ACL_RANGES: Final = ((1, 199), (1300, 2699))
_NEUTRAL_HEADERS: Final = {"hostname": 2, "version": 2, "end": 1}
"""Neutral top-level commands and their exact number of words."""
_ETHERNET_TYPES: Final = frozenset(
    {"ethernet", "fastethernet", "gigabitethernet", "tengigabitethernet", "loopback"}
)
_VPN_INTERFACE_TYPES: Final = ("tunnel", "dialer", "virtual-template", "virtual-access")
_WIFI_INTERFACE_TYPES: Final = ("dot11radio", "wlan")
_MAX_INTERFACE_NAME: Final = 64
_INTERFACE_NAME: Final = re.compile(r"([A-Za-z][A-Za-z-]{0,39})([0-9]{1,4}(?:/[0-9]{1,4}){0,3})")
_MAX_FILE_LABEL: Final = 128
_FILE_LABEL: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")
_MAX_KEYWORD: Final = 32
_KEYWORD: Final = re.compile(r"[a-z][a-z-]{0,31}")
_PREFIX_WORDS: Final = frozenset({"ip", "ipv6", "no"})
_NO: Final = "no"
_COMMENT: Final = "!"
_ROUTER: Final = "router"
_OSPF: Final = "ospf"
_ROUTER_OSPF_WORDS: Final = 3
_STATIC_ROUTE_MIN_WORDS: Final = 5
_NAMED_ACL_WORDS: Final = 4
_MAX_ACL_DIGITS: Final = 4
_NUMBERED_ACL_MIN_WORDS: Final = 3
_ACCESS_GROUP_WORDS: Final = 4
_INTERFACE_WORDS: Final = 2
_ROUTE_VRF_INDEX: Final = 2
_BANNER_WITH_TYPE_WORDS: Final = 3
_DIRECTIONS: Final = frozenset({"in", "out"})
_CARET_C: Final = "^C"
_BANNER_TYPES: Final = frozenset(
    {"motd", "login", "exec", "incoming", "slip-ppp", "prompt-timeout", "config-save"}
)
_OLD: Final = "old"
_NEW: Final = "new"


class LineClass(StrEnum):
    """What one changed config line counts as for ``change_type``."""

    ACL = "acl"
    """An ACL entry, or an ACL applied to an interface."""
    ROUTE = "route"
    """A static route, or OSPF configuration."""
    NEUTRAL = "neutral"
    """Accepted, but not a change any rule checks (description, interface address, hostname)."""
    OUT_OF_SCOPE = "out_of_scope"
    """A feature ChangeTwin does not check (NAT, VPN, Wi-Fi, IPv6, VRF, other protocols)."""
    UNKNOWN = "unknown"
    """A line this module does not understand; refused, because the module fails closed."""


_REFUSED: Final = frozenset({LineClass.OUT_OF_SCOPE, LineClass.UNKNOWN})


@dataclass(frozen=True, slots=True)
class LineVerdict:
    """The class of one line and, for a refused line, why.

    Attributes:
        line_class: What the line counts as.
        reason: A fixed description from this module (never config text); empty when the line is
            accepted.
    """

    line_class: LineClass
    reason: str = ""


@dataclass(frozen=True, slots=True, order=True)
class BlockRef:
    """A changed block that set the change type: the file and the block name.

    Attributes:
        file: The snapshot-relative file name, for example ``configs/edge.cfg``.
        name: The block name, for example ``ip access-list extended GUEST_IN``.
    """

    file: str
    name: str


@dataclass(frozen=True, slots=True, order=True)
class ScopeFinding:
    """One refused changed line, described without repeating config text.

    Attributes:
        file: The file name, or ``a config file`` when the name is not a plain safe path.
        line: The 1-based line number in the snapshot named by ``snapshot``.
        snapshot: ``old`` for a removed line, ``new`` for an added one.
        reason: A fixed description from this module.
        keyword: At most two keyword-shaped words of the masked line (``ip nat``), or empty.
    """

    file: str
    line: int
    snapshot: str
    reason: str
    keyword: str

    def describe(self) -> str:
        """Return one plain-text sentence part for an error message.

        Returns:
            For example ``configs/edge.cfg line 12 (new): NAT ('ip nat')``.
        """
        shown = f" ('{self.keyword}')" if self.keyword else ""
        return f"{self.file} line {self.line} ({self.snapshot}): {self.reason}{shown}"


@dataclass(frozen=True, slots=True)
class ChangeClassification:
    """The change type of an upload and the blocks that set it.

    Attributes:
        change_type: ``ACL``, ``ROUTE`` or ``MIXED``.
        acl_blocks: The changed blocks with an ACL line, sorted.
        routing_blocks: The changed blocks with a routing line, sorted.
        missing_from_new: Files of the old snapshot that are not in the new one, sorted. They are
            not classified; the coverage gate reports them (C1).
    """

    change_type: ChangeType
    acl_blocks: tuple[BlockRef, ...]
    routing_blocks: tuple[BlockRef, ...]
    missing_from_new: tuple[str, ...]


_NEUTRAL: Final = LineVerdict(LineClass.NEUTRAL)
_ROUTE: Final = LineVerdict(LineClass.ROUTE)
_VRF: Final = LineVerdict(LineClass.OUT_OF_SCOPE, "VRF is out of scope")
_OTHER_PROTOCOL: Final = LineVerdict(
    LineClass.OUT_OF_SCOPE, "routing protocols other than OSPF and static routes are out of scope"
)

# ---------------------------------------------------------------- one line


def classify_line(kind: BlockKind, block_name: str, text: str) -> LineVerdict:
    """Return what one changed line of a block counts as.

    Pure, and linear in the length of ``text``. The verdict depends only on the block's kind and
    name and on the line itself, never on the order of blocks or files.

    Args:
        kind: The kind of the block the line belongs to.
        block_name: The block name (its header with single spaces), as in
            :attr:`changetwin.ios_blocks.Block.name`.
        text: The line without its line ending.

    Returns:
        The verdict. ``OUT_OF_SCOPE`` and ``UNKNOWN`` verdicts carry a reason.
    """
    if kind is BlockKind.BANNER:
        return _NEUTRAL
    words = text.split()
    if not words:
        return LineVerdict(LineClass.UNKNOWN, "a blank line inside a block")
    verdict = _out_of_scope(words)
    if verdict is None:
        context = _block_verdict(kind, block_name)
        refused = context.line_class in _REFUSED
        verdict = context if refused else _line_in_context(kind, block_name, text, words, context)
    return verdict


def _line_in_context(
    kind: BlockKind, block_name: str, text: str, words: list[str], context: LineVerdict
) -> LineVerdict:
    """Classify a line of a block whose header is accepted, by the block kind.

    Only a named ACL, ``router ospf N`` and an interface have a sub-mode. An indented line under
    a numbered ACL, an ``ip route`` line or a neutral top-level command is refused.
    """
    numbered = kind is BlockKind.ACL and block_name.startswith("access-list ")
    if not text[0].isspace():
        return _numbered_acl_line(words) if numbered else context
    if words[0] == _COMMENT:
        return _NEUTRAL
    router = kind is BlockKind.ROUTING and block_name.lower().startswith(_ROUTER)
    if kind is BlockKind.ACL and not numbered:
        return _named_acl_entry(words)
    if router:
        return _ospf_line(words)
    if kind is BlockKind.INTERFACE:
        return _interface_line(words)
    return LineVerdict(LineClass.UNKNOWN, "an indented line under a command that takes none")


def _strip_no(words: list[str]) -> list[str]:
    """Return the lower-case command words without a leading ``no``."""
    lower = [word.lower() for word in words]
    return lower[1:] if lower and lower[0] == _NO else lower


def _out_of_scope(words: list[str]) -> LineVerdict | None:
    """Return an out-of-scope verdict when the line's command is an out-of-scope feature."""
    command = _strip_no(words)
    for prefix, feature in OUT_OF_SCOPE_COMMANDS:
        if tuple(command[: len(prefix)]) == prefix:
            return LineVerdict(LineClass.OUT_OF_SCOPE, f"{feature} is out of scope")
    return None


def _block_verdict(kind: BlockKind, name: str) -> LineVerdict:
    """Return the verdict that a block's header gives to the block (pure)."""
    if kind is BlockKind.ACL:
        return _acl_header(name)
    if kind is BlockKind.ROUTING:
        return _routing_header(name)
    if kind is BlockKind.INTERFACE:
        return _interface_header(name)
    return _other_header(name)


def _acl_header(name: str) -> LineVerdict:
    """Classify an ACL block header: a named standard/extended ACL or a numbered IPv4 ACL."""
    words = name.split()
    if words[0] == "access-list":
        digits = words[1]
        number = int(digits) if len(digits) <= _MAX_ACL_DIGITS and digits.isdecimal() else 0
        if any(low <= number <= high for low, high in _NUMBERED_IPV4_ACL_RANGES):
            return LineVerdict(LineClass.ACL)
        return LineVerdict(
            LineClass.UNKNOWN, "a numbered access list outside the IPv4 ranges 1-199, 1300-2699"
        )
    if len(words) == _NAMED_ACL_WORDS:
        return LineVerdict(LineClass.ACL)
    return LineVerdict(LineClass.UNKNOWN, "an access-list header with extra words")


def _numbered_acl_line(words: list[str]) -> LineVerdict:
    """Classify one ``access-list N ...`` line of an accepted numbered ACL."""
    if len(words) >= _NUMBERED_ACL_MIN_WORDS and words[2].lower() in _ACL_ACTIONS:
        return LineVerdict(LineClass.ACL)
    return LineVerdict(LineClass.UNKNOWN, "an access-list line that is not permit, deny or remark")


def _named_acl_entry(words: list[str]) -> LineVerdict:
    """Classify one entry of a named ACL: ``[seq] permit|deny|remark ...``."""
    action = words[1:] if words[0].isdigit() else words
    if action and action[0].lower() in _ACL_ACTIONS:
        return LineVerdict(LineClass.ACL)
    return LineVerdict(LineClass.UNKNOWN, "an access-list entry that is not permit, deny or remark")


def _routing_header(name: str) -> LineVerdict:
    """Classify a routing block header: ``router ospf N`` or an IPv4 static route."""
    words = name.lower().split()
    return _router_header(words) if words[0] == _ROUTER else _static_route_header(words)


def _router_header(words: list[str]) -> LineVerdict:
    """Classify a ``router ...`` header: only ``router ospf N`` is in scope."""
    protocol = words[1] if len(words) > 1 else ""
    if "vrf" in words:
        return _VRF
    if protocol == "ospfv3":
        return LineVerdict(LineClass.OUT_OF_SCOPE, "IPv6 (OSPFv3) is out of scope")
    if protocol != _OSPF:
        return _OTHER_PROTOCOL
    if len(words) == _ROUTER_OSPF_WORDS and words[2].isdigit():
        return _ROUTE
    return LineVerdict(LineClass.UNKNOWN, "a router ospf header that is not 'router ospf N'")


def _static_route_header(words: list[str]) -> LineVerdict:
    """Classify an ``ip route ...`` line: only ``ip route PREFIX MASK ...`` (IPv4) is in scope."""
    if len(words) > _ROUTE_VRF_INDEX and words[_ROUTE_VRF_INDEX] == "vrf":
        return _VRF
    if len(words) >= _STATIC_ROUTE_MIN_WORDS and _is_ipv4(words[2]) and _is_ipv4_netmask(words[3]):
        return _ROUTE
    return LineVerdict(
        LineClass.UNKNOWN, "an ip route line that is not 'ip route PREFIX MASK NEXT-HOP'"
    )


def _is_ipv4(word: str) -> bool:
    """Return whether a word is a dotted-quad IPv4 address."""
    try:
        ipaddress.IPv4Address(word)
    except ValueError:
        return False
    return True


def _is_ipv4_netmask(word: str) -> bool:
    """Return whether a word is a dotted-quad IPv4 netmask (contiguous one bits)."""
    if not _is_ipv4(word):
        return False
    try:
        ipaddress.IPv4Network(f"0.0.0.0/{word}")
    except ValueError:
        return False
    return True


def _ospf_line(words: list[str]) -> LineVerdict:
    """Classify one sub-command of an accepted ``router ospf N`` block."""
    command = _strip_no(words)
    if "vrf" in command:
        return _VRF
    if command[:1] == ["redistribute"]:
        protocol = command[1] if len(command) > 1 else ""
        return _ROUTE if protocol in _REDISTRIBUTE_IN_SCOPE else _OTHER_PROTOCOL
    if command[:1] and command[0] in OSPF_COMMANDS:
        return _ROUTE
    return LineVerdict(LineClass.UNKNOWN, "an OSPF sub-command ChangeTwin does not classify")


def _interface_header(name: str) -> LineVerdict:
    """Classify an interface header: an Ethernet or loopback interface is neutral."""
    words = name.split()
    if len(words) != _INTERFACE_WORDS:
        return LineVerdict(LineClass.UNKNOWN, "an interface header with extra words")
    interface = words[1]
    lower = interface.lower()
    if lower.startswith(_VPN_INTERFACE_TYPES):
        return LineVerdict(
            LineClass.OUT_OF_SCOPE, "VPN (tunnel or dial-up interface) is out of scope"
        )
    if lower.startswith(_WIFI_INTERFACE_TYPES):
        return LineVerdict(LineClass.OUT_OF_SCOPE, "Wi-Fi is out of scope")
    found = _INTERFACE_NAME.fullmatch(interface) if len(interface) <= _MAX_INTERFACE_NAME else None
    if found is not None and found.group(1).lower() in _ETHERNET_TYPES:
        return LineVerdict(LineClass.NEUTRAL)
    return LineVerdict(
        LineClass.UNKNOWN, "an interface type other than Ethernet or loopback, or a subinterface"
    )


def _interface_line(words: list[str]) -> LineVerdict:
    """Classify one sub-command of an accepted Ethernet or loopback interface."""
    command = _strip_no(words)
    if command == ["shutdown"] or command[:1] == ["description"]:
        return LineVerdict(LineClass.NEUTRAL)
    if command[:2] == ["ip", "address"]:
        return LineVerdict(LineClass.NEUTRAL)
    if command[:2] == ["ip", "access-group"]:
        if len(command) == _ACCESS_GROUP_WORDS and command[3] in _DIRECTIONS:
            return LineVerdict(LineClass.ACL)
        return LineVerdict(LineClass.UNKNOWN, "an ip access-group line without in or out")
    if command[:2] == ["ip", _OSPF]:
        return LineVerdict(LineClass.ROUTE)
    return LineVerdict(LineClass.UNKNOWN, "an interface command ChangeTwin does not classify")


def _other_header(name: str) -> LineVerdict:
    """Classify any other top-level command: only hostname, version and end are neutral."""
    words = name.split()
    expected = _NEUTRAL_HEADERS.get(words[0].lower())
    if expected is not None and len(words) == expected:
        return LineVerdict(LineClass.NEUTRAL)
    return LineVerdict(LineClass.UNKNOWN, "a command ChangeTwin does not classify")


# ---------------------------------------------------------------- whole change


def _banner_closed(block: Block) -> bool:
    """Return whether a banner block cannot have swallowed later config lines.

    A one-line banner cannot. A multi-line banner is closed when its last line contains the
    delimiter that its header opened (``^C``, or the first character after ``banner [TYPE]``).
    """
    if len(block.lines) == 1:
        return True
    header = block.lines[0].text
    words = header.split(maxsplit=2)
    if len(words) > 1 and words[1].lower() in _BANNER_TYPES:
        rest = words[2] if len(words) == _BANNER_WITH_TYPE_WORDS else ""
    else:
        rest = header.split(maxsplit=1)[1] if len(words) > 1 else ""
    rest = rest.strip()
    if not rest:
        return False
    delimiter = _CARET_C if rest.startswith(_CARET_C) else rest[0]
    return delimiter in block.lines[-1].text


def _safe_file_label(file: str) -> str:
    """Return the file name when it is a plain safe path, else ``a config file``."""
    if len(file) <= _MAX_FILE_LABEL and _FILE_LABEL.fullmatch(file) and ".." not in file:
        return file
    return "a config file"


def _keyword(text: str) -> str:
    """Return at most two keyword-shaped words of the masked line, for an error message.

    Only lower-case words made of letters and hyphens are shown (``ip nat``, ``ntp``), never
    names, numbers, addresses or anything that could be a secret; the line is masked first.
    """
    masked, _ = mask_line(text[:4096])
    words = masked.split()

    def shaped(word: str) -> bool:
        return len(word) <= _MAX_KEYWORD and _KEYWORD.fullmatch(word) is not None

    if not words or not shaped(words[0]):
        return ""
    if words[0] in _PREFIX_WORDS and len(words) > 1 and shaped(words[1]):
        return f"{words[0]} {words[1]}"
    return words[0]


def _finding(file: str, line: ConfigLine, snapshot: str, reason: str) -> ScopeFinding:
    """Build a finding for one refused line."""
    return ScopeFinding(_safe_file_label(file), line.number, snapshot, reason, _keyword(line.text))


def _orphan_findings(file: str, old: ParsedConfig | None, new: ParsedConfig) -> list[ScopeFinding]:
    """Return findings for changed indented lines that belong to no block.

    The block diff cannot see such lines, but Batfish may still read them, so any change to them
    is refused.
    """
    old_orphans = (
        Counter(line.text.rstrip() for line in _orphans(old)) if old is not None else Counter[str]()
    )
    new_orphans = Counter(line.text.rstrip() for line in _orphans(new))
    reason = "an indented line outside every block"
    findings: list[ScopeFinding] = []
    for snapshot, config, other in ((_OLD, old, new_orphans), (_NEW, new, old_orphans)):
        if config is None:
            continue
        remaining = other.copy()
        for line in _orphans(config):
            key = line.text.rstrip()
            if remaining[key] > 0:
                remaining[key] -= 1
            else:
                findings.append(_finding(file, line, snapshot, reason))
    return findings


def _orphans(config: ParsedConfig) -> Iterable[ConfigLine]:
    """Yield the lines of a config that belong to no block and are not blank or ``!``."""
    for line, owner in zip(config.lines, config.owners, strict=True):
        if owner is None and line.text.strip() and not line.text.startswith(_COMMENT):
            yield line


def _change_lines(change: BlockChange) -> Iterable[tuple[str, ConfigLine]]:
    """Yield ``(snapshot, line)`` for every removed and added line of a block change."""
    for line in change.removed_lines:
        yield _OLD, line
    for line in change.added_lines:
        yield _NEW, line


def _banner_findings(file: str, change: BlockChange) -> list[ScopeFinding]:
    """Return a finding for each banner of a changed banner block that is not closed."""
    reason = "a banner that is not closed, which can hide config lines"
    return [
        _finding(file, block.lines[0], snapshot, reason)
        for snapshot, blocks in ((_OLD, change.old_blocks), (_NEW, change.new_blocks))
        for block in blocks
        if not _banner_closed(block)
    ]


def classify_change(
    old: Mapping[str, ParsedConfig], new: Mapping[str, ParsedConfig]
) -> ChangeClassification:
    """Derive the change type of an upload from its old and new snapshots (issue #5).

    Args:
        old: The old snapshot, from :func:`changetwin.ios_blocks.read_snapshot`.
        new: The new snapshot, keyed the same way.

    Returns:
        The change type and the ACL and routing blocks that set it.

    Raises:
        OutOfScopeChangeError: There is no change; the change touches neither ACL nor routing
            configuration; or a changed line is out of scope or not understood. The message is
            plain text and never repeats config text beyond a keyword.
    """
    missing = tuple(sorted(file for file in old if file not in new))
    findings: list[ScopeFinding] = []
    acl: set[BlockRef] = set()
    routing: set[BlockRef] = set()
    changed_blocks = 0
    kept_old = {file: config for file, config in old.items() if file in new}
    for file in sorted(new):
        findings.extend(_orphan_findings(file, kept_old.get(file), new[file]))
    for file_diff in diff_snapshots(kept_old, new):
        file = file_diff.file
        for change in file_diff.changes:
            changed_blocks += 1
            if change.kind is BlockKind.BANNER:
                findings.extend(_banner_findings(file, change))
            for snapshot, line in _change_lines(change):
                verdict = classify_line(change.kind, change.name, line.text)
                if verdict.line_class is LineClass.ACL:
                    acl.add(BlockRef(file, change.name))
                elif verdict.line_class is LineClass.ROUTE:
                    routing.add(BlockRef(file, change.name))
                elif verdict.line_class in _REFUSED:
                    findings.append(_finding(file, line, snapshot, verdict.reason))
    if findings:
        LOGGER.info("change refused: %d line(s) out of scope or not understood", len(findings))
        raise OutOfScopeChangeError(_refused_message(sorted(set(findings))))
    if not acl and not routing:
        raise OutOfScopeChangeError(_nothing_message(changed_blocks, len(missing)))
    change_type = (
        ChangeType.MIXED if acl and routing else ChangeType.ACL if acl else ChangeType.ROUTE
    )
    LOGGER.info(
        "change type %s: %d ACL block(s), %d routing block(s), %d file(s) missing from new",
        change_type.value,
        len(acl),
        len(routing),
        len(missing),
    )
    return ChangeClassification(change_type, tuple(sorted(acl)), tuple(sorted(routing)), missing)


def _refused_message(findings: list[ScopeFinding]) -> str:
    """Return the plain-text message for refused lines."""
    listed = "; ".join(finding.describe() for finding in findings[:MAX_LISTED_FINDINGS])
    more = len(findings) - MAX_LISTED_FINDINGS
    tail = f"; and {more} more" if more > 0 else ""
    return (
        "This change cannot be checked: it touches configuration that ChangeTwin does not check "
        "or does not understand. Only ACL changes, static routes and OSPF are in scope. "
        f"{listed}{tail}."
    )


def _nothing_message(changed_blocks: int, missing: int) -> str:
    """Return the plain-text message for a change with no ACL or routing line."""
    if changed_blocks:
        return (
            "This change cannot be checked: it changes no ACL and no routing configuration "
            f"(static route or OSPF); {changed_blocks} block(s) changed, all of them interface "
            "descriptions or addresses, host names or banners. Only ACL changes, static routes "
            "and OSPF are in scope."
        )
    if missing:
        return (
            "This change cannot be checked: the only difference is that "
            f"{missing} config file(s) of the old snapshot are missing from the new one. "
            "A missing file is an input gap, not a change."
        )
    return "This change cannot be checked: the old and new configs have no differences."


def derive_change_type(
    old: Mapping[str, ParsedConfig], new: Mapping[str, ParsedConfig]
) -> ChangeType:
    """Return only the change type of an upload (see :func:`classify_change`).

    Args:
        old: The old snapshot.
        new: The new snapshot.

    Returns:
        ``ACL``, ``ROUTE`` or ``MIXED``.

    Raises:
        OutOfScopeChangeError: As :func:`classify_change`.
    """
    return classify_change(old, new).change_type


def classify_snapshots(old_dir: Path, new_dir: Path) -> ChangeClassification:
    """Read two snapshot folders and classify the change between them.

    Both folders are only read (:func:`changetwin.ios_blocks.read_snapshot`).

    Args:
        old_dir: The old snapshot folder (it holds ``configs/``).
        new_dir: The new snapshot folder.

    Returns:
        The classification.

    Raises:
        ConfigTextError: A snapshot cannot be read.
        OutOfScopeChangeError: As :func:`classify_change`.
    """
    return classify_change(read_snapshot(old_dir), read_snapshot(new_dir))
