"""Advisory lint of changed Cisco IOS ACL blocks (module M1, ADR 0013 item 9, Phase 2 task 11).

Reviewers catch some risky ACL edits by eye; this module flags them in the diff with five fixed
codes (:class:`~changetwin.schema.LintCode`), before Batfish runs:

- ``PERMIT_IP_ANY_ANY``: an added permit line that matches every IPv4 packet (``permit ip any any``,
  and its spelled-out forms such as ``permit ip 0.0.0.0 255.255.255.255 any``; in a standard ACL,
  ``permit any``).
- ``DENY_REMOVED_ABOVE_PERMIT``: a removed deny line that sat above a permit line of the same ACL in
  the old config. It is not reported when the new ACL still has a deny line with exactly the same
  match (for example ``deny ... `` changed to ``deny ... log``).
- ``SHADOWED_LINE``: an added line that can never match, because one earlier line of the same ACL
  matches every packet it would match.
- ``SHADOWING_LINE``: an added line that matches every packet of one or more later lines, so they
  can never match any more.
- ``DENY_WITHOUT_LOG``: an added deny line without ``log`` or ``log-input`` in an ACL applied on the
  interface of a zone that rule R1 or R5 names (guest, payroll, printer, staff in the labs).

**Lint never changes a verdict.** Every public function here is pure: it reads parsed configs (and
optionally the inventory, the rules and Batfish ``filterLineReachability`` rows) and returns new,
immutable :class:`LintReport` values. Nothing here reads or builds a verdict, a rule result or a
:class:`~changetwin.schema.Result`; the caller copies ``LintReport.findings`` into ``Result.lint``
and nothing else (``tests/unit/test_acl_lint.py`` checks the imports and names of this module).

**What is understood.** Named ``ip access-list standard|extended NAME`` blocks and numbered
``access-list N`` blocks (standard 1-99 and 1300-1999, extended 100-199 and 2000-2699), with:

- an optional sequence number, ``permit`` or ``deny``, or a ``remark`` (ignored);
- extended: a protocol (``ip``, a known name such as ``tcp``, or 0-255), source and destination as
  ``any``, ``host A`` or ``A WILDCARD`` (any wildcard, also non-contiguous), ports for ``tcp`` and
  ``udp`` (``eq`` one or more ports, ``neq``, ``lt``, ``gt``, ``range``; numbers or a short list of
  IOS port names), then ``established`` (tcp only), ``log`` or ``log-input``;
- standard: a source (``any``, ``host A``, ``A`` or ``A WILDCARD``), then ``log``.

Addresses are parsed with :mod:`ipaddress`; config text is split into words, no regular expression
ever runs on it, so a long adversarial line costs linear time.

**Anything else is "not understood", never guessed.** Examples: ``object-group``, ``time-range``,
``fragments``, ICMP types, ``log`` with a cookie word, an unknown port name, a sequence-number order
that differs from the file order, a non-ASCII or over-long line. Such a line or block is listed in
:attr:`LintReport.not_understood` with the reason. A block with any not-understood item is
**incomplete**: the absence of a finding for it is *not* a clean result
(:meth:`LintReport.is_complete`). The findings that are reported stay true, because each one rests
only on lines that were understood (one covering line is enough to make a line unreachable).

**Limits (bounded work).** A changed ACL block with more than :data:`MAX_ACL_LINES` lines is not
linted (listed as not understood). The shadow checks of one run compare at most
:data:`MAX_COMPARISONS` pairs of lines; past that, the remaining blocks are listed as not
understood. At most :data:`MAX_FINDINGS` findings are kept (the schema limit); if more are found,
:attr:`LintReport.truncated` is true. Lines longer than :data:`MAX_LINE_CHARS` are not understood.

**Batfish confirmation.** :func:`confirm_with_batfish` sets ``batfish_confirmed`` on
``SHADOWED_LINE`` and ``SHADOWING_LINE`` findings from ``filterLineReachability`` rows, using what
experiment 10 of ``docs/batfish_notes.md`` measured: Batfish names lines by their text
(``<seq> <entry>``) and an added line that shadows others appears in ``Blocking_Lines``. Only lines
of named ACLs with a sequence number are matched; for any other line, and for devices Batfish was
not asked about, the value stays ``None`` (not checked). The single-line containment used here is a
subset of what Batfish finds (Batfish also reports a line hidden by several earlier lines together).

Example:
    >>> from changetwin.ios_blocks import parse_config
    >>> old = {"configs/edge.cfg": parse_config(
    ...     "ip access-list extended GUEST_IN\\n 10 deny ip 10.1.10.0 0.0.0.255 any\\n!\\n")}
    >>> new = {"configs/edge.cfg": parse_config(
    ...     "ip access-list extended GUEST_IN\\n 10 deny ip 10.1.10.0 0.0.0.255 any\\n"
    ...     " 20 permit tcp 10.1.10.0 0.0.0.255 any eq www\\n!\\n")}
    >>> report = lint_change(old, new)
    >>> [(f.code.value, f.line) for f in report.findings]
    [('SHADOWED_LINE', 3)]
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from ipaddress import AddressValueError, IPv4Address
from itertools import pairwise
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Final

from pydantic import ValidationError

from changetwin.errors import LintError
from changetwin.ios_blocks import (
    Block,
    BlockChange,
    BlockKind,
    ConfigLine,
    ParsedConfig,
    diff_snapshots,
)
from changetwin.schema import DEVICE_PATTERN, Inventory, LintCode, LintFinding, RuleId, RulesFile

__all__ = [
    "MAX_ACL_LINES",
    "MAX_COMPARISONS",
    "MAX_FINDINGS",
    "MAX_LINE_CHARS",
    "MESSAGES",
    "WATCHED_RULES",
    "LintReport",
    "NotUnderstood",
    "UnreachableLine",
    "confirm_with_batfish",
    "lint_change",
    "parse_unreachable_rows",
    "watched_acls",
]

LOGGER = logging.getLogger(__name__)

MAX_ACL_LINES: Final = 1000
"""Largest changed ACL block (lines, header included) that is linted."""

MAX_COMPARISONS: Final = 2_000_000
"""Most line-against-line comparisons the shadow checks make in one :func:`lint_change` run."""

MAX_FINDINGS: Final = 1000
"""Most findings kept; the same as the ``lint`` limit of :class:`~changetwin.schema.ResultBody`."""

MAX_LINE_CHARS: Final = 1000
"""Longest ACL line understood; the same as the schema limit for config text."""

WATCHED_RULES: Final = (RuleId.R1, RuleId.R5)
"""Rules whose source and destination zones make ``DENY_WITHOUT_LOG`` apply (ADR 0013 item 9)."""

MESSAGES: Final[Mapping[LintCode, str]] = MappingProxyType(
    {
        LintCode.PERMIT_IP_ANY_ANY: (
            "Advisory: this added line permits every IPv4 packet (permit ip any any)."
        ),
        LintCode.DENY_REMOVED_ABOVE_PERMIT: (
            "Advisory: this removed deny line sat above a permit line (line {other} of the old "
            "file) in the same ACL, so traffic it denied may now be permitted."
        ),
        LintCode.SHADOWED_LINE: (
            "Advisory: this added line can never match, because line {other} above it already "
            "matches every packet it would match."
        ),
        LintCode.SHADOWING_LINE: (
            "Advisory: this added line matches every packet of {count} later line(s), first at "
            "line {other}, so they can never match."
        ),
        LintCode.DENY_WITHOUT_LOG: (
            "Advisory: this added deny line has no log keyword, in an ACL applied on a zone that "
            "rule R1 or R5 protects."
        ),
    }
)
"""The fixed message template of each code; only line numbers and counts are filled in."""

_ALL_BITS: Final = 0xFFFFFFFF
_MAX_PORT: Final = 65535
_MAX_PROTOCOL: Final = 255
_MAX_SEQUENCE: Final = 2_147_483_647
_ALL_PORTS: Final[tuple[tuple[int, int], ...]] = ((0, _MAX_PORT),)
_TCP: Final = 6
_UDP: Final = 17
_PERMIT: Final = "permit"
_DENY: Final = "deny"
_REMARK: Final = "remark"
_ANY: Final = "any"
_HOST: Final = "host"
_LOG_WORDS: Final = frozenset({"log", "log-input"})
_ESTABLISHED: Final = "established"
_NUMBERED_STANDARD: Final = ((1, 99), (1300, 1999))
_NUMBERED_EXTENDED: Final = ((100, 199), (2000, 2699))
_NAMED_HEADER_WORDS: Final = 4
_NUMBERED_PREFIX_WORDS: Final = 2
_TAB: Final = "\t"
_FIRST_PRINTABLE: Final = 0x20
_LAST_PRINTABLE: Final = 0x7E
_SOURCE_SEPARATOR: Final = ": "
_CONFIG_PATH_PARTS: Final = 2
_ORDER_UNKNOWN: Final = (
    "sequence numbers are missing on some lines or not increasing in file order; "
    "order-based checks skipped"
)
_DEVICE: Final = re.compile(DEVICE_PATTERN)
"""Device names; only ever matched against a snapshot file name, never against config text."""

_PROTOCOLS: Final[Mapping[str, int]] = MappingProxyType(
    {
        "icmp": 1,
        "igmp": 2,
        "ipinip": 4,
        "tcp": _TCP,
        "udp": _UDP,
        "gre": 47,
        "esp": 50,
        "ahp": 51,
        "eigrp": 88,
        "ospf": 89,
        "pim": 103,
    }
)
"""IOS protocol keywords and their IP protocol numbers (``ip`` means every protocol)."""

_TCP_PORTS: Final[Mapping[str, int]] = MappingProxyType(
    {
        "bgp": 179,
        "domain": 53,
        "ftp": 21,
        "ftp-data": 20,
        "ident": 113,
        "nntp": 119,
        "pop3": 110,
        "smtp": 25,
        "tacacs": 49,
        "telnet": 23,
        "whois": 43,
        "www": 80,
    }
)
_UDP_PORTS: Final[Mapping[str, int]] = MappingProxyType(
    {
        "bootpc": 68,
        "bootps": 67,
        "domain": 53,
        "isakmp": 500,
        "ntp": 123,
        "rip": 520,
        "snmp": 161,
        "snmptrap": 162,
        "syslog": 514,
        "tacacs": 49,
        "tftp": 69,
    }
)
"""IOS port names understood; any other name makes the line not understood."""


# ---------------------------------------------------------------- public types


@dataclass(frozen=True, slots=True)
class NotUnderstood:
    """A line or block the lint could not read, so the lint of its block is incomplete.

    Attributes:
        file: The snapshot-relative config file, for example ``configs/edge.cfg``.
        block: The block name, or ``None`` when the whole file was skipped.
        line: The 1-based line (old file for a removed line, new file otherwise), or ``None``.
        text: The line text without surrounding whitespace (untrusted, plain text only), or ``""``.
        reason: Why it was not understood (fixed wording).
    """

    file: str
    block: str | None
    line: int | None
    text: str
    reason: str


@dataclass(frozen=True, slots=True)
class LintReport:
    """The advisory lint of one change. It never changes a verdict.

    Attributes:
        findings: The findings, sorted by :meth:`~changetwin.schema.LintFinding.sort_key` and
            listed once each; copy them into ``Result.lint``.
        not_understood: Lines and blocks the lint could not read, sorted. A block listed here was
            linted only in part, so no finding for it does not mean it is clean.
        truncated: True when more than :data:`MAX_FINDINGS` findings were found and only the first
            ones (in sort order) are kept.
    """

    findings: tuple[LintFinding, ...] = ()
    not_understood: tuple[NotUnderstood, ...] = ()
    truncated: bool = False

    def incomplete_blocks(self) -> frozenset[tuple[str, str | None]]:
        """Return the ``(file, block)`` pairs whose lint is incomplete.

        Returns:
            One pair per file and block in :attr:`not_understood` (``block`` is ``None`` for a
            file that was skipped as a whole).
        """
        return frozenset((item.file, item.block) for item in self.not_understood)

    def is_complete(self) -> bool:
        """Return whether every changed ACL block was fully linted and nothing was cut off.

        Returns:
            True only when nothing is listed as not understood and :attr:`truncated` is false.
            Only then does an empty :attr:`findings` mean "no finding".
        """
        return not self.not_understood and not self.truncated


@dataclass(frozen=True, slots=True)
class UnreachableLine:
    """One ``filterLineReachability`` row, as measured in experiment 10.

    Attributes:
        sources: ``(node, acl)`` pairs from the ``Sources`` column (``"edge: GUEST_IN"``).
        line: ``Unreachable_Line``, the line text (``<seq> <entry>``).
        blocking: ``Blocking_Lines``, the texts of the lines that hide it.
        different_action: ``Different_Action``, or ``None`` when Batfish gave no value.
    """

    sources: tuple[tuple[str, str], ...]
    line: str
    blocking: tuple[str, ...]
    different_action: bool | None


# ---------------------------------------------------------------- the ACL model


class _AclType(StrEnum):
    """Standard ACLs match the source only; extended ones match protocol, addresses and ports."""

    STANDARD = "standard"
    EXTENDED = "extended"


@dataclass(frozen=True, slots=True)
class _Address:
    """An address with a wildcard mask: a set bit in ``wildcard`` means "any value here"."""

    address: int
    wildcard: int

    def covers(self, other: _Address) -> bool:
        """Return whether every address ``other`` matches is also matched by this one."""
        fixed = ~self.wildcard & _ALL_BITS
        return (other.wildcard & fixed) == 0 and ((self.address ^ other.address) & fixed) == 0

    @property
    def is_any(self) -> bool:
        """Return whether it matches every address."""
        return self.wildcard == _ALL_BITS


_ANY_ADDRESS: Final = _Address(0, _ALL_BITS)


@dataclass(frozen=True, slots=True)
class _Entry:
    """One understood ``permit`` or ``deny`` line of an ACL."""

    line: ConfigLine
    sequence: int | None
    action: str
    protocol: int | None
    source: _Address
    source_ports: tuple[tuple[int, int], ...]
    destination: _Address
    destination_ports: tuple[tuple[int, int], ...]
    established: bool
    log: bool

    def covers(self, other: _Entry) -> bool:
        """Return whether this line matches every packet ``other`` matches."""
        return (
            (self.protocol is None or self.protocol == other.protocol)
            and self.source.covers(other.source)
            and self.destination.covers(other.destination)
            and _ports_cover(self.source_ports, other.source_ports)
            and _ports_cover(self.destination_ports, other.destination_ports)
            and (other.established or not self.established)
        )

    def same_match(self, other: _Entry) -> bool:
        """Return whether both lines match exactly the same packets."""
        return self.covers(other) and other.covers(self)

    @property
    def matches_everything(self) -> bool:
        """Return whether the line matches every IPv4 packet."""
        return (
            self.protocol is None
            and self.source.is_any
            and self.destination.is_any
            and not self.established
        )


@dataclass(frozen=True, slots=True)
class _Problem:
    """Why a line is not understood."""

    reason: str


@dataclass(frozen=True, slots=True)
class _Acl:
    """The entries of one ACL (all blocks with its name, in file order) and what was not read."""

    entries: tuple[_Entry, ...]
    problems: tuple[tuple[ConfigLine, str], ...]
    order_known: bool


@dataclass(slots=True)
class _Budget:
    """The comparisons the shadow checks may still make in this run (local, never global)."""

    left: int


@dataclass(slots=True)
class _Collector:
    """Findings and not-understood items gathered during one run (local, never global)."""

    findings: list[LintFinding] = field(default_factory=list)
    not_understood: list[NotUnderstood] = field(default_factory=list)


# ---------------------------------------------------------------- public functions


def lint_change(
    old: Mapping[str, ParsedConfig],
    new: Mapping[str, ParsedConfig],
    watched: Mapping[str, frozenset[str]] | None = None,
) -> LintReport:
    """Lint the ACL blocks that differ between two snapshots (pure; advisory only).

    Args:
        old: The old snapshot, file name (``configs/edge.cfg``) to parsed config, as from
            :func:`~changetwin.ios_blocks.read_snapshot`.
        new: The new snapshot, in the same form.
        watched: For ``DENY_WITHOUT_LOG``: device name to the names of ACLs applied on the
            interface of a watched zone, as from :func:`watched_acls`. ``None`` or a missing device
            means no ACL of that device is watched.

    Returns:
        The report. ``batfish_confirmed`` is ``None`` on every finding; see
        :func:`confirm_with_batfish`.
    """
    watched = watched or {}
    budget = _Budget(MAX_COMPARISONS)
    out = _Collector()
    for diff in diff_snapshots(old, new):
        acl_changes = [change for change in diff.changes if change.kind is BlockKind.ACL]
        if not acl_changes:
            continue
        device = _device_of(diff.file)
        if device is None:
            out.not_understood.append(
                NotUnderstood(diff.file, None, None, "", "file name is not configs/<device>.cfg")
            )
            continue
        acls = watched.get(device, frozenset())
        for change in acl_changes:
            _lint_block(_Where(device, diff.file, change.name, out), change, acls, budget)
    return _report(out.findings, out.not_understood)


def watched_acls(
    inventory: Inventory, rules: RulesFile, snapshot: Mapping[str, ParsedConfig]
) -> dict[str, frozenset[str]]:
    """Return the ACLs applied on an interface of a zone named by rule R1 or R5 (pure).

    Args:
        inventory: The inventory of the snapshot (zones give the device and interface).
        rules: The rules; the source and destination zones of :data:`WATCHED_RULES` are used.
        snapshot: The snapshot whose interface blocks are read (normally the new one).

    Returns:
        Device name to the ACL names in ``ip access-group NAME in|out`` lines of those interfaces.
        A device or interface without a config or an access group is left out.
    """
    zones: set[str] = set()
    for rule in rules.rules:
        if rule.id in WATCHED_RULES:
            zones.add(rule.src)
            if rule.dst is not None:
                zones.add(rule.dst)
    by_device: dict[str, ParsedConfig] = {}
    for file, config in snapshot.items():
        device = _device_of(file)
        if device is not None:
            by_device[device] = config
    found: dict[str, set[str]] = {}
    for zone in inventory.zones:
        zone_config = by_device.get(zone.device)
        if zone.name not in zones or zone_config is None:
            continue
        for block in zone_config.blocks_named(f"interface {zone.interface}"):
            for line in block.lines[1:]:
                words = line.text.split()
                if (
                    len(words) == _NAMED_HEADER_WORDS
                    and words[:2] == ["ip", "access-group"]
                    and words[3] in {"in", "out"}
                ):
                    found.setdefault(zone.device, set()).add(words[2])
    return {device: frozenset(names) for device, names in sorted(found.items())}


def parse_unreachable_rows(rows: Sequence[object]) -> tuple[UnreachableLine, ...]:
    """Read raw ``filterLineReachability`` rows (pure); the shape is checked, nothing is guessed.

    Args:
        rows: The ``rows`` of the answer element, as plain JSON values.

    Returns:
        One :class:`UnreachableLine` per row, in row order.

    Raises:
        LintError: A row is not an object, or ``Sources``, ``Unreachable_Line`` or
            ``Blocking_Lines`` has the wrong type, or a source is not ``node: acl``.
    """
    parsed: list[UnreachableLine] = []
    for index, row in enumerate(rows):
        where = f"filterLineReachability row {index}"
        if not isinstance(row, Mapping):
            raise LintError(f"{where} is not an object")
        line = row.get("Unreachable_Line")
        if not isinstance(line, str):
            raise LintError(f"{where}: Unreachable_Line is not text")
        different = row.get("Different_Action")
        if different is not None and not isinstance(different, bool):
            raise LintError(f"{where}: Different_Action is not true, false or null")
        sources = tuple(_source(text, where) for text in _texts(row.get("Sources"), where))
        blocking = _texts(row.get("Blocking_Lines"), where)
        parsed.append(UnreachableLine(sources, line, blocking, different))
    return tuple(parsed)


def confirm_with_batfish(
    report: LintReport, rows: Iterable[UnreachableLine], checked_devices: Iterable[str]
) -> LintReport:
    """Set ``batfish_confirmed`` on shadow findings from ``filterLineReachability`` (pure).

    A ``SHADOWED_LINE`` finding is confirmed when Batfish reports its line as unreachable in the
    same device and ACL; a ``SHADOWING_LINE`` finding when its line is in ``Blocking_Lines`` of a
    row of the same device and ACL (experiment 10). Lines are compared as text with runs of
    whitespace made single. A finding stays ``None`` (not checked) when its device is not in
    ``checked_devices`` or its line is not a named-ACL line with a sequence number (the only form
    measured). Other codes are never touched.

    Args:
        report: The report from :func:`lint_change`.
        rows: The rows Batfish returned for ``checked_devices`` (:func:`parse_unreachable_rows`).
        checked_devices: The devices the question was asked for.

    Returns:
        A new report; findings stay sorted and unique.
    """
    unreachable: set[tuple[str, str, str]] = set()
    blocking: set[tuple[str, str, str]] = set()
    for row in rows:
        for node, acl in row.sources:
            unreachable.add((node, acl, _normalise(row.line)))
            blocking.update((node, acl, _normalise(text)) for text in row.blocking)
    devices = frozenset(checked_devices)
    confirmed: list[LintFinding] = []
    for finding in report.findings:
        named = _named_acl(finding.block)
        if (
            finding.code not in {LintCode.SHADOWED_LINE, LintCode.SHADOWING_LINE}
            or finding.device not in devices
            or named is None
            or not _has_sequence(finding.text)
        ):
            confirmed.append(finding)
            continue
        key = (finding.device, named, _normalise(finding.text))
        table = unreachable if finding.code is LintCode.SHADOWED_LINE else blocking
        confirmed.append(finding.model_copy(update={"batfish_confirmed": key in table}))
    return replace(report, findings=tuple(sorted(confirmed, key=LintFinding.sort_key)))


# ---------------------------------------------------------------- block lint


@dataclass(frozen=True, slots=True)
class _Where:
    """The device, file and block a finding belongs to, and where it is collected (one run)."""

    device: str
    file: str
    block: str
    out: _Collector

    def problem(self, line: ConfigLine, reason: str) -> None:
        """Record a not-understood line of this block."""
        self.out.not_understood.append(
            NotUnderstood(self.file, self.block, line.number, _shown(line), reason)
        )

    def emit(self, code: LintCode, line: ConfigLine, **values: int) -> None:
        """Build one finding through the schema model; a value it refuses is not understood."""
        try:
            finding = LintFinding(
                code=code,
                device=self.device,
                file=self.file,
                block=self.block,
                line=line.number,
                text=_shown(line),
                message=MESSAGES[code].format(**values),
                batfish_confirmed=None,
            )
        except ValidationError:
            self.problem(line, "finding does not fit the result format")
            return
        self.out.findings.append(finding)


def _lint_block(
    where: _Where, change: BlockChange, watched: frozenset[str], budget: _Budget
) -> None:
    """Lint one changed ACL block and record its findings and not-understood items."""
    acl_type = _acl_type(where.block)
    size = max(_size(change.old_blocks), _size(change.new_blocks))
    if acl_type is None or size > MAX_ACL_LINES:
        header = (change.new_blocks or change.old_blocks)[0].lines[0]
        where.problem(
            header,
            "ACL header form is not understood"
            if acl_type is None
            else f"ACL block has more than {MAX_ACL_LINES} lines; not linted",
        )
        return
    numbered = _is_numbered(where.block)
    old_acl = _read_acl(change.old_blocks, acl_type, numbered=numbered)
    new_acl = _read_acl(change.new_blocks, acl_type, numbered=numbered)
    removed = {line.number for line in change.removed_lines}
    added = {line.number for line in change.added_lines}
    # An unread old line matters only when lines were removed (it may be the permit below a
    # removed deny); an unread new line always matters, as it can hide or be hidden by an added one.
    for line, reason in (*(old_acl.problems if removed else ()), *new_acl.problems):
        where.problem(line, reason)
    acl_name = _name_of_acl(where.block)
    for entry in new_acl.entries:
        if entry.line.number not in added:
            continue
        if entry.action == _PERMIT and entry.matches_everything:
            where.emit(LintCode.PERMIT_IP_ANY_ANY, entry.line)
        if entry.action == _DENY and not entry.log and acl_name in watched:
            where.emit(LintCode.DENY_WITHOUT_LOG, entry.line)
    _check_removed_denies(where, old_acl, new_acl, removed)
    _check_shadows(where, new_acl, added, budget)


def _check_removed_denies(where: _Where, old_acl: _Acl, new_acl: _Acl, removed: set[int]) -> None:
    """Add ``DENY_REMOVED_ABOVE_PERMIT`` for removed deny lines that sat above a permit."""
    if not any(entry.line.number in removed for entry in old_acl.entries):
        return
    if not old_acl.order_known:
        where.problem(old_acl.entries[0].line, _ORDER_UNKNOWN)
        return
    for index, entry in enumerate(old_acl.entries):
        if entry.line.number not in removed or entry.action != _DENY:
            continue
        permit = next((e for e in old_acl.entries[index + 1 :] if e.action == _PERMIT), None)
        kept = any(e.action == _DENY and e.same_match(entry) for e in new_acl.entries)
        if permit is not None and not kept:
            where.emit(LintCode.DENY_REMOVED_ABOVE_PERMIT, entry.line, other=permit.line.number)


def _check_shadows(where: _Where, acl: _Acl, added: set[int], budget: _Budget) -> None:
    """Add ``SHADOWED_LINE`` and ``SHADOWING_LINE`` for the added lines of one ACL."""
    positions = [i for i, entry in enumerate(acl.entries) if entry.line.number in added]
    if not positions:
        return
    if not acl.order_known:
        where.problem(acl.entries[0].line, _ORDER_UNKNOWN)
        return
    cost = len(positions) * len(acl.entries)
    if cost > budget.left:
        where.problem(
            acl.entries[positions[0]].line,
            f"work limit of {MAX_COMPARISONS} comparisons reached; shadow checks skipped",
        )
        return
    budget.left -= cost
    for position in positions:
        entry = acl.entries[position]
        cover = next((e for e in acl.entries[:position] if e.covers(entry)), None)
        if cover is not None:
            where.emit(LintCode.SHADOWED_LINE, entry.line, other=cover.line.number)
        hidden = [e for e in acl.entries[position + 1 :] if entry.covers(e)]
        if hidden:
            where.emit(
                LintCode.SHADOWING_LINE, entry.line, count=len(hidden), other=hidden[0].line.number
            )


def _report(findings: list[LintFinding], not_understood: list[NotUnderstood]) -> LintReport:
    """Sort, de-duplicate and cap the gathered items."""
    unique = sorted(set(findings), key=LintFinding.sort_key)
    truncated = len(unique) > MAX_FINDINGS
    if truncated:
        LOGGER.warning(
            "ACL lint found %d findings; keeping the first %d", len(unique), MAX_FINDINGS
        )
    items = sorted(
        set(not_understood),
        key=lambda i: (i.file, i.block or "", i.line or 0, i.text, i.reason),
    )
    return LintReport(tuple(unique[:MAX_FINDINGS]), tuple(items), truncated)


# ---------------------------------------------------------------- reading ACL lines


def _read_acl(blocks: Sequence[Block], acl_type: _AclType, *, numbered: bool) -> _Acl:
    """Read every line of the blocks of one ACL into entries and problems."""
    entries: list[_Entry] = []
    problems: list[tuple[ConfigLine, str]] = []
    for block in blocks:
        lines = block.lines if numbered else block.lines[1:]
        if not numbered:
            extra = block.lines[0].text.split()[_NAMED_HEADER_WORDS:]
            if extra:
                problems.append((block.lines[0], "words after the ACL name are not understood"))
        for line in lines:
            result = _read_line(line, acl_type, numbered=numbered)
            if isinstance(result, _Entry):
                entries.append(result)
            elif isinstance(result, _Problem):
                problems.append((line, result.reason))
    return _Acl(tuple(entries), tuple(problems), _order_known(entries))


def _order_known(entries: Sequence[_Entry]) -> bool:
    """Return whether file order is evaluation order: no numbers, or strictly increasing ones."""
    known = [entry.sequence for entry in entries if entry.sequence is not None]
    if not known:
        return True
    return len(known) == len(entries) and all(a < b for a, b in pairwise(known))


def _read_line(line: ConfigLine, acl_type: _AclType, *, numbered: bool) -> _Entry | _Problem | None:
    """Read one ACL line: an entry, ``None`` for a remark or ``!``, or a problem."""
    try:
        words = _entry_words(line, numbered=numbered)
        if words is None:
            return None
        sequence, action, rest = words
        cursor = _Cursor(rest)
        if acl_type is _AclType.STANDARD:
            return _standard_entry(line, sequence, action, cursor)
        return _extended_entry(line, sequence, action, cursor)
    except _NotUnderstoodError as exc:
        return _Problem(str(exc))


def _entry_words(
    line: ConfigLine, *, numbered: bool
) -> tuple[int | None, str, tuple[str, ...]] | None:
    """Return ``(sequence, action, other words)`` of a line, ``None`` for a remark, or fail."""
    text = line.text
    if len(text) > MAX_LINE_CHARS:
        raise _NotUnderstoodError(f"line is longer than {MAX_LINE_CHARS} characters")
    if not all(_FIRST_PRINTABLE <= ord(c) <= _LAST_PRINTABLE or c == _TAB for c in text):
        raise _NotUnderstoodError("line has characters other than printable ASCII")
    words = text.split()
    if not words or words[0].startswith("!"):
        return None
    if numbered:
        if text[0].isspace() or len(words) <= _NUMBERED_PREFIX_WORDS:
            raise _NotUnderstoodError("numbered ACL line form is not understood")
        words = words[_NUMBERED_PREFIX_WORDS:]
    sequence: int | None = None
    if not numbered and _is_number(words[0]):
        sequence = int(words[0])
        if not 1 <= sequence <= _MAX_SEQUENCE:
            raise _NotUnderstoodError("sequence number is out of range")
        words = words[1:]
        if not words:
            raise _NotUnderstoodError("line has a sequence number and nothing else")
    action = words[0].lower()
    if action == _REMARK:
        return None
    if action not in {_PERMIT, _DENY}:
        raise _NotUnderstoodError("only permit, deny and remark lines are understood")
    return sequence, action, tuple(words[1:])


class _NotUnderstoodError(Exception):
    """Internal signal: the words of a line are not a form this module understands.

    It never leaves this module: :func:`_read_line` turns it into a :class:`_Problem`.
    """


@dataclass(slots=True)
class _Cursor:
    """Reads the words of one line from left to right."""

    words: tuple[str, ...]
    index: int = 0

    def peek(self) -> str | None:
        """Return the next word in lower case, or ``None`` at the end."""
        return self.words[self.index].lower() if self.index < len(self.words) else None

    def take(self, what: str) -> str:
        """Return the next word and move on, or fail naming what was expected."""
        word = self.peek()
        if word is None:
            raise _NotUnderstoodError(f"line ends where {what} was expected")
        self.index += 1
        return word


def _standard_entry(line: ConfigLine, sequence: int | None, action: str, cursor: _Cursor) -> _Entry:
    """Read the rest of a standard ACL line: a source, then an optional ``log``."""
    word = cursor.take("a source")
    if word == _ANY:
        source = _ANY_ADDRESS
    elif word == _HOST:
        source = _Address(_ipv4(cursor.take("a host address")), 0)
    else:
        address = _ipv4(word)
        following = cursor.peek()
        wildcard = 0
        if following is not None and following not in _LOG_WORDS:
            wildcard = _ipv4(cursor.take("a wildcard"))
        source = _Address(address, wildcard)
    log = _options(cursor, allow_established=False)[1]
    return _Entry(
        line, sequence, action, None, source, _ALL_PORTS, _ANY_ADDRESS, _ALL_PORTS, False, log
    )


def _extended_entry(line: ConfigLine, sequence: int | None, action: str, cursor: _Cursor) -> _Entry:
    """Read the rest of an extended ACL line: protocol, source, ports, destination, options."""
    protocol = _protocol(cursor.take("a protocol"))
    has_ports = protocol in {_TCP, _UDP}
    source = _address(cursor)
    source_ports = _ports(cursor, protocol) if has_ports else _ALL_PORTS
    destination = _address(cursor)
    destination_ports = _ports(cursor, protocol) if has_ports else _ALL_PORTS
    established, log = _options(cursor, allow_established=protocol == _TCP)
    return _Entry(
        line,
        sequence,
        action,
        protocol,
        source,
        source_ports,
        destination,
        destination_ports,
        established,
        log,
    )


def _protocol(word: str) -> int | None:
    """Return the protocol number, ``None`` for ``ip``, or fail."""
    if word == "ip":
        return None
    if word in _PROTOCOLS:
        return _PROTOCOLS[word]
    if _is_number(word) and int(word) <= _MAX_PROTOCOL:
        return int(word)
    raise _NotUnderstoodError("the protocol is not understood")


def _address(cursor: _Cursor) -> _Address:
    """Read ``any``, ``host A`` or ``A WILDCARD``."""
    word = cursor.take("an address")
    if word == _ANY:
        return _ANY_ADDRESS
    if word == _HOST:
        return _Address(_ipv4(cursor.take("a host address")), 0)
    return _Address(_ipv4(word), _ipv4(cursor.take("a wildcard")))


def _ports(cursor: _Cursor, protocol: int | None) -> tuple[tuple[int, int], ...]:
    """Read an optional port match (``eq``, ``neq``, ``lt``, ``gt``, ``range``)."""
    operator = cursor.peek()
    if operator not in {"eq", "neq", "lt", "gt", "range"}:
        return _ALL_PORTS
    cursor.take("a port operator")
    first = _port(cursor.take("a port"), protocol)
    if operator == "eq":
        values = [first]
        while (word := cursor.peek()) is not None and _is_port(word, protocol):
            values.append(_port(cursor.take("a port"), protocol))
        ranges = _merge([(value, value) for value in values])
    elif operator == "neq":
        ranges = _merge([(0, first - 1), (first + 1, _MAX_PORT)])
    elif operator == "lt":
        ranges = _merge([(0, first - 1)])
    elif operator == "gt":
        ranges = _merge([(first + 1, _MAX_PORT)])
    else:
        ranges = _merge([(first, _port(cursor.take("the end of a port range"), protocol))])
    if not ranges:
        raise _NotUnderstoodError("port match matches no port")
    return ranges


def _options(cursor: _Cursor, *, allow_established: bool) -> tuple[bool, bool]:
    """Read the trailing options; return ``(established, log)``."""
    established = log = False
    while (word := cursor.peek()) is not None:
        cursor.take("an option")
        if word == _ESTABLISHED and allow_established and not established:
            established = True
        elif word in _LOG_WORDS and not log:
            log = True
        else:
            raise _NotUnderstoodError("a word after the match is not an option understood here")
    return established, log


def _ipv4(word: str) -> int:
    """Return a dotted IPv4 address as an integer, or fail (parsed by :mod:`ipaddress`)."""
    try:
        return int(IPv4Address(word))
    except AddressValueError:
        raise _NotUnderstoodError("an address or wildcard is not a dotted IPv4 address") from None


def _port(word: str, protocol: int | None) -> int:
    """Return a port number or a known port name's number, or fail."""
    if _is_number(word) and int(word) <= _MAX_PORT:
        return int(word)
    names = _TCP_PORTS if protocol == _TCP else _UDP_PORTS
    if word in names:
        return names[word]
    raise _NotUnderstoodError("a port is not a number or a port name understood here")


