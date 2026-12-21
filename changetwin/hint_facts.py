"""Facts for the fix hints of an UNKNOWN verdict (module M1, Phase 3 task 1, ADR 0012 upgrade 3).

When the coverage gate (:mod:`changetwin.gate`, M3) answers UNKNOWN, the fix hint (Phase 3 task 6)
tells the engineer which input to supply. This module gives that hint its facts, taken only from
the inputs M1 already reads (the inventory and the parsed configs), one fact per gate finding:

- **C1, missing device** (:func:`device_file_fact`): the device name, the config file that should
  exist (``configs/<device>.cfg``) and the files of that device that are present.
- **C2, missing link** (:func:`link_fact`): both ends of the link as the inventory writes them
  (device and interface), and for each end whether the device's config has that interface block.
- **C3, unparsed or flagged line** (:func:`line_fact`): the file, the 1-based line, the enclosing
  block (kind and name), the block that ends just before it (Phase 1 finding 4) and the line text
  exactly as it is in the file. This covers ``parseWarning``, ``initIssues`` and
  ``undefinedReferences`` entries alike, because the gate stores each as a
  :class:`~changetwin.schema.ConfigWarning` with a file and a line.

Every function is pure: no file is opened and no Batfish call is made. The line lookup reuses
:meth:`changetwin.ios_blocks.ParsedConfig.map_line`, the same mapping the gate uses, so a fact
names the same block the gate named.

**Untrusted input.** Config text, file names and names from Batfish are untrusted. No regular
expression runs on config text; the only one used checks a device name (anchored, no nested
repetition) after its length is checked. A line or block name longer than
:data:`MAX_FACT_TEXT_CHARS` is cut, and the fact says so (``text_cut``, ``name_cut``). Text is
returned **as it is in the file**, control characters included: the hint builder and the report
must show it as plain text and escape it (for example with ``changetwin.gate.display_text``). A file
name must be a relative path under ``configs/`` (:func:`config_file_name`), otherwise
:class:`~changetwin.errors.UnsafePathError` is raised.

A fact is evidence for a hint, never a config edit: nothing here writes or suggests a config line.

Example:
    >>> from changetwin.ios_blocks import parse_config
    >>> text = "ip access-list extended GUEST_IN\\n 5 permit ip any any log TAG\\n!\\n"
    >>> configs = {"configs/edge.cfg": parse_config(text, "configs/edge.cfg")}
    >>> fact = line_fact(configs, "configs/edge.cfg", 2)
    >>> (fact.status.value, fact.text, fact.block.kind.value, fact.block.name)
    ('found', ' 5 permit ip any any log TAG', 'acl', 'ip access-list extended GUEST_IN')
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from changetwin.errors import SchemaError, UnsafePathError
from changetwin.inventory import CONFIG_SUFFIXES, CONFIGS_DIR
from changetwin.ios_blocks import Block, BlockKind, ParsedConfig
from changetwin.schema import DEVICE_PATTERN, Inventory, Link

__all__ = [
    "EXPECTED_SUFFIX",
    "MAX_DEVICE_CHARS",
    "MAX_FACT_TEXT_CHARS",
    "MAX_FILE_CHARS",
    "BlockFact",
    "DeviceFileFact",
    "LineFact",
    "LineStatus",
    "LinkEndFact",
    "LinkFact",
    "config_file_name",
    "device_file_fact",
    "expected_config_file",
    "line_fact",
    "link_fact",
]

LOGGER = logging.getLogger(__name__)

MAX_FACT_TEXT_CHARS: Final = 1000
"""Longest line text or block name a fact holds; the same limit as ``ConfigWarning.text``."""

MAX_FILE_CHARS: Final = 255
"""Longest file name accepted; a longer one is refused as unsafe."""

MAX_DEVICE_CHARS: Final = 63
"""Longest device name (``DEVICE_PATTERN``); checked before the pattern runs."""

EXPECTED_SUFFIX: Final = CONFIG_SUFFIXES[0]
"""The suffix of the config file a hint asks for (``.cfg``, PROJECT_SPEC section 2)."""

_DEVICE_RE: Final = re.compile(DEVICE_PATTERN)
_UNSAFE_PARTS: Final = frozenset({"", ".", ".."})
_SPACE: Final = 0x20
_DEL: Final = 0x7F
_INTERFACE_HEADER: Final = "interface"


# ---------------------------------------------------------------- facts


class LineStatus(StrEnum):
    """Whether the line a warning names could be found in the parsed configs."""

    FOUND = "found"
    """The file was read and the line is in it."""
    NO_LINE = "no_line"
    """The warning gives no line number (for example an ``initIssues`` row with no source line)."""
    FILE_NOT_READ = "file_not_read"
    """The file is not among the parsed configs (missing, unreadable or not a config file)."""
    OUTSIDE_FILE = "outside_file"
    """The line number is not between 1 and the number of lines in the file."""


@dataclass(frozen=True, slots=True)
class DeviceFileFact:
    """C1: the config file a device needs, and the files of that device that are present.

    Attributes:
        device: The device name from the inventory.
        expected_file: The snapshot-relative file that should exist, ``configs/<device>.cfg``.
        present_files: The files of this device that are present (``configs/<device>.cfg`` or
            ``.txt``), sorted. Empty means no file; one or more means a file is there but could
            not be used (for example Batfish status ``FAILED``, or two files for one device).
    """

    device: str
    expected_file: str
    present_files: tuple[str, ...]

    @property
    def file_present(self) -> bool:
        """Return whether at least one file of this device is present."""
        return bool(self.present_files)


@dataclass(frozen=True, slots=True)
class LinkEndFact:
    """One end of an inventory link.

    Attributes:
        device: The device name.
        interface: The interface name, written in full (``GigabitEthernet0/1``).
        config_file: The device's parsed config file, or ``None`` when the device has no single
            parsed file (none, or two such as ``.cfg`` and ``.txt``).
        interface_configured: Whether that config has an ``interface <name>`` block; ``None`` when
            there is no config to look in.
    """

    device: str
    interface: str
    config_file: str | None
    interface_configured: bool | None


@dataclass(frozen=True, slots=True)
class LinkFact:
    """C2: both ends of a link the inventory expects, in the inventory's order.

    Attributes:
        a: The end the inventory lists as ``a``.
        b: The end the inventory lists as ``b``.
    """

    a: LinkEndFact
    b: LinkEndFact

    @property
    def link(self) -> Link:
        """Return the link as the result format stores it (``a``, ``a_if``, ``b``, ``b_if``)."""
        return Link(a=self.a.device, a_if=self.a.interface, b=self.b.device, b_if=self.b.interface)


@dataclass(frozen=True, slots=True)
class BlockFact:
    """A config block named in a fact.

    Attributes:
        kind: What the block configures (``acl``, ``routing``, ``interface``, ...).
        name: The block name (its header with whitespace runs made single), cut to
            :data:`MAX_FACT_TEXT_CHARS`. Untrusted config text: show it as plain text.
        name_cut: Whether the name was cut.
        start: The 1-based line of the header.
        end: The 1-based last line, inclusive.
    """

    kind: BlockKind
    name: str
    name_cut: bool
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class LineFact:
    """C3: the line a warning names, with its block and its exact text.

    Attributes:
        file: The snapshot-relative file (``configs/edge.cfg``), with forward slashes.
        line: The 1-based line number as the warning gives it, or ``None``.
        status: Whether the line was found.
        text: The line exactly as in the file, without its line ending, cut to
            :data:`MAX_FACT_TEXT_CHARS`; ``None`` unless ``status`` is ``FOUND``. Untrusted
            config text (control characters are kept): show it as plain text only.
        text_cut: Whether ``text`` was cut.
        block: The block that holds the line, or ``None``.
        previous: The block that ends on the line just before, when that is another block. Some
            warnings name the line after the command Batfish could not read (Phase 1 finding 4), so
            a hint quotes the line and does not claim it is the culprit.
    """

    file: str
    line: int | None
    status: LineStatus
    text: str | None
    text_cut: bool
    block: BlockFact | None
    previous: BlockFact | None

    @property
    def blocks(self) -> tuple[BlockFact, ...]:
        """Return the blocks the line counts against: the holding one, then the previous one."""
        return tuple(b for b in (self.block, self.previous) if b is not None)


# ---------------------------------------------------------------- names and paths (pure)


def _bounded(text: str) -> tuple[str, bool]:
    """Return text cut to :data:`MAX_FACT_TEXT_CHARS` and whether it was cut."""
    return text[:MAX_FACT_TEXT_CHARS], len(text) > MAX_FACT_TEXT_CHARS


def _has_control(text: str) -> bool:
    """Tell whether text holds a character below U+0020 or U+007F."""
    return any(ord(char) < _SPACE or ord(char) == _DEL for char in text)


def _shown(text: str, limit: int = 80) -> str:
    """Return untrusted text for an error message: cut, with control characters as ``?``."""
    return "".join("?" if _has_control(char) else char for char in text[:limit])


def config_file_name(name: str) -> str:
    """Check that a file name is a safe snapshot-relative path under ``configs/``.

    Back slashes are read as forward slashes. The name must have at most
    :data:`MAX_FILE_CHARS` characters, start with ``configs/``, name something below it, and have
    no empty, ``.`` or ``..`` part, no ``:`` (a drive or a stream) and no control character. An
    absolute path (``/x``, ``C:/x``, ``\\\\server\\share``) never starts with ``configs/``.

    Args:
        name: The file as Batfish or a gate finding names it, for example ``configs/edge.cfg``.

    Returns:
        The name with forward slashes.

    Raises:
        UnsafePathError: If the name breaks one of the rules above.
    """
    if not name or len(name) > MAX_FILE_CHARS:
        msg = f"file name must have 1 to {MAX_FILE_CHARS} characters"
        raise UnsafePathError(msg)
    posix = name.replace("\\", "/")
    parts = posix.split("/")
    if (
        parts[0] != CONFIGS_DIR
        or len(parts) < 2  # noqa: PLR2004 - "configs" and at least one name below it
        or any(part in _UNSAFE_PARTS for part in parts)
        or ":" in posix
        or _has_control(posix)
    ):
        msg = f"'{_shown(name)}' is not a relative file name under '{CONFIGS_DIR}/'"
        raise UnsafePathError(msg)
    return posix


def _check_device(device: str) -> str:
    """Return the device name, or raise UnsafePathError if it is not a valid device name."""
    if len(device) > MAX_DEVICE_CHARS or _DEVICE_RE.fullmatch(device) is None:
        msg = f"'{_shown(device)}' is not a device name, so it cannot name a config file"
        raise UnsafePathError(msg)
    return device


def expected_config_file(device: str) -> str:
    """Return the config file a device needs: ``configs/<device>.cfg`` (PROJECT_SPEC section 2).

    Args:
        device: A device name (lower-case letters, digits and ``-``, at most 63 characters).

    Returns:
        The snapshot-relative file name.

    Raises:
        UnsafePathError: If ``device`` is not a valid device name.
    """
    return f"{CONFIGS_DIR}/{_check_device(device)}{EXPECTED_SUFFIX}"


def _device_files(device: str, files: Iterable[str]) -> tuple[str, ...]:
    """Return the names among ``files`` that are this device's config files, sorted and unique."""
    wanted = {f"{CONFIGS_DIR}/{device}{suffix}" for suffix in CONFIG_SUFFIXES}
    return tuple(
        sorted({posix for posix in (f.replace("\\", "/") for f in files) if posix in wanted})
    )


