"""Input loading for module M1: inventories, rules and config files, with safe paths.

This module is the file edge of M1. It finds the input files of a lab network or a case folder,
checks that every path stays inside a base folder, and hands the files to the validated loaders in
:mod:`changetwin.schema` (JSON with duplicate keys refused, YAML **only** through
:func:`yaml.safe_load`). It adds the checks that join files together: the inventories and the rules
must name the same topology, and every zone and device a rule names must be in each inventory.

Layouts it reads (PROJECT_SPEC sections 2 and 4):

- a lab network folder, e.g. ``networks/T1``: ``inventory.json``, ``rules.yaml`` and
  ``configs/<hostname>.cfg``;
- a case folder, e.g. ``cases/demo/case1``: ``inventory_old.json``, ``inventory_new.json``,
  ``rules.yaml``, ``old/configs/*.cfg`` and ``new/configs/*.cfg``.

A missing or unreadable config file is **not** an error here: the coverage gate (C1) reports it.
:func:`read_configs` returns the readable files and lists the others with a reason.

Example:
    >>> from pathlib import Path
    >>> network = load_network(Path("networks/T1"), base=Path("networks"))
    >>> network.inventory.devices[:2]
    ('edge', 'core')
    >>> configs = read_configs(Path("networks/T1"), base=Path("networks"))
    >>> sorted(configs.texts)[:2]
    ['acc', 'core']
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from types import MappingProxyType
from typing import Final

from changetwin.errors import SchemaError, UnsafePathError
from changetwin.schema import (
    DEVICE_PATTERN,
    Inventory,
    RulesFile,
    Snapshot,
    check_rules_against_inventory,
    is_valid_identifier,
    load_inventory,
    load_rules,
)

__all__ = [
    "CASE_INVENTORY_FILES",
    "CONFIGS_DIR",
    "CONFIG_SUFFIXES",
    "MAX_CONFIG_BYTES",
    "NETWORK_INVENTORY_FILE",
    "RULES_FILE",
    "CaseInputs",
    "ConfigFiles",
    "NetworkInputs",
    "load_case_inputs",
    "load_network",
    "read_configs",
    "resolve_inside",
    "resolve_named_dir",
]

LOGGER = logging.getLogger(__name__)

NETWORK_INVENTORY_FILE: Final = "inventory.json"
"""Inventory file name in a lab network folder."""

CASE_INVENTORY_FILES: Final[Mapping[Snapshot, str]] = MappingProxyType(
    {Snapshot.OLD: "inventory_old.json", Snapshot.NEW: "inventory_new.json"}
)
"""Inventory file name per snapshot in a case folder."""

RULES_FILE: Final = "rules.yaml"
"""Rules file name in both a network folder and a case folder."""

CONFIGS_DIR: Final = "configs"
"""Folder that holds the device config files."""

CONFIG_SUFFIXES: Final = (".cfg", ".txt")
"""Accepted config file suffixes (CLAUDE.md upload rules)."""

MAX_CONFIG_BYTES: Final = 20 * 1024 * 1024
"""Largest config file read (20 MB, the upload limit). A larger file is listed as unreadable."""

_DEVICE_RE: Final = re.compile(DEVICE_PATTERN)


# ---------------------------------------------------------------- safe paths


def _has_unsafe_part(part: str | PurePath) -> bool:
    r"""Tell whether a path part is absolute, has a drive or root, or contains ``..``.

    The part is read both as a POSIX and as a Windows path, so ``C:/x``, ``C:x``,
    ``\\server\share`` and ``a\..\b`` are refused on every operating system.
    """
    text = str(part)
    for flavour in (PurePosixPath, PureWindowsPath):
        pure = flavour(text)
        if pure.is_absolute() or pure.drive or pure.root or ".." in pure.parts:
            return True
    return False


def resolve_inside(base: Path, *parts: str | PurePath) -> Path:
    """Join ``parts`` to ``base`` and check the result stays inside ``base``.

    Every part must be relative and free of ``..``. No component below ``base`` may be a symlink,
    and the fully resolved path must lie inside the resolved ``base`` (threat model: path
    traversal). The target itself does not have to exist.

    Args:
        base: The folder the path must stay in. It must exist.
        parts: Relative path parts below ``base``.

    Returns:
        The resolved absolute path.

    Raises:
        UnsafePathError: If a part is absolute or contains ``..``, ``base`` is not a folder, a
            component is a symlink, or the path resolves outside ``base``.
    """
    for part in parts:
        if _has_unsafe_part(part):
            msg = f"path part '{PurePath(part).as_posix()}' must be relative and must not use '..'"
            raise UnsafePathError(msg)
    if not base.is_dir():
        msg = f"base folder '{base.as_posix()}' does not exist"
        raise UnsafePathError(msg)
    root = base.resolve()
    current = root
    for part in parts:
        for name in PurePath(part).parts:
            current = current / name
            if current.is_symlink():
                msg = f"'{current.relative_to(root).as_posix()}' is a symlink; symlinks are refused"
                raise UnsafePathError(msg)
    resolved = current.resolve()
    if not resolved.is_relative_to(root):  # pragma: no cover - blocked by the checks above
        msg = f"'{current.as_posix()}' resolves outside '{base.as_posix()}'"
        raise UnsafePathError(msg)
    return resolved


def _inside(folder: Path, base: Path) -> Path:
    """Return ``folder`` resolved, after checking it lies inside ``base`` and is a folder.

    The check is made on the absolute path *before* symlinks are resolved, so a symlinked folder
    below ``base`` is refused by :func:`resolve_inside` rather than followed.
    """
    if ".." in folder.parts:
        msg = f"'{folder.as_posix()}' must not use '..'"
        raise UnsafePathError(msg)
    base_abs = Path(os.path.abspath(base))
    folder_abs = Path(os.path.abspath(folder))
    if not folder_abs.is_relative_to(base_abs):
        msg = f"'{folder.as_posix()}' is outside the base folder '{base.as_posix()}'"
        raise UnsafePathError(msg)
    checked = resolve_inside(base, *folder_abs.relative_to(base_abs).parts)
    if not checked.is_dir():
        msg = f"'{folder.as_posix()}' is not a folder"
        raise UnsafePathError(msg)
    return checked


def resolve_named_dir(base: Path, name: str) -> Path:
    """Resolve a folder given by name (a case id or a network name) inside ``base``.

    Args:
        base: The folder that holds the named folders, e.g. ``cases/demo`` or ``networks``.
        name: The folder name; it must match ``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$``.

    Returns:
        The resolved folder.

    Raises:
        UnsafePathError: If the name breaks the identifier rule, the folder is a symlink, lies
            outside ``base`` or does not exist.
    """
    if not is_valid_identifier(name):
        msg = (
            "folder name must be 1 to 64 letters, digits, '_' or '-', "
            "starting with a letter or digit"
        )
        raise UnsafePathError(msg)
    folder = resolve_inside(base, name)
    if not folder.is_dir():
        msg = f"no folder named '{name}' in '{base.as_posix()}'"
        raise UnsafePathError(msg)
    return folder


# ---------------------------------------------------------------- inventories and rules


@dataclass(frozen=True)
class NetworkInputs:
    """The validated inputs of one lab network folder.

    Attributes:
        folder: The resolved network folder.
        inventory: Its ``inventory.json``.
        rules: Its ``rules.yaml``, checked against the inventory.
    """

    folder: Path
    inventory: Inventory
    rules: RulesFile


@dataclass(frozen=True)
class CaseInputs:
    """The validated inventories and rules of one case folder.

    Attributes:
        folder: The resolved case folder.
        inventory_old: ``inventory_old.json``.
        inventory_new: ``inventory_new.json``.
        rules: ``rules.yaml``, checked against both inventories.
    """

    folder: Path
    inventory_old: Inventory
    inventory_new: Inventory
    rules: RulesFile

    def inventory(self, snapshot: Snapshot) -> Inventory:
        """Return the inventory of one snapshot.

        Args:
            snapshot: ``Snapshot.OLD`` or ``Snapshot.NEW``.

        Returns:
            The matching inventory.
        """
        return self.inventory_old if snapshot is Snapshot.OLD else self.inventory_new


def _check_rules(rules: RulesFile, inventory: Inventory, inventory_name: str) -> None:
    """Run the schema cross-check and name the inventory file in the message."""
    try:
        check_rules_against_inventory(rules, inventory)
    except SchemaError as exc:
        msg = f"{inventory_name}: {exc}"
        raise SchemaError(msg) from exc


def load_network(folder: Path, *, base: Path) -> NetworkInputs:
    """Load and validate the inventory and rules of a lab network folder.

    Args:
        folder: The network folder, e.g. ``networks/T1``.
        base: The folder it must lie inside, e.g. ``networks``.

    Returns:
        The validated inputs.

    Raises:
        UnsafePathError: If ``folder`` is outside ``base``, is a symlink or does not exist.
        SchemaError: If a file is missing or invalid, or the rules name a zone or device the
            inventory does not have.
    """
    root = _inside(folder, base)
    inventory = load_inventory(resolve_inside(root, NETWORK_INVENTORY_FILE))
    rules = load_rules(resolve_inside(root, RULES_FILE))
    _check_rules(rules, inventory, NETWORK_INVENTORY_FILE)
    LOGGER.debug("loaded network %s from %s", inventory.topology, root)
    return NetworkInputs(folder=root, inventory=inventory, rules=rules)


def load_case_inputs(folder: Path, *, base: Path) -> CaseInputs:
    """Load and validate both inventories and the rules of a case folder.

    Both inventories and the rules must be for the same topology, and every zone and device a rule
    names must be in both inventories. (An incomplete-input case still lists a missing device in
    its inventory, so this holds for every case.)

    Args:
        folder: The case folder, e.g. ``cases/demo/case1``.
        base: The folder it must lie inside, e.g. ``cases``.

    Returns:
        The validated inputs.

    Raises:
        UnsafePathError: If ``folder`` is outside ``base``, is a symlink or does not exist.
        SchemaError: If a file is missing or invalid, the topologies differ, or a rule names a zone
            or device that an inventory does not have.
    """
    root = _inside(folder, base)
    old_name = CASE_INVENTORY_FILES[Snapshot.OLD]
    new_name = CASE_INVENTORY_FILES[Snapshot.NEW]
    inventory_old = load_inventory(resolve_inside(root, old_name))
    inventory_new = load_inventory(resolve_inside(root, new_name))
    rules = load_rules(resolve_inside(root, RULES_FILE))
    if inventory_old.topology != inventory_new.topology:
        msg = (
            f"{old_name} is for {inventory_old.topology} but {new_name} is for "
            f"{inventory_new.topology}"
        )
        raise SchemaError(msg)
    _check_rules(rules, inventory_old, old_name)
    _check_rules(rules, inventory_new, new_name)
    LOGGER.debug("loaded case inputs for %s from %s", rules.topology, root)
    return CaseInputs(
        folder=root, inventory_old=inventory_old, inventory_new=inventory_new, rules=rules
    )


# ---------------------------------------------------------------- config files


@dataclass(frozen=True)
class ConfigFiles:
    """The device config files of one snapshot.

    Attributes:
        folder: The resolved ``configs`` folder (it may not exist).
        texts: Device name (the file name without its suffix) -> file text, for readable files.
        unreadable: ``(file name, reason)`` for each file that could not be used.
    """

    folder: Path
    texts: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    unreadable: tuple[tuple[str, str], ...] = ()


def _read_config(path: Path) -> str | None:
    """Return the text of one config file, or ``None`` if it is too large or not UTF-8."""
    with path.open("rb") as handle:
        raw = handle.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def read_configs(snapshot_folder: Path, *, base: Path) -> ConfigFiles:
    """Read the ``configs/*.cfg`` (and ``*.txt``) files of one snapshot folder.

    The device name is the file name without its suffix (PROJECT_SPEC section 2). Files with
    another suffix and sub-folders are ignored. A file that is too large, is not UTF-8, has a name
    that is not a device name, or shares its device name with another file is listed in
    ``unreadable`` instead of ``texts``, so the coverage gate can report it.

    Args:
        snapshot_folder: A folder holding ``configs/``, e.g. ``networks/T1`` or
            ``cases/demo/case1/new``.
        base: The folder ``snapshot_folder`` must lie inside.

    Returns:
        The readable texts and the unreadable files. A missing ``configs/`` folder gives none.

    Raises:
        UnsafePathError: If a path leaves ``base`` or a config file is a symlink.
    """
    root = _inside(snapshot_folder, base)
    configs = resolve_inside(root, CONFIGS_DIR)
    if not configs.is_dir():
        LOGGER.info("no configs folder in %s", root)
        return ConfigFiles(folder=configs)
    candidates: dict[str, list[Path]] = {}
    for path in sorted(configs.iterdir()):
        if path.is_symlink():
            msg = f"config file '{path.name}' is a symlink; symlinks are refused"
            raise UnsafePathError(msg)
        if path.is_file() and path.suffix in CONFIG_SUFFIXES:
            candidates.setdefault(path.stem, []).append(path)
    texts: dict[str, str] = {}
    unreadable: list[tuple[str, str]] = []
    for device, paths in candidates.items():
        if len(paths) > 1:
            unreadable.extend(
                (path.name, "another file has the same device name") for path in paths
            )
        elif _DEVICE_RE.fullmatch(device) is None:
            unreadable.append((paths[0].name, "file name is not a device name"))
        else:
            text = _read_config(paths[0])
            if text is None:
                unreadable.append((paths[0].name, "file is larger than 20 MB or not UTF-8"))
            else:
                texts[device] = text
    return ConfigFiles(
        folder=configs, texts=MappingProxyType(texts), unreadable=tuple(sorted(unreadable))
    )
