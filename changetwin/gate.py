"""Coverage gate (module M3): checks C1 to C4 and dependency coverage, for both snapshots.

The gate is the control that stops a false PASS. For one rule it answers whether every input the
rule depends on is present and understood, in **both** the old and the new snapshot
(PROJECT_SPEC section 6). It is pure: it reads :class:`~changetwin.batfish_client.SnapshotFacts`
(M2), the parsed configs (:mod:`changetwin.ios_blocks`, M1) and the dependency sets
(:mod:`changetwin.dependency`, M1), and never talks to Batfish.

The checks run in this order; once one fails, the later ones are ``skipped`` (the PROJECT_SPEC
result example: ``C1 fail, C2 skipped, C3 skipped``):

- **C1 Device.** Every dependency device has exactly one config file whose ``fileParseStatus`` is
  ``PASSED`` or ``PARTIALLY_UNRECOGNIZED`` (the two usable statuses measured on our image), whose
  ``Nodes`` name the device, and which M1 could read; and no traced flow of the rule ends in
  ``INSUFFICIENT_INFO``. The device list comes from the inventory, never from the files: a missing
  file is not a parse failure (Phase 1 finding 1). ``FAILED`` and any status not measured count as
  not usable.
- **C2 Link.** Every dependency link appears in ``layer3Edges`` in both directions.
- **C3 Warning.** No ``parseWarning``, ``initIssues`` or ``undefinedReferences`` entry falls inside
  a dependency block (findings 2, 3 and 5). A warning counts against the block that holds its line
  and against a block that ends on the line just before (finding 4). A warning that cannot be
  placed in a block, or whose file is not a device file, counts as related. A dependency block that
  is missing from its config, or an ACL that is applied but not defined, is not understood either.
- **C4.** Warnings outside the dependency set are listed as unrelated and never change a check.

**Dependency coverage** (ADR 0013 item 8) counts the dependency items of both snapshots together:
an item is ``ok`` only if it is fine in every snapshot whose dependency set holds it. It is
evidence and is always counted in full, also for a skipped check, so demo case 1 lists ``core``
and core's links as missing. Each kind matches its check: a ``pass`` check has no missing item of
its kind. The blocks of a device without a usable file are not counted (C1 already reports the
device, and its ACL and routing blocks cannot be known without the file).

**Fail closed.** Anything unexpected makes the check fail, never pass: an unknown file status, a
hostname that differs from the file name, a warning on a line outside the file, a block name the
result format cannot hold. Input that cannot be judged at all (a rule without a dependency set or
without reachability facts, a warning file the result format cannot hold, more warnings than
:data:`MAX_SNAPSHOT_WARNINGS`) raises :class:`~changetwin.errors.GateError`, so no verdict is
given. Batfish strings and config text are untrusted: they are never evaluated, only compared,
escaped and cut to a bounded length. Warning text uses :func:`display_text` (the ``ConfigText``
field allows a tab); every reason and every block name in the coverage uses :func:`reason_text`,
which also escapes the tab, so each string the gate returns validates against the result models.
The only regular expression applied to them is anchored, has no nested repetition and runs on a
length-checked string.

**Known blind spot** (Phase 1 experiment 1, control ``c01``): an ACL entry with ``reflect`` is
dropped by Batfish **without any warning**. No gate check can see it; see ``changetwin/README.md``.

**Rollback.** The gate's result does not depend on which snapshot is "before": it applies the same
checks to both, in a fixed order. Swapping old and new for the rollback check (ADR 0013 item 4,
``verdict.py``) therefore gives the same gate result, so a rollback verdict is UNKNOWN exactly when
the forward gate fails.

Example:
    >>> from pathlib import Path
    >>> from changetwin.batfish_client import load_evidence_facts
    >>> from changetwin.dependency import dependency_sets
    >>> from changetwin.inventory import load_case_inputs, read_configs
    >>> from changetwin.ios_blocks import read_snapshot
    >>> from changetwin.schema import RuleId
    >>> folder, base = Path("cases/demo/case1"), Path("cases")
    >>> case = load_case_inputs(folder, base=base)
    >>> facts = load_evidence_facts(Path("evidence/demo/case1"))
    >>> views = [
    ...     SnapshotView(
    ...         name,
    ...         facts.snapshot(name.value),
    ...         read_snapshot(folder / name.value),
    ...         dependency_sets(
    ...             case.inventory(name), case.rules, read_configs(folder / name, base=base).texts
    ...         ),
    ...     )
    ...     for name in SNAPSHOT_ORDER
    ... ]
    >>> result = evaluate_rule(RuleId.R1, views)
    >>> result.reason
    'C1: device file missing (new): core; a traced flow ends in INSUFFICIENT_INFO (new)'
    >>> [link.b for link in result.coverage.links.missing]
    ['dc', 'core']
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from pydantic import TypeAdapter, ValidationError

from changetwin.batfish_client import SnapshotFacts
from changetwin.dependency import BlockRef as DependencyBlock
from changetwin.dependency import DependencySet
from changetwin.errors import GateError
from changetwin.ios_blocks import Block, ParsedConfig, locate
from changetwin.schema import (
    BlockCoverage,
    BlockName,
    BlockRef,
    Checks,
    CheckStatus,
    ConfigWarning,
    DependencyCoverage,
    DeviceCoverage,
    Disposition,
    Link,
    LinkCoverage,
    RuleId,
    Snapshot,
)

__all__ = [
    "MAX_LISTED_WARNINGS",
    "MAX_REASON_CHARS",
    "MAX_SNAPSHOT_WARNINGS",
    "MAX_TEXT_CHARS",
    "SNAPSHOT_ORDER",
    "USABLE_FILE_STATUSES",
    "GateResult",
    "PlacedWarning",
    "RawWarning",
    "SnapshotView",
    "WarningSource",
    "device_of_file",
    "display_text",
    "evaluate_gate",
    "evaluate_rule",
    "place_warning",
    "reason_text",
    "snapshot_warnings",
]

LOGGER = logging.getLogger(__name__)

USABLE_FILE_STATUSES: Final = frozenset({"PASSED", "PARTIALLY_UNRECOGNIZED"})
"""File statuses that count as a usable file for C1; every other status fails C1 (fail closed)."""

SNAPSHOT_ORDER: Final = (Snapshot.OLD, Snapshot.NEW)
"""The fixed order in which snapshots are checked and named in reasons."""

MAX_SNAPSHOT_WARNINGS: Final = 10_000
"""Most warning entries (after expanding their lines) one snapshot may have; more is a GateError."""

MAX_LISTED_WARNINGS: Final = 1000
"""Most related or unrelated warnings one rule can list (the result format's limit)."""

MAX_REASON_CHARS: Final = 500
"""Longest reason the result format holds."""

MAX_TEXT_CHARS: Final = 1000
"""Longest warning text the result format holds."""

MAX_REASON_ITEMS: Final = 5
"""Most items named per part of a reason; the rest are counted ("and 3 more")."""

MAX_LINE_NUMBER: Final = 10_000_000
"""Largest line number the result format holds; a larger one is stored as no line (unplaced)."""

MAX_BLOCK_NAME_CHARS: Final = 300
"""Longest block name the result format holds."""

MAX_FILE_NAME_CHARS: Final = 80
"""Longest file name the gate looks at; ``configs/`` plus a 64-character name and suffix fits."""

NO_TEXT: Final = "(Batfish gave no text)"
"""Shown as a warning's text when Batfish gave none."""

_CONFIG_FILE_RE: Final = re.compile(r"configs/([A-Za-z0-9][A-Za-z0-9_-]{0,63})\.(?:cfg|txt)")
_DEVICE_RE: Final = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_BLOCK_NAME: Final = TypeAdapter(BlockName)
_REPLACEMENT: Final = "?"
_TAB: Final = "\t"
_TAB_ESCAPE: Final = "\\x09"
_DEL: Final = 0x7F
_SPACE: Final = 0x20
_SURROGATES: Final = range(0xD800, 0xE000)


class WarningSource(StrEnum):
    """Which Batfish question a warning entry came from."""

    PARSE_WARNING = "parseWarning"
    INIT_ISSUE = "initIssues"
    UNDEFINED_REFERENCE = "undefinedReferences"


@dataclass(frozen=True)
class RawWarning:
    """One Batfish warning entry at one place, before it is matched to a rule's blocks.

    An ``initIssues`` row with several source lines, or an ``undefinedReferences`` row with several
    lines, gives one entry per line.

    Attributes:
        snapshot: The snapshot it came from.
        source: The Batfish question.
        file: The file as Batfish names it, for example ``configs/edge.cfg``.
        line: The 1-based line Batfish gave, or ``None`` when it gave none.
        text: The config text or detail (untrusted; see :func:`display_text`).
    """

    snapshot: Snapshot
    source: WarningSource
    file: str
    line: int | None
    text: str

    def sort_key(self) -> tuple[str, str, str, int, str]:
        """Return the key warnings are sorted by; a missing line sorts first.

        Returns:
            ``(snapshot, source, file, line or -1, text)``.
        """
        return (
            self.snapshot,
            self.source,
            self.file,
            -1 if self.line is None else self.line,
            self.text,
        )


@dataclass(frozen=True)
class SnapshotView:
    """Everything the gate reads about one snapshot.

    Attributes:
        snapshot: ``old`` or ``new``.
        facts: The Batfish facts of this snapshot (``CaseFacts.old`` or ``CaseFacts.new``).
        configs: The parsed configs from :func:`changetwin.ios_blocks.read_snapshot`, keyed by
            ``configs/<file>``.
        dependencies: The dependency set of each rule in this snapshot
            (:func:`changetwin.dependency.dependency_sets`).
    """

    snapshot: Snapshot
    facts: SnapshotFacts
    configs: Mapping[str, ParsedConfig]
    dependencies: Mapping[RuleId, DependencySet]


@dataclass(frozen=True)
class GateResult:
    """The gate's answer for one rule, ready for ``result.json`` (``rules[*]`` fields).

    Attributes:
        rule: The rule id.
        checks: C1, C2 and C3: ``pass``, ``fail`` or ``skipped`` (after an earlier failure).
        reason: The failing check in plain words, for example
            ``C1: device file missing (new): core``; ``None`` when every check passed.
        missing_devices: Dependency devices without a usable file, sorted (C1).
        missing_links: Dependency links missing from ``layer3Edges``, sorted; empty unless C2 ran.
        related_warnings: Warnings in a dependency block or not placed, sorted; empty unless C3
            ran.
        unrelated_warnings: Warnings in other blocks, sorted, each with its block (C4).
        coverage: Dependency coverage over both snapshots (ADR 0013 item 8).
    """

    rule: RuleId
    checks: Checks
    reason: str | None
    missing_devices: tuple[str, ...]
    missing_links: tuple[Link, ...]
    related_warnings: tuple[ConfigWarning, ...]
    unrelated_warnings: tuple[ConfigWarning, ...]
    coverage: DependencyCoverage

    @property
    def passed(self) -> bool:
        """Whether C1, C2 and C3 all passed, so the Batfish verdict may be used."""
        return self.checks.statuses() == (CheckStatus.PASS,) * 3


# ---------------------------------------------------------------- text helpers (pure)


def _escape(char: str) -> str:
    """Return a character, or a visible escape for a control character or a lone surrogate."""
    code = ord(char)
    if code in _SURROGATES:
        return f"\\u{code:04x}"
    if (code < _SPACE and char != _TAB) or code == _DEL:
        return f"\\x{code:02x}"
    return char


def display_text(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    """Make untrusted Batfish or config text safe to store as one line of plain text.

    Control characters (except tab) and lone surrogates become visible escapes such as ``\\x0a``,
    and the text is cut to ``limit`` characters. Empty text becomes :data:`NO_TEXT`. The input is
    cut before it is scanned, so the work is bounded whatever its length.

    Args:
        text: The text as Batfish or the config gave it.
        limit: The longest result, at least 1.

    Returns:
        The text, non-empty, at most ``limit`` characters.
    """
    if not text:
        return NO_TEXT[:limit]
    shown = "".join(_escape(char) for char in text[:limit])
    return shown[:limit]


def reason_text(text: str, limit: int = MAX_REASON_CHARS) -> str:
    """Make text safe for a one-line ``Reason`` field (``result.json`` ``reason``).

    Like :func:`display_text`, but a ``Reason`` also forbids the tab, so every character below
    U+0020 (tab included), U+007F and every lone surrogate becomes a visible escape (``\\x09``).
    The text is cut to ``limit`` characters, ending in ``...`` when cut; empty text becomes
    :data:`NO_TEXT`.

    Args:
        text: The reason as built, possibly holding untrusted names.
        limit: The longest result, at least 4.

    Returns:
        The text, non-empty, at most ``limit`` characters, with no control character.
    """
    if not text:
        return NO_TEXT[:limit]
    shown = "".join(_TAB_ESCAPE if char == _TAB else _escape(char) for char in text[: limit + 1])
    return _cut(shown, limit)


def _plain(text: str, limit: int = 120) -> str:
    """Return text for a reason: control characters and surrogates as ``?``, cut to ``limit``."""
    return "".join(
        _REPLACEMENT if _escape(char) != char or char == _TAB else char for char in text[:limit]
    )


def _items(names: Sequence[str]) -> str:
    """Name at most :data:`MAX_REASON_ITEMS` items and count the rest."""
    shown = ", ".join(names[:MAX_REASON_ITEMS])
    rest = len(names) - MAX_REASON_ITEMS
    return f"{shown} and {rest} more" if rest > 0 else shown


def _cut(text: str, limit: int) -> str:
    """Cut a reason to ``limit`` characters, ending in ``...`` when cut."""
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _normalise(header: str) -> str:
    """Make a block header comparable with an ios_blocks name (single spaces, no ends)."""
    return " ".join(header.split())


def _fits_block_name(name: str) -> bool:
    """Tell whether the result format can hold a block name as it is."""
    try:
        _BLOCK_NAME.validate_python(name)
    except ValidationError:
        return False
    return True


def device_of_file(file: str) -> str | None:
    """Return the device a config file belongs to, or ``None`` if it is not a device file.

    The device name is the file name without its suffix (PROJECT_SPEC section 2):
    ``configs/edge.cfg`` belongs to ``edge``. A name that is too long, not under ``configs/``, or
    whose stem is not a valid device name gives ``None``.

    Args:
        file: The file as Batfish names it.

    Returns:
        The device name, or ``None``.
    """
    if len(file) > MAX_FILE_NAME_CHARS:
        return None
    match = _CONFIG_FILE_RE.fullmatch(file)
    if match is None or _DEVICE_RE.fullmatch(match[1]) is None:
        return None
    return match[1]


def _check_file(file: str, snapshot: Snapshot, source: WarningSource) -> str:
    """Return the file if the result format can hold it, or raise GateError."""
    if len(file) > MAX_FILE_NAME_CHARS or _CONFIG_FILE_RE.fullmatch(file) is None:
        msg = (
            f"{source} ({snapshot}): warning file {_plain(file, 80)!r} is not a configs/ file "
            "name the result format can hold"
        )
        raise GateError(msg)
    return file


# ---------------------------------------------------------------- warnings (pure)


def snapshot_warnings(facts: SnapshotFacts, snapshot: Snapshot) -> tuple[RawWarning, ...]:
    """List every ``parseWarning``, ``initIssues`` and ``undefinedReferences`` entry of a snapshot.

    Each entry gives one :class:`RawWarning` per line it names. An ``initIssues`` row with no
    source line is placed in the file of each node it names (with no line, so it counts as
    related); an ``undefinedReferences`` row with no line keeps its file, with no line.

    Args:
        facts: The snapshot's Batfish facts.
        snapshot: Which snapshot they are.

    Returns:
        The entries, sorted.

    Raises:
        GateError: If an entry names a file the result format cannot hold, an ``initIssues`` row
            names neither a line nor a node with a file, or there are more than
            :data:`MAX_SNAPSHOT_WARNINGS` entries.
    """
    found: list[RawWarning] = []

    def add(source: WarningSource, file: str, line: int | None, text: str) -> None:
        if len(found) >= MAX_SNAPSHOT_WARNINGS:
            msg = f"{snapshot} snapshot has more than {MAX_SNAPSHOT_WARNINGS} warning entries"
            raise GateError(msg)
        found.append(RawWarning(snapshot, source, _check_file(file, snapshot, source), line, text))

    for warning in facts.parse_warnings:
        add(
            WarningSource.PARSE_WARNING, warning.file, warning.line, warning.text or warning.comment
        )
    files_of_node: dict[str, list[str]] = {}
    for row in facts.files:
        for node in row.nodes:
            files_of_node.setdefault(node, []).append(row.file)
    for issue in facts.init_issues:
        text = issue.line_text or issue.details
        places = [
            (lines.file, line) for lines in issue.source_lines for line in (lines.lines or (None,))
        ]
        if not places:
            files = sorted({file for node in issue.nodes for file in files_of_node.get(node, ())})
            if not files:
                msg = (
                    f"initIssues ({snapshot}): an issue names no line and no node with a file: "
                    f"{_plain(issue.details)}"
                )
                raise GateError(msg)
            places = [(file, None) for file in files]
        for file, line in places:
            add(WarningSource.INIT_ISSUE, file, line, text)
    for ref in facts.undefined_references:
        text = f"undefined {ref.struct_type} {ref.ref_name} ({ref.context})"
        file = ref.lines.file or ref.file
        for line in ref.lines.lines or (None,):
            add(WarningSource.UNDEFINED_REFERENCE, file, line, text)
    return tuple(sorted(found, key=RawWarning.sort_key))


# ---------------------------------------------------------------- one snapshot


@dataclass(frozen=True)
class _Context:
    """What is computed once per snapshot and shared by every rule."""

    view: SnapshotView
    present: Mapping[str, ParsedConfig]
    listed: frozenset[str]
    edges: frozenset[tuple[str, str, str, str]]
    warnings: tuple[RawWarning, ...]


def _context(view: SnapshotView) -> _Context:
    """Read the device files, edges and warnings of one snapshot."""
    usable: dict[str, list[str]] = {}
    listed: set[str] = set()
    for row in view.facts.files:
        device = device_of_file(row.file)
        if device is None:
            continue
        listed.add(device)
        if row.status in USABLE_FILE_STATUSES and device in row.nodes and row.file in view.configs:
            usable.setdefault(device, []).append(row.file)
    # A device with two usable files (edge.cfg and edge.txt) is ambiguous: not usable.
    present = {
        device: view.configs[files[0]] for device, files in usable.items() if len(files) == 1
    }
    edges = frozenset(
        (
            edge.interface.node,
            edge.interface.interface,
            edge.remote_interface.node,
            edge.remote_interface.interface,
        )
        for edge in view.facts.layer3_edges
    )
    return _Context(
        view=view,
        present=MappingProxyType(present),
        listed=frozenset(listed),
        edges=edges,
        warnings=snapshot_warnings(view.facts, view.snapshot),
    )


def _link_seen(context: _Context, link: Link) -> bool:
    """Tell whether a link is in ``layer3Edges`` in both directions."""
    forward = (link.a, link.a_if, link.b, link.b_if)
    backward = (link.b, link.b_if, link.a, link.a_if)
    return forward in context.edges and backward in context.edges


def _link_name(link: Link) -> str:
    return f"{link.a} {link.a_if} to {link.b} {link.b_if}"


def _block_key(ref: DependencyBlock) -> tuple[str, str]:
    return (ref.device, _normalise(ref.header))


@dataclass(frozen=True)
class PlacedWarning:
    """One warning matched against one rule's dependency blocks.

    Attributes:
        warning: The warning as ``result.json`` stores it, with its block (or ``None``).
        related: Whether it counts against the rule (C3); ``False`` means unrelated (C4).
        hits: The dependency blocks it counts against, as ``(device, block name)``.
    """

    warning: ConfigWarning
    related: bool
    hits: frozenset[tuple[str, str]]


def _place(
    raw: RawWarning, configs: Mapping[str, ParsedConfig], keys: frozenset[tuple[str, str]]
) -> PlacedWarning:
    """Match one warning to the block keys of one rule's dependency set (C3 and C4)."""
    device = device_of_file(raw.file)
    blocks: tuple[Block, ...] = ()
    if raw.line is not None:
        blocks = locate(configs, raw.file, raw.line).blocks
    hits = [block for block in blocks if device is not None and (device, block.name) in keys]
    shown = hits[0] if hits else (blocks[0] if blocks else None)
    block = shown.name if shown is not None and _fits_block_name(shown.name) else None
    related = bool(hits) or device is None or block is None
    line = raw.line if raw.line is not None and 1 <= raw.line <= MAX_LINE_NUMBER else None
    try:
        warning = ConfigWarning(
            snapshot=raw.snapshot,
            file=raw.file,
            line=line,
            text=display_text(raw.text),
            block=block,
            device=device,
        )
    except ValidationError as exc:
        msg = (
            f"{raw.source} ({raw.snapshot}): a warning in {_plain(raw.file, 80)!r} cannot be "
            f"stored ({exc.error_count()} problem(s))"
        )
        raise GateError(msg) from exc
    return PlacedWarning(warning, related, frozenset((str(device), b.name) for b in hits))


def place_warning(
    raw: RawWarning, configs: Mapping[str, ParsedConfig], blocks: Iterable[DependencyBlock]
) -> PlacedWarning:
    """Match one warning to a rule's dependency blocks (C3 and C4, Phase 1 finding 4).

    The warning counts against the block that holds its line and against a block that ends on
    the line just before (:func:`changetwin.ios_blocks.locate`). It is **related** when one of
    those blocks is a dependency block, and also, failing closed, when it lands in no block, has
    no line, names a file that is not a device file or not in ``configs``, or lands in a block whose
    name the result format cannot hold. Otherwise it is unrelated and keeps its block.

    Args:
        raw: The warning.
        configs: The snapshot's parsed configs (:func:`changetwin.ios_blocks.read_snapshot`).
        blocks: The rule's dependency blocks in the same snapshot.

    Returns:
        The placed warning.

    Raises:
        GateError: If the warning's file cannot be stored in the result format.
    """
    return _place(raw, configs, frozenset(_block_key(ref) for ref in blocks))


@dataclass(frozen=True)
class _Outcome:
    """One rule in one snapshot: what each check found and the coverage of each item."""

    c1: tuple[str, ...]
    c2: tuple[str, ...]
    c3: tuple[str, ...]
    missing_devices: tuple[str, ...]
    devices: Mapping[str, bool]
    links: Mapping[Link, bool]
    blocks: Mapping[tuple[str, str], bool]
    related: tuple[ConfigWarning, ...]
    unrelated: tuple[ConfigWarning, ...]


def _device_findings(
    context: _Context, dependency: DependencySet, rule: RuleId
) -> tuple[list[str], dict[str, bool]]:
    """C1 for one snapshot: usable files and no ``INSUFFICIENT_INFO`` trace."""
    snapshot = context.view.snapshot
    unreadable = set(dependency.devices_without_config)
    ok = {
        device: device in context.present and device not in unreadable
        for device in dependency.devices
    }
    absent = [device for device, fine in ok.items() if not fine and device not in context.listed]
    unusable = [device for device, fine in ok.items() if not fine and device in context.listed]
    findings: list[str] = []
    if absent:
        findings.append(f"device file missing ({snapshot}): {_items(absent)}")
    if unusable:
        findings.append(f"device file not usable ({snapshot}): {_items(unusable)}")
    try:
        dispositions = context.view.facts.rule(rule).dispositions
    except KeyError as exc:
        msg = f"rule {rule}: no reachability facts in the {snapshot} snapshot"
        raise GateError(msg) from exc
    if Disposition.INSUFFICIENT_INFO.value in dispositions:
        findings.append(f"a traced flow ends in INSUFFICIENT_INFO ({snapshot})")
    return findings, ok


def _block_findings(
    context: _Context, dependency: DependencySet, warned: frozenset[tuple[str, str]]
) -> tuple[list[str], dict[tuple[str, str], bool]]:
    """C3's block part for one snapshot: blocks missing, undefined or with a related warning."""
    snapshot = context.view.snapshot
    undefined = {_block_key(ref) for ref in dependency.undefined_acls}
    ok: dict[tuple[str, str], bool] = {}
    not_defined: list[str] = []
    not_found: list[str] = []
    for ref in sorted(dependency.blocks):
        config = context.present.get(ref.device)
        if config is None or ref.device in dependency.devices_without_config:
            continue  # C1 reports the device; its blocks are not counted
        key = _block_key(ref)
        name = f"{ref.device} {_plain(key[1])}"
        found = bool(config.blocks_named(key[1]))
        if key in undefined:
            not_defined.append(name)
        elif not found:
            not_found.append(name)
        ok[key] = ok.get(key, True) and found and key not in undefined and key not in warned
    findings: list[str] = []
    if not_defined:
        findings.append(f"ACL applied but not defined ({snapshot}): {_items(not_defined)}")
    if not_found:
        findings.append(f"dependency block not found ({snapshot}): {_items(not_found)}")
    return findings, ok


def _warning_place(warning: ConfigWarning) -> str:
    line = f" line {warning.line}" if warning.line is not None else ""
    block = f" ({_plain(warning.block)})" if warning.block is not None else ""
    return f"{warning.file}{line}{block}"


def _outcome(context: _Context, rule: RuleId) -> _Outcome:
    """Run C1 to C4 for one rule in one snapshot, and count its coverage."""
    view = context.view
    dependency = view.dependencies.get(rule)
    if dependency is None or dependency.rule != rule:
        msg = f"rule {rule}: no dependency set for the {view.snapshot} snapshot"
        raise GateError(msg)
    c1, devices = _device_findings(context, dependency, rule)
    links = {link: _link_seen(context, link) for link in dependency.links}
    missing_links = [_link_name(link) for link, seen in links.items() if not seen]
    c2 = [f"link missing ({view.snapshot}): {_items(missing_links)}"] if missing_links else []
    keys = frozenset(_block_key(ref) for ref in dependency.blocks)
    placed = [_place(raw, view.configs, keys) for raw in context.warnings]
    related = sorted({p.warning for p in placed if p.related}, key=ConfigWarning.sort_key)
    unrelated = sorted({p.warning for p in placed if not p.related}, key=ConfigWarning.sort_key)
    warned = frozenset(hit for p in placed for hit in p.hits)
    block_c3, blocks = _block_findings(context, dependency, warned)
    c3: list[str] = []
    in_blocks = [_warning_place(w) for w in related if w.block is not None]
    not_placed = [_warning_place(w) for w in related if w.block is None]
    if in_blocks:
        c3.append(f"warning in a dependency block ({view.snapshot}): {_items(in_blocks)}")
    if not_placed:
        c3.append(f"warning not placed in a block ({view.snapshot}): {_items(not_placed)}")
    c3.extend(block_c3)
    return _Outcome(
        c1=tuple(c1),
        c2=tuple(c2),
        c3=tuple(c3),
        missing_devices=tuple(device for device, fine in devices.items() if not fine),
        devices=devices,
        links=links,
        blocks=blocks,
        related=tuple(related),
        unrelated=tuple(unrelated),
    )


# ---------------------------------------------------------------- both snapshots


def _block_label(name: str) -> str:
    """Return a block name as coverage stores it: escaped, no tab, at most 300 characters."""
    return reason_text(name, MAX_BLOCK_NAME_CHARS)


def _merge[K](parts: Iterable[Mapping[K, bool]]) -> dict[K, bool]:
    """Join per-snapshot item states: an item is ok only if it is ok in every snapshot."""
    merged: dict[K, bool] = {}
    for part in parts:
        for key, fine in part.items():
            merged[key] = merged.get(key, True) and fine
    return merged


def _coverage(outcomes: Sequence[_Outcome]) -> DependencyCoverage:
    """Build the dependency coverage of both snapshots (ADR 0013 item 8)."""
    devices = _merge(o.devices for o in outcomes)
    links = _merge(o.links for o in outcomes)
    # A block name is config text: store it escaped and cut to the format's limit. Two names
    # that become equal that way are one item, ok only if both are (fail closed).
    blocks: dict[tuple[str, str], bool] = {}
    for outcome in outcomes:
        for (device, name), fine in outcome.blocks.items():
            label = (device, _block_label(name))
            blocks[label] = blocks.get(label, True) and fine
    missing_devices = sorted(device for device, fine in devices.items() if not fine)
    missing_links = sorted((link for link, fine in links.items() if not fine), key=Link.sort_key)
    not_understood = sorted(key for key, fine in blocks.items() if not fine)
    total = len(devices) + len(links) + len(blocks)
    ok = total - len(missing_devices) - len(missing_links) - len(not_understood)
    try:
        return DependencyCoverage(
            devices=DeviceCoverage(
                ok=len(devices) - len(missing_devices),
                total=len(devices),
                missing=tuple(missing_devices),
            ),
            links=LinkCoverage(
                ok=len(links) - len(missing_links),
                total=len(links),
                missing=tuple(missing_links),
            ),
            blocks=BlockCoverage(
                ok=len(blocks) - len(not_understood),
                total=len(blocks),
                not_understood=tuple(BlockRef(device=d, block=b) for d, b in not_understood),
            ),
            ratio=round(ok / total, 4) if total else 0.0,
        )
    except ValidationError as exc:
        msg = f"dependency coverage cannot be stored: {exc.error_count()} problem(s)"
        raise GateError(msg) from exc


def _check_views(views: Sequence[SnapshotView]) -> tuple[SnapshotView, ...]:
    """Return the two views in :data:`SNAPSHOT_ORDER`, or raise GateError."""
    by_name = {view.snapshot: view for view in views}
    if len(views) != len(SNAPSHOT_ORDER) or set(by_name) != set(SNAPSHOT_ORDER):
        msg = "the gate needs exactly one old and one new snapshot"
        raise GateError(msg)
    for view in views:
        if view.facts.snapshot != view.snapshot.value:
            msg = f"the {view.snapshot} view holds facts of the {view.facts.snapshot!r} snapshot"
            raise GateError(msg)
    return tuple(by_name[name] for name in SNAPSHOT_ORDER)


def _judge(rule: RuleId, contexts: Sequence[_Context]) -> GateResult:
    """Combine one rule's outcomes in both snapshots into its gate result."""
    outcomes = [_outcome(context, rule) for context in contexts]
    coverage = _coverage(outcomes)
    findings = (
        ("C1", [f for o in outcomes for f in o.c1]),
        ("C2", [f for o in outcomes for f in o.c2]),
        ("C3", [f for o in outcomes for f in o.c3]),
    )
    statuses: list[CheckStatus] = []
    reason: str | None = None
    for name, parts in findings:
        if reason is not None:
            statuses.append(CheckStatus.SKIPPED)
        elif parts:
            statuses.append(CheckStatus.FAIL)
            reason = reason_text(f"{name}: {'; '.join(parts)}")
        else:
            statuses.append(CheckStatus.PASS)
    c1, c2, c3 = statuses
    related = tuple(sorted({w for o in outcomes for w in o.related}, key=ConfigWarning.sort_key))
    unrelated = tuple(
        sorted({w for o in outcomes for w in o.unrelated}, key=ConfigWarning.sort_key)
    )
    if max(len(related), len(unrelated)) > MAX_LISTED_WARNINGS:
        msg = f"rule {rule}: more than {MAX_LISTED_WARNINGS} warnings to list"
        raise GateError(msg)
    result = GateResult(
        rule=rule,
        checks=Checks(C1=c1, C2=c2, C3=c3),
        reason=reason,
        missing_devices=coverage.devices.missing,
        missing_links=coverage.links.missing if c2 != CheckStatus.SKIPPED else (),
        related_warnings=related if c3 != CheckStatus.SKIPPED else (),
        unrelated_warnings=unrelated,
        coverage=coverage,
    )
    LOGGER.debug("gate %s: %s", rule, reason or "all checks passed")
    return result


def evaluate_rule(rule: RuleId, views: Sequence[SnapshotView]) -> GateResult:
    """Run the coverage gate for one rule over the old and the new snapshot.

    Args:
        rule: The rule id.
        views: Exactly one old and one new :class:`SnapshotView`, in any order.

    Returns:
        The gate result. It does not depend on the order of ``views``.

    Raises:
        GateError: If the views are not one old and one new snapshot, the rule has no dependency
            set or no reachability facts in a snapshot, or a warning cannot be stored.
    """
    return evaluate_gate((rule,), views)[rule]


def evaluate_gate(
    rules: Iterable[RuleId], views: Sequence[SnapshotView]
) -> Mapping[RuleId, GateResult]:
    """Run the coverage gate for several rules, reading each snapshot once.

    Args:
        rules: The rule ids, for example ``RULE_IDS``.
        views: Exactly one old and one new :class:`SnapshotView`, in any order.

    Returns:
        Rule id -> gate result, in the order given, read-only.

    Raises:
        GateError: As for :func:`evaluate_rule`.
    """
    contexts = [_context(view) for view in _check_views(views)]
    return MappingProxyType({rule: _judge(rule, contexts) for rule in rules})