def _config_of(device: str, configs: Mapping[str, ParsedConfig]) -> tuple[str, ParsedConfig] | None:
    """Return the device's only parsed config and its file name, or ``None``."""
    files = _device_files(device, configs)
    if len(files) != 1:
        return None
    return files[0], configs[files[0]]


def _block_fact(block: Block | None) -> BlockFact | None:
    """Return the fact for a block, with its name cut to the limit."""
    if block is None:
        return None
    name, cut = _bounded(block.name)
    return BlockFact(kind=block.kind, name=name, name_cut=cut, start=block.start, end=block.end)


def _in_inventory(inventory: Inventory, device: str) -> None:
    """Raise SchemaError if the device is not in the inventory."""
    if device not in inventory.devices:
        msg = f"device '{_shown(device)}' is not in the {inventory.topology} inventory"
        raise SchemaError(msg)


# ---------------------------------------------------------------- the three facts


def device_file_fact(inventory: Inventory, device: str, files: Iterable[str]) -> DeviceFileFact:
    """Give the facts for a C1 finding: a dependency device without a usable config file.

    Args:
        inventory: The inventory of the snapshot the finding is about.
        device: A device the gate lists in ``missing_devices``.
        files: The file names present in that snapshot, for example the keys of
            :func:`changetwin.ios_blocks.read_snapshot` or Batfish's ``Filename`` column.

    Returns:
        The device, the file it needs and the files of that device that are present.

    Raises:
        UnsafePathError: If ``device`` is not a valid device name.
        SchemaError: If ``device`` is not in the inventory.
    """
    expected = expected_config_file(device)
    _in_inventory(inventory, device)
    present = _device_files(device, files)
    LOGGER.debug("device fact %s: %d file(s) present", device, len(present))
    return DeviceFileFact(device=device, expected_file=expected, present_files=present)