def _is_port(word: str, protocol: int | None) -> bool:
    """Return whether a word is a port this module understands."""
    names = _TCP_PORTS if protocol == _TCP else _UDP_PORTS
    return (_is_number(word) and int(word) <= _MAX_PORT) or word in names


def _merge(ranges: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """Return port ranges sorted and merged; empty ranges (``lt 0``) are dropped."""
    merged: list[tuple[int, int]] = []
    for low, high in sorted(r for r in ranges if r[0] <= r[1]):
        if merged and low <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return tuple(merged)


def _ports_cover(outer: tuple[tuple[int, int], ...], inner: tuple[tuple[int, int], ...]) -> bool:
    """Return whether every port in ``inner`` is in ``outer`` (both merged)."""
    return all(any(lo <= low and high <= hi for lo, hi in outer) for low, high in inner)


# ---------------------------------------------------------------- small helpers


def _is_number(word: str) -> bool:
    """Return whether a word is ASCII digits only (``str.isdigit`` alone accepts other digits)."""
    return word.isascii() and word.isdigit() and len(word) <= len(str(_MAX_SEQUENCE))


def _in_ranges(number: int, ranges: Iterable[tuple[int, int]]) -> bool:
    """Return whether a number lies in one of the inclusive ranges."""
    return any(low <= number <= high for low, high in ranges)


def _is_numbered(name: str) -> bool:
    """Return whether a block name is a numbered ACL (``access-list 101``)."""
    words = name.split()
    return len(words) == _NUMBERED_PREFIX_WORDS and words[0] == "access-list"


def _acl_type(name: str) -> _AclType | None:
    """Return the ACL type from a block name, or ``None`` when the form is not understood."""
    words = name.split()
    if _is_numbered(name):
        if not _is_number(words[1]):
            return None
        number = int(words[1])
        if _in_ranges(number, _NUMBERED_STANDARD):
            return _AclType.STANDARD
        return _AclType.EXTENDED if _in_ranges(number, _NUMBERED_EXTENDED) else None
    if len(words) >= _NAMED_HEADER_WORDS and [w.lower() for w in words[:2]] == [
        "ip",
        "access-list",
    ]:
        kind = words[2].lower()
        if kind in {_AclType.STANDARD, _AclType.EXTENDED}:
            return _AclType(kind)
    return None


def _name_of_acl(block: str) -> str:
    """Return the ACL name of a block name (``GUEST_IN``, or ``101`` for ``access-list 101``)."""
    words = block.split()
    if _is_numbered(block):
        return words[1]
    return words[3] if len(words) >= _NAMED_HEADER_WORDS else ""


def _named_acl(block: str) -> str | None:
    """Return the ACL name of a named ACL block, or ``None`` for a numbered one."""
    return None if _is_numbered(block) else _name_of_acl(block) or None


def _has_sequence(text: str) -> bool:
    """Return whether an ACL line starts with a sequence number."""
    words = text.split()
    return bool(words) and _is_number(words[0])


def _size(blocks: Sequence[Block]) -> int:
    """Return the number of lines in the blocks."""
    return sum(len(block.lines) for block in blocks)


def _shown(line: ConfigLine) -> str:
    """Return the line text as shown in a finding: surrounding whitespace removed."""
    return line.text.strip()


def _normalise(text: str) -> str:
    """Return text with surrounding whitespace removed and inner runs made single."""
    return " ".join(text.split())


def _device_of(file: str) -> str | None:
    """Return the device of ``configs/<device>.cfg|txt``, or ``None`` for any other name."""
    path = PurePosixPath(file)
    if (
        len(path.parts) != _CONFIG_PATH_PARTS
        or path.parts[0] != "configs"
        or path.suffix not in {".cfg", ".txt"}
        or _DEVICE.fullmatch(path.stem) is None
    ):
        return None
    return path.stem


def _texts(value: object, where: str) -> tuple[str, ...]:
    """Return a list of texts (``None`` gives an empty tuple), or raise :class:`LintError`."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise LintError(f"{where}: expected a list of texts")
    return tuple(value)


def _source(text: str, where: str) -> tuple[str, str]:
    """Split a ``Sources`` entry ``"node: acl"``, or raise :class:`LintError`."""
    node, separator, acl = text.partition(_SOURCE_SEPARATOR)
    if not separator or not node or not acl:
        raise LintError(f"{where}: source {text[:80]!r} is not 'node: acl'")
    return node, acl
