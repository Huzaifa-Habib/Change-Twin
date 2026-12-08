"""Config blocks of a Cisco IOS file, line mapping, block diff and patched copies (module M1).

This module is pure text handling: it never talks to Batfish and never imports ``api``, ``web``,
``ml`` or ``pybatfish``. It does four jobs for the rest of the engine (PROJECT_SPEC section 6,
ADR 0006, Phase 2 task 1):

1. **Split a config into blocks.** A block starts at a line with no leading whitespace and owns the
   indented lines under it. A blank line or a line that starts with ``!`` in column 0 ends a block
   and belongs to no block. Consecutive numbered ``access-list N`` lines with the same ``N`` form
   one block, named ``access-list N``. A multi-line ``banner`` is one block up to its closing
   delimiter, so banner text is never read as block headers. Line numbers are 1-based and count
   only ``\\n`` as a line break; a ``\\r\\n`` ending counts as one break.
   ``docs/batfish_notes.md`` experiment 2 measured that ``parseWarning.Line`` is this same
   1-based number for LF and CRLF files.
2. **Map a Batfish (file, line) to its block**, with the Phase 1 finding 4 rule: a warning on the
   first line after a block also counts against the block before it, because Batfish sometimes
   reports a bad command on the next line (experiments 1 and 2, ``ip inspect``).
3. **Diff the blocks of an old and a new config** by block name, with the added and removed lines.
4. **Build a patched copy** of a snapshot in a fresh temporary folder (ADR 0006). The input folder
   is only read, never written.

Decisions that go beyond the one-paragraph spec, so reviewers can check them:

- An *indented* ``!`` stays inside the open block (IOS uses `` !`` between sub-sections). Only a
  ``!`` in column 0 ends a block.
- An indented line with no open block (for example after a blank line) belongs to no block. The
  coverage gate treats a warning that maps to no block as related (PROJECT_SPEC section 6, C3), so
  this choice can only make the tool more careful, never give a false PASS.
- A carriage return that is not followed by a line feed is refused with
  :class:`~changetwin.errors.ConfigTextError`. Batfish's line counting for such a file has not been
  measured, and a wrong line number could map a warning to the wrong block.
- Bytes that are not valid UTF-8 are kept with ``surrogateescape``, so a patched copy keeps every
  untouched byte as it was.

Example:
    >>> config = parse_config("interface Gi0/1\\n ip access-group GUEST_IN in\\n!\\n"
    ...                       "ip access-list extended GUEST_IN\\n 10 deny ip any any\\n!\\n")
    >>> [(b.name, b.start, b.end) for b in config.blocks]
    [('interface Gi0/1', 1, 2), ('ip access-list extended GUEST_IN', 4, 5)]
    >>> config.map_line(6).block_names
    ('ip access-list extended GUEST_IN',)
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from pathlib import Path, PurePosixPath

from changetwin.errors import ConfigTextError, PatchError

__all__ = [
    "MAX_CONFIG_BYTES",
    "Block",
    "BlockChange",
    "BlockKind",
    "ChangeStatus",
    "ConfigLine",
    "EditAction",
    "FileDiff",
    "LineEdit",
    "LineMapping",
    "ParsedConfig",
    "apply_edits",
    "build_patched_copy",
    "diff_configs",
    "diff_snapshots",
    "locate",
    "parse_config",
    "patched_copy",
    "read_config",
    "read_snapshot",
    "split_lines",
]

LOGGER = logging.getLogger(__name__)

MAX_CONFIG_BYTES = 20 * 1024 * 1024
"""Largest config file this module reads, the per-file upload limit of ``CLAUDE.md``."""

CONFIGS_FOLDER = "configs"
"""The folder of a Batfish snapshot that holds the device configs."""

ENCODING = "utf-8"
ENCODING_ERRORS = "surrogateescape"
"""Decode and encode settings that keep every byte of a file, even one that is not UTF-8."""

_NUMBERED_ACL = re.compile(r"access-list\s+(\d+)(?:\s|$)", re.IGNORECASE)
_BANNER_TYPES = frozenset(
    {"motd", "login", "exec", "incoming", "slip-ppp", "prompt-timeout", "config-save"}
)
_CARET_C = "^C"
_NAMED_ACL_TYPES = frozenset({"standard", "extended"})
_LF = "\n"
_CRLF = "\r\n"
_CR = "\r"
_NUMBERED_ACL_WORDS = 2
_NAMED_ACL_MIN_WORDS = 4
_INTERFACE_MIN_WORDS = 2
_BANNER_WITH_TYPE_WORDS = 3
_DRIVE_COLON_INDEX = 1


class BlockKind(StrEnum):
    """What a block configures. Dependency sets and ``change_type`` use ``ACL`` and ``ROUTING``."""

    ACL = "acl"
    """``ip access-list standard|extended NAME`` or numbered ``access-list N`` lines."""
    ROUTING = "routing"
    """``router ...`` (for example ``router ospf 1``) or one ``ip route ...`` line."""
    INTERFACE = "interface"
    """``interface NAME``."""
    BANNER = "banner"
    """``banner TYPE <delimiter> ... <delimiter>``."""
    OTHER = "other"
    """Any other unindented command, for example ``hostname edge`` or ``end``."""


@dataclass(frozen=True, slots=True)
class ConfigLine:
    """One line of a config file.

    Attributes:
        number: The 1-based line number, the same number Batfish reports in ``parseWarning.Line``.
        text: The line without its line ending.
        ending: ``"\\n"``, ``"\\r\\n"``, or ``""`` for a last line that has no line ending.
    """

    number: int
    text: str
    ending: str

    @property
    def raw(self) -> str:
        """Return the line exactly as it is in the file, with its line ending."""
        return self.text + self.ending


@dataclass(frozen=True, slots=True)
class Block:
    """A block of a config: an unindented header line and the lines it owns.

    Attributes:
        name: The header with runs of whitespace made single (``ip access-list extended GUEST_IN``),
            or ``access-list N`` for a numbered ACL. Two blocks of one file may share a name.
        kind: What the block configures.
        lines: The lines of the block, in file order, without gaps.
    """

    name: str
    kind: BlockKind
    lines: tuple[ConfigLine, ...]

    @property
    def start(self) -> int:
        """Return the 1-based number of the first line (the header)."""
        return self.lines[0].number

    @property
    def end(self) -> int:
        """Return the 1-based number of the last line, inclusive."""
        return self.lines[-1].number

    def contains(self, line: int) -> bool:
        """Return whether the 1-based line number lies inside this block.

        Args:
            line: A 1-based line number.

        Returns:
            True when ``start <= line <= end``.
        """
        return self.start <= line <= self.end

    @property
    def acl_name(self) -> str | None:
        """Return the ACL name (``GUEST_IN``, or ``10`` for ``access-list 10``), else None."""
        if self.kind is not BlockKind.ACL:
            return None
        return self.name.split()[-1] if _is_numbered_name(self.name) else self.name.split()[3]

    @property
    def interface_name(self) -> str | None:
        """Return the interface name (``GigabitEthernet0/1``) of an interface block, else None."""
        if self.kind is not BlockKind.INTERFACE:
            return None
        return self.name.split(maxsplit=1)[1]


@dataclass(frozen=True, slots=True)
class LineMapping:
    """Where a Batfish (file, line) lands among the blocks of a config.

    Attributes:
        file: The file name as given, for example ``configs/edge.cfg``.
        line: The 1-based line number as given.
        block: The block that contains the line, or None.
        previous: The block that ends on the line just before, when that is a different block.
            Phase 1 finding 4: a warning on the first line after a block counts against it too.
    """

    file: str
    line: int
    block: Block | None
    previous: Block | None

    @property
    def blocks(self) -> tuple[Block, ...]:
        """Return the blocks the line counts against: the containing one, then the previous one."""
        return tuple(b for b in (self.block, self.previous) if b is not None)

    @property
    def block_names(self) -> tuple[str, ...]:
        """Return the names of :attr:`blocks`."""
        return tuple(b.name for b in self.blocks)

    @property
    def mapped(self) -> bool:
        """Return whether the line counts against at least one block.

        An unmapped warning must be treated as related by the coverage gate (C3).
        """
        return bool(self.blocks)


@dataclass(frozen=True, slots=True)
class ParsedConfig:
    """A config file split into lines and blocks.

    Build one with :func:`parse_config` or :func:`read_config`, not directly.

    Attributes:
        name: A label for messages, usually the snapshot-relative file name.
        lines: Every line of the file, numbered from 1.
        blocks: The blocks in file order.
        owners: For each line (index ``number - 1``), the index of its block in :attr:`blocks`, or
            None for a line that belongs to no block.
    """

    name: str
    lines: tuple[ConfigLine, ...]
    blocks: tuple[Block, ...]
    owners: tuple[int | None, ...] = field(repr=False)

    def text(self) -> str:
        """Return the file text rebuilt from the lines; it equals the parsed text exactly."""
        return "".join(line.raw for line in self.lines)

    def line(self, number: int) -> ConfigLine:
        """Return the line with a 1-based number.

        Args:
            number: A 1-based line number.

        Returns:
            The line.

        Raises:
            IndexError: The number is outside ``1..len(lines)``.
        """
        if not 1 <= number <= len(self.lines):
            raise IndexError(f"{self.name}: line {number} is outside 1..{len(self.lines)}")
        return self.lines[number - 1]

    def block_at(self, line: int) -> Block | None:
        """Return the block that contains a 1-based line, or None.

        Args:
            line: A 1-based line number. Numbers outside the file give None.

        Returns:
            The containing block, or None.
        """
        if not 1 <= line <= len(self.owners):
            return None
        index = self.owners[line - 1]
        return None if index is None else self.blocks[index]

    def map_line(self, line: int) -> LineMapping:
        """Map a 1-based line to its block and to the block that ends just before it.

        Args:
            line: A 1-based line number, for example ``parseWarning.Line``.

        Returns:
            The mapping. A line outside the file maps to no block.
        """
        if not 1 <= line <= len(self.lines):
            return LineMapping(file=self.name, line=line, block=None, previous=None)
        block = self.block_at(line)
        before = self.block_at(line - 1)
        previous = before if before is not None and before.end == line - 1 else None
        if previous is block:
            previous = None
        return LineMapping(file=self.name, line=line, block=block, previous=previous)

    def blocks_named(self, name: str) -> tuple[Block, ...]:
        """Return every block with this name, in file order.

        Args:
            name: A block name; runs of whitespace are made single before comparing.

        Returns:
            The blocks, possibly empty.
        """
        wanted = _normalise(name)
        return tuple(b for b in self.blocks if b.name == wanted)

    def acl_blocks(self, acl_name: str) -> tuple[Block, ...]:
        """Return the blocks that define an ACL, by ACL name.

        Args:
            acl_name: ``GUEST_IN``, or ``10`` for ``access-list 10``.

        Returns:
            The blocks, possibly empty (an ACL applied but never defined).
        """
        return tuple(b for b in self.blocks if b.acl_name == acl_name)


@dataclass(frozen=True, slots=True)
class _OpenBlock:
    """A block being built: its name, kind and line indexes, and the banner delimiter if open."""

    name: str
    kind: BlockKind
    members: list[ConfigLine]
    banner_delimiter: str | None


def split_lines(text: str, name: str = "<config>") -> tuple[ConfigLine, ...]:
    """Split config text into numbered lines, keeping each line's ending.

    Only ``\\n`` breaks a line, and ``\\r\\n`` counts as one break, which is how Batfish numbers
    lines (``docs/batfish_notes.md``, experiment 2). Joining :attr:`ConfigLine.raw` of the result
    gives ``text`` back exactly.

    Args:
        text: The config text.
        name: A label for error messages.

    Returns:
        The lines; empty for empty text.

    Raises:
        ConfigTextError: The text has a carriage return that is not followed by a line feed.
    """
    if not text:
        return ()
    parts = text.split(_LF)
    lines: list[ConfigLine] = []
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        if last and part == "":
            break
        body, ending = part, ("" if last else _LF)
        if not last and body.endswith(_CR):
            body, ending = body[:-1], _CRLF
        if _CR in body:
            raise ConfigTextError(
                f"{name}: line {index + 1} has a carriage return without a line feed; "
                "save the file with LF or CRLF line endings"
            )
        lines.append(ConfigLine(number=index + 1, text=body, ending=ending))
    return tuple(lines)


def parse_config(text: str, name: str = "<config>") -> ParsedConfig:
    """Split config text into lines and blocks (PROJECT_SPEC section 6).

    Args:
        text: The config text, with LF or CRLF line endings.
        name: A label for the config, normally the snapshot-relative file name such as
            ``configs/edge.cfg``; it is copied into every :class:`LineMapping`.

    Returns:
        The parsed config.

    Raises:
        ConfigTextError: The text has a carriage return that is not followed by a line feed.
    """
    lines = split_lines(text, name)
    blocks: list[Block] = []
    owners: list[int | None] = [None] * len(lines)
    current: _OpenBlock | None = None

    def close() -> None:
        nonlocal current
        if current is not None:
            for member in current.members:
                owners[member.number - 1] = len(blocks)
            blocks.append(Block(current.name, current.kind, tuple(current.members)))
            current = None

    for line in lines:
        if current is not None and current.banner_delimiter is not None:
            current.members.append(line)
            if current.banner_delimiter in line.text:
                current = _OpenBlock(current.name, current.kind, current.members, None)
            continue
        if _is_separator(line.text):
            close()
            continue
        if line.text[0].isspace():
            if current is not None:
                current.members.append(line)
            continue
        name_of_line = _block_name(line.text)
        if current is not None and current.name == name_of_line and _is_numbered_name(name_of_line):
            current.members.append(line)
            continue
        close()
        kind = _block_kind(name_of_line)
        delimiter = _open_banner_delimiter(line.text) if kind is BlockKind.BANNER else None
        current = _OpenBlock(name_of_line, kind, [line], delimiter)
    close()
    return ParsedConfig(name=name, lines=lines, blocks=tuple(blocks), owners=tuple(owners))


def read_config(path: Path, name: str | None = None) -> ParsedConfig:
    """Read and parse one config file. The file is opened for reading only.

    Args:
        path: The config file.
        name: The label for the config; defaults to the file name.

    Returns:
        The parsed config.

    Raises:
        ConfigTextError: The file is missing, a symlink, larger than :data:`MAX_CONFIG_BYTES`, or
            has a carriage return without a line feed.
    """
    label = name if name is not None else path.name
    if path.is_symlink():
        raise ConfigTextError(f"{label}: is a symbolic link; config files must be regular files")
    if not path.is_file():
        raise ConfigTextError(f"{label}: config file not found")
    size = path.stat().st_size
    if size > MAX_CONFIG_BYTES:
        raise ConfigTextError(f"{label}: {size} bytes is over the {MAX_CONFIG_BYTES}-byte limit")
    text = path.read_bytes().decode(ENCODING, ENCODING_ERRORS)
    return parse_config(text, label)


def read_snapshot(snapshot_dir: Path) -> dict[str, ParsedConfig]:
    """Read every config of a Batfish snapshot folder (the files under ``configs/``).

    Args:
        snapshot_dir: A snapshot folder, for example ``cases/demo/case3/new``.

    Returns:
        The parsed configs keyed by their snapshot-relative POSIX name (``configs/edge.cfg``), the
        same form as Batfish's ``Filename`` column, sorted by name.

    Raises:
        ConfigTextError: There is no ``configs/`` folder, a file or folder in it is a symbolic link,
            or a file cannot be read (see :func:`read_config`).
    """
    configs = snapshot_dir / CONFIGS_FOLDER
    if configs.is_symlink() or not configs.is_dir():
        raise ConfigTextError(f"{snapshot_dir.name}: no '{CONFIGS_FOLDER}' folder")
    result: dict[str, ParsedConfig] = {}
    for path in _walk_files(configs, ConfigTextError):
        key = path.relative_to(snapshot_dir).as_posix()
        result[key] = read_config(path, key)
    return dict(sorted(result.items()))


def locate(snapshot: Mapping[str, ParsedConfig], file: str, line: int) -> LineMapping:
    """Map a Batfish (file, line), such as a ``parseWarning`` row, to its blocks.

    Args:
        snapshot: Configs from :func:`read_snapshot`.
        file: Batfish's file name, for example ``configs/edge.cfg``. Back slashes are accepted.
        line: Batfish's 1-based line number.

    Returns:
        The mapping. A file that is not in the snapshot, or a line outside the file, maps to no
        block, which the coverage gate must count as related.
    """
    key = file.replace("\\", "/")
    config = snapshot.get(key)
    if config is None:
        return LineMapping(file=file, line=line, block=None, previous=None)
    return config.map_line(line)


# ---------------------------------------------------------------- block diff


class ChangeStatus(StrEnum):
    """How a block name differs between the old and the new config."""

    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"


@dataclass(frozen=True, slots=True)
class BlockChange:
    """One changed block name between an old and a new config.

    All blocks that share a name are compared together, so a name that appears twice is still one
    change. Lines are compared without trailing whitespace and without their line endings, so
    changing LF to CRLF is not a change.

    Attributes:
        name: The block name.
        kind: The block kind (from the new blocks, or the old ones when the block was removed).
        status: Added, removed or modified.
        old_blocks: The blocks with this name in the old config (empty when added).
        new_blocks: The blocks with this name in the new config (empty when removed).
        removed_lines: Old lines that are not in the new blocks, with their old line numbers.
        added_lines: New lines that are not in the old blocks, with their new line numbers.
    """

    name: str
    kind: BlockKind
    status: ChangeStatus
    old_blocks: tuple[Block, ...]
    new_blocks: tuple[Block, ...]
    removed_lines: tuple[ConfigLine, ...]
    added_lines: tuple[ConfigLine, ...]


@dataclass(frozen=True, slots=True)
class FileDiff:
    """The block changes of one config file.

    Attributes:
        file: The snapshot-relative file name, for example ``configs/edge.cfg``.
        in_old: Whether the file is in the old snapshot.
        in_new: Whether the file is in the new snapshot.
        changes: The changed blocks, in file order (old order first, then blocks only in new).
    """

    file: str
    in_old: bool
    in_new: bool
    changes: tuple[BlockChange, ...]


def diff_configs(old: ParsedConfig | None, new: ParsedConfig | None) -> tuple[BlockChange, ...]:
    """Return the block-level diff of an old and a new config.

    Args:
        old: The old config, or None when the file is new.
        new: The new config, or None when the file was removed.

    Returns:
        The changed blocks: names in the order they first appear in ``old``, then names that appear
        only in ``new``. Unchanged blocks are left out.
    """
    old_groups = _group_by_name(old.blocks if old is not None else ())
    new_groups = _group_by_name(new.blocks if new is not None else ())
    names = list(old_groups) + [n for n in new_groups if n not in old_groups]
    changes: list[BlockChange] = []
    for name in names:
        before = old_groups.get(name, ())
        after = new_groups.get(name, ())
        old_lines = [line for block in before for line in block.lines]
        new_lines = [line for block in after for line in block.lines]
        old_keys = [line.text.rstrip() for line in old_lines]
        new_keys = [line.text.rstrip() for line in new_lines]
        if old_keys == new_keys:
            continue
        removed: list[ConfigLine] = []
        added: list[ConfigLine] = []
        matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag in {"replace", "delete"}:
                removed.extend(old_lines[i1:i2])
            if tag in {"replace", "insert"}:
                added.extend(new_lines[j1:j2])
        status = (
            ChangeStatus.ADDED
            if not before
            else ChangeStatus.REMOVED
            if not after
            else ChangeStatus.MODIFIED
        )
        kind = (after or before)[0].kind
        changes.append(BlockChange(name, kind, status, before, after, tuple(removed), tuple(added)))
    return tuple(changes)


def diff_snapshots(
    old: Mapping[str, ParsedConfig], new: Mapping[str, ParsedConfig]
) -> tuple[FileDiff, ...]:
    """Return the block-level diff of two snapshots, file by file.

    Args:
        old: The old snapshot from :func:`read_snapshot`.
        new: The new snapshot from :func:`read_snapshot`.

    Returns:
        One :class:`FileDiff` per file that changed, sorted by file name. A file only in one
        snapshot has all its blocks added or removed.
    """
    diffs: list[FileDiff] = []
    for file in sorted(set(old) | set(new)):
        changes = diff_configs(old.get(file), new.get(file))
        if changes or (file in old) != (file in new):
            diffs.append(FileDiff(file, file in old, file in new, changes))
    return tuple(diffs)


# ---------------------------------------------------------------- patched copy (ADR 0006)


class EditAction(StrEnum):
    """The fixed set of line edits a patched copy may apply. No other text change is possible."""

    REMOVE = "remove"
    """Remove the line."""
    INSERT_BEFORE = "insert_before"
    """Insert ``text`` as a new line before the line (``len(lines) + 1`` appends at the end)."""
    REPLACE = "replace"
    """Replace the line with ``text``."""


@dataclass(frozen=True, slots=True)
class LineEdit:
    """One edit of one line, addressed by its line number in the unpatched file.

    Attributes:
        file: The snapshot-relative file name, for example ``configs/edge.cfg``.
        line: The 1-based line number in the original file.
        action: What to do.
        text: The new line (without a line ending) for ``INSERT_BEFORE`` and ``REPLACE``; None for
            ``REMOVE``. Root-cause fixes take it from a parsed line of the old or new config.
        expected: When set, the text the original line must have, so a stale line number is
            refused instead of silently editing the wrong line.
    """

    file: str
    line: int
    action: EditAction
    text: str | None = None
    expected: str | None = None


def apply_edits(config: ParsedConfig, edits: Sequence[LineEdit]) -> str:
    """Return the text of a config with line edits applied. Pure: nothing is written.

    Every line number refers to the original file, so the order of the edits does not matter,
    except that several inserts before the same line keep their given order. New lines take the
    file's line ending (CRLF when the file has any CRLF line, else LF).

    Args:
        config: The original config.
        edits: The edits for this config (their ``file`` is not checked here).

    Returns:
        The patched text.

    Raises:
        PatchError: A line number is out of range, ``expected`` does not match, ``text`` is missing,
            set for a removal, or contains a line break, or two edits remove or replace one line.
    """
    count = len(config.lines)
    inserts: dict[int, list[str]] = {}
    changed: dict[int, LineEdit] = {}
    for edit in edits:
        _check_edit(config, edit)
        if edit.action is EditAction.INSERT_BEFORE:
            inserts.setdefault(edit.line, []).append(str(edit.text))
            continue
        if edit.line in changed:
            raise PatchError(f"{config.name}: line {edit.line} is removed or replaced twice")
        changed[edit.line] = edit
    style = _CRLF if any(line.ending == _CRLF for line in config.lines) else _LF
    out: list[tuple[str, str]] = []
    for original in config.lines:
        out.extend((text, style) for text in inserts.get(original.number, ()))
        change = changed.get(original.number)
        if change is None:
            out.append((original.text, original.ending))
        elif change.action is EditAction.REPLACE:
            out.append((str(change.text), original.ending))
    out.extend((text, style) for text in inserts.get(count + 1, ()))
    return "".join(
        text + (ending or (style if index < len(out) - 1 else ""))
        for index, (text, ending) in enumerate(out)
    )


def build_patched_copy(snapshot_dir: Path, edits: Sequence[LineEdit], work_dir: Path) -> Path:
    """Copy a snapshot into a fresh temporary folder and apply line edits to the copy.

    The source folder is only read. The copy is made with :func:`tempfile.mkdtemp` inside
    ``work_dir``, every written path is checked to stay inside it, and on any error the copy is
    deleted before the error is raised. The caller deletes the returned folder; prefer
    :func:`patched_copy`, which does that in a ``finally`` block.

    Args:
        snapshot_dir: The snapshot to copy (for example ``cases/demo/case3/new``).
        edits: The edits; each ``file`` is a snapshot-relative POSIX name of a file in the copy.
        work_dir: An existing folder for the temporary copy, outside ``snapshot_dir``.

    Returns:
        The new folder, with the same layout as ``snapshot_dir``.

    Raises:
        PatchError: ``work_dir`` is missing or inside ``snapshot_dir``; the source has a symbolic
            link; an edit names an unsafe or unknown file; or an edit is invalid (see
            :func:`apply_edits`).
        ConfigTextError: An edited file cannot be parsed (see :func:`read_config`).
    """
    if not snapshot_dir.is_dir():
        raise PatchError(f"snapshot folder {snapshot_dir} does not exist")
    source = snapshot_dir.resolve()
    work = work_dir.resolve()
    if not work.is_dir():
        raise PatchError(f"work folder {work_dir} does not exist")
    if work == source or work.is_relative_to(source):
        raise PatchError("the work folder must be outside the snapshot folder")
    by_file: dict[str, list[LineEdit]] = {}
    for edit in edits:
        by_file.setdefault(_safe_relative(edit.file), []).append(edit)
    target = Path(tempfile.mkdtemp(prefix="patched-", dir=work))
    try:
        copied = _copy_tree(source, target)
        for file, file_edits in sorted(by_file.items()):
            if file not in copied:
                raise PatchError(f"{file}: not a file of the snapshot")
            original = read_config(source / file, file)
            patched = apply_edits(original, file_edits)
            destination = _inside(target, file)
            destination.write_bytes(patched.encode(ENCODING, ENCODING_ERRORS))
            LOGGER.debug("patched %s with %d edit(s) in %s", file, len(file_edits), target)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


@contextmanager
def patched_copy(snapshot_dir: Path, edits: Sequence[LineEdit], work_dir: Path) -> Iterator[Path]:
    """Yield a patched copy of a snapshot (:func:`build_patched_copy`) and delete it afterwards.

    Args:
        snapshot_dir: The snapshot to copy.
        edits: The line edits to apply to the copy.
        work_dir: An existing folder for the temporary copy, outside ``snapshot_dir``.

    Yields:
        The patched copy's folder. It is deleted when the ``with`` block ends, even on an error.
    """
    target = build_patched_copy(snapshot_dir, edits, work_dir)
    try:
        yield target
    finally:
        shutil.rmtree(target, ignore_errors=True)


# ---------------------------------------------------------------- helpers


def _normalise(text: str) -> str:
    """Return the text with surrounding whitespace removed and inner runs of whitespace single."""
    return " ".join(text.split())


def _is_separator(text: str) -> bool:
    """Return whether a line ends a block: blank, whitespace only, or ``!`` in column 0."""
    return not text.strip() or text.startswith("!")


def _block_name(header: str) -> str:
    """Return the block name of an unindented header line."""
    numbered = _NUMBERED_ACL.match(header)
    if numbered is not None:
        return f"access-list {numbered.group(1)}"
    return _normalise(header)


def _is_numbered_name(name: str) -> bool:
    """Return whether a block name is a numbered ACL name (``access-list 10``)."""
    words = name.split()
    return len(words) == _NUMBERED_ACL_WORDS and words[0] == "access-list" and words[1].isdigit()


def _block_kind(name: str) -> BlockKind:
    """Return the kind of a block from its name."""
    words = name.lower().split()
    if _is_numbered_name(name) or (
        len(words) >= _NAMED_ACL_MIN_WORDS
        and words[:2] == ["ip", "access-list"]
        and words[2] in _NAMED_ACL_TYPES
    ):
        return BlockKind.ACL
    if words[0] == "router" or words[:2] == ["ip", "route"]:
        return BlockKind.ROUTING
    if words[0] == "interface" and len(words) >= _INTERFACE_MIN_WORDS:
        return BlockKind.INTERFACE
    if words[0] == "banner":
        return BlockKind.BANNER
    return BlockKind.OTHER


def _open_banner_delimiter(header: str) -> str | None:
    """Return the delimiter of a banner that continues past its header line, else None.

    ``banner motd ^C`` opens a banner closed by the next line containing ``^C``; the delimiter is
    ``^C`` when the text starts with it, otherwise the first character. A banner closed on its own
    header line (``banner motd #Hello#``) or one with no delimiter gives None.
    """
    words = header.split(maxsplit=2)
    if len(words) > 1 and words[1].lower() in _BANNER_TYPES:
        rest = words[2] if len(words) == _BANNER_WITH_TYPE_WORDS else ""
    else:
        rest = header.split(maxsplit=1)[1] if len(words) > 1 else ""
    rest = rest.strip()
    if not rest:
        return None
    delimiter = _CARET_C if rest.startswith(_CARET_C) else rest[0]
    return None if delimiter in rest[len(delimiter) :] else delimiter


def _group_by_name(blocks: Iterable[Block]) -> dict[str, tuple[Block, ...]]:
    """Group blocks by name, keeping the order in which names first appear."""
    groups: dict[str, list[Block]] = {}
    for block in blocks:
        groups.setdefault(block.name, []).append(block)
    return {name: tuple(group) for name, group in groups.items()}


def _check_edit(config: ParsedConfig, edit: LineEdit) -> None:
    """Raise :class:`PatchError` if one edit is not valid for this config."""
    count = len(config.lines)
    highest = count + 1 if edit.action is EditAction.INSERT_BEFORE else count
    if not 1 <= edit.line <= highest:
        raise PatchError(f"{config.name}: line {edit.line} is outside 1..{highest}")
    if edit.action is EditAction.REMOVE:
        if edit.text is not None:
            raise PatchError(f"{config.name}: a removal of line {edit.line} takes no text")
    elif edit.text is None:
        raise PatchError(f"{config.name}: {edit.action.value} at line {edit.line} needs text")
    elif _LF in edit.text or _CR in edit.text:
        raise PatchError(f"{config.name}: the new text for line {edit.line} has a line break")
    if edit.expected is not None:
        if edit.line > count:
            raise PatchError(f"{config.name}: line {edit.line} does not exist to compare")
        actual = config.lines[edit.line - 1].text
        if actual != edit.expected:
            raise PatchError(
                f"{config.name}: line {edit.line} is {actual!r}, not the expected {edit.expected!r}"
            )


def _safe_relative(name: str) -> str:
    """Return a normalised snapshot-relative POSIX name, or raise if it could leave the folder."""
    posix = name.replace("\\", "/")
    path = PurePosixPath(posix)
    if (
        not posix
        or path.is_absolute()
        or posix[_DRIVE_COLON_INDEX : _DRIVE_COLON_INDEX + 1] == ":"
        or any(part in {"", ".", ".."} for part in posix.split("/"))
    ):
        raise PatchError(f"{name!r}: not a safe snapshot-relative file name")
    return path.as_posix()


def _inside(root: Path, relative: str) -> Path:
    """Return ``root / relative`` resolved, after checking it stays inside ``root``."""
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise PatchError(f"{relative!r}: resolves outside the patched copy")
    return candidate


def _walk_files(root: Path, error: type[ConfigTextError] | type[PatchError]) -> Iterator[Path]:
    """Yield the regular files under ``root`` in sorted order; raise ``error`` on a symlink."""
    for current, folders, files in os.walk(root, followlinks=False):
        folders.sort()
        here = Path(current)
        for entry in [*folders, *files]:
            if (here / entry).is_symlink():
                raise error(f"{(here / entry).relative_to(root).as_posix()}: is a symbolic link")
        for file in sorted(files):
            yield here / file


def _copy_tree(source: Path, target: Path) -> frozenset[str]:
    """Copy every regular file of ``source`` into ``target``; return the copied relative names."""
    copied: set[str] = set()
    for path in _walk_files(source, PatchError):
        relative = path.relative_to(source).as_posix()
        destination = _inside(target, relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(path.read_bytes())
        copied.add(relative)
    return frozenset(copied)