def _end(device: str, interface: str, configs: Mapping[str, ParsedConfig] | None) -> LinkEndFact:
    """Return the fact for one link end, looking for its interface block when configs are given."""
    found = None if configs is None else _config_of(device, configs)
    if found is None:
        return LinkEndFact(device, interface, None, None)
    file, config = found
    configured = bool(config.blocks_named(f"{_INTERFACE_HEADER} {interface}"))
    return LinkEndFact(device, interface, file, configured)


def link_fact(
    inventory: Inventory, link: Link, configs: Mapping[str, ParsedConfig] | None = None
) -> LinkFact:
    """Give the facts for a C2 finding: a dependency link missing from ``layer3Edges``.

    The link is looked up in the inventory in either direction, and both ends are returned in the
    inventory's order.

    Args:
        inventory: The inventory of the snapshot the finding is about.
        link: A link the gate lists in ``missing_links``.
        configs: The snapshot's parsed configs (:func:`changetwin.ios_blocks.read_snapshot`), to
            tell for each end whether its interface block is configured; ``None`` to skip that.

    Returns:
        Both ends, each with its device, interface and, when configs are given, its config file and
        whether the interface is configured.

    Raises:
        SchemaError: If the inventory has no such link.
    """
    reverse = Link(a=link.b, a_if=link.b_if, b=link.a, b_if=link.a_if)
    for known in inventory.links:
        if known in (link, reverse):
            return LinkFact(
                a=_end(known.a, known.a_if, configs), b=_end(known.b, known.b_if, configs)
            )
    msg = (
        f"link {link.a} {link.a_if} to {link.b} {link.b_if} is not in the "
        f"{inventory.topology} inventory"
    )
    raise SchemaError(msg)


def line_fact(configs: Mapping[str, ParsedConfig], file: str, line: int | None) -> LineFact:
    """Give the facts for a C3 finding: the line a warning names, its block and its text.

    Use it for every related warning (``parseWarning``, ``initIssues`` and ``undefinedReferences``
    alike), with the warning's ``file`` and ``line``.

    Args:
        configs: The snapshot's parsed configs (:func:`changetwin.ios_blocks.read_snapshot`),
            keyed by ``configs/<file>``.
        file: The warning's file, for example ``configs/edge.cfg``.
        line: The warning's 1-based line, or ``None`` when it gives none.

    Returns:
        The fact. A file that is not in ``configs``, a missing line or a line outside the file is
        not an error: the status says which, and text and blocks are ``None``.

    Raises:
        UnsafePathError: If ``file`` is not a safe relative name under ``configs/``.
    """
    name = config_file_name(file)
    config = configs.get(name)
    if config is None:
        status = LineStatus.FILE_NOT_READ
    elif line is None:
        status = LineStatus.NO_LINE
    elif not 1 <= line <= len(config.lines):
        status = LineStatus.OUTSIDE_FILE
    else:
        mapping = config.map_line(line)
        text, cut = _bounded(config.line(line).text)
        return LineFact(
            file=name,
            line=line,
            status=LineStatus.FOUND,
            text=text,
            text_cut=cut,
            block=_block_fact(mapping.block),
            previous=_block_fact(mapping.previous),
        )
    return LineFact(name, line, status, None, False, None, None)
