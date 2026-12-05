"""Evidence tool: save the raw Batfish facts of both snapshots of a case, with versions and hashes.

For each case folder (``cases/<group>/<case>/``, layout in ``cases/README.md``) the tool

1. validates the inputs: the group and case names (``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$``), that the
   folders resolve inside the cases folder, ``case.yaml``, ``rules.yaml`` and both inventories
   (through :mod:`changetwin.schema`, YAML only via ``yaml.safe_load``), and that the config files
   are plain ``*.cfg`` files (no links);
2. loads ``old/`` and ``new/`` into Batfish **exactly as they are on disk** (threat model C35: the
   files given to Batfish are never masked, because a masked line can itself cause a parse warning);
3. saves, for both snapshots, the raw answers of the PROJECT_SPEC section 6 questions:
   ``fileParseStatus``, ``initIssues``, ``parseWarning``, ``layer3Edges``, ``undefinedReferences``,
   and ``reachability`` for every rule with ``actions=SUCCESS`` and with ``actions=FAILURE``; and,
   between the snapshots, ``differentialReachability`` (new against old as the reference) for every
   rule's packets;
4. writes ``manifest.json`` (Batfish version, image, pybatfish version, the SHA-256 of every input
   file, the run time, the masking record and the SHA-256 of every evidence file), ``summary.json``
   and ``summary.txt`` (counts and dispositions read from the saved answers; **no verdict**: the
   gate and the verdict belong to Phase 2), and ``change.diff`` (old against new configs).

**Raw means raw.** Each ``*.json`` answer file is the answer object pybatfish returned (a JSON
dict from the service), written as it came. The only change ever made to it is masking
(:func:`mask_answer`): passwords and community strings inside the answer rows are replaced by
:data:`MASK` in these evidence copies only, and the number of replaced values is recorded in the
manifest. ``change.diff`` is masked the same way (:func:`mask_text`).

The module has a pure part (input validation, masking, the hash manifest, the summary, the
comparison used by the integration test), unit-tested in ``tests/unit/test_evidence.py``, and a
Batfish I/O edge (:class:`BatfishEvidenceBackend`) that imports pybatfish only when used. Every run
works in its own uniquely named Batfish network that is deleted at the end
(:func:`tools.batfish_smoke.temporary_network`).

Example:
    Start Batfish with ``docker compose up -d``, then run::

        uv run --group integration python -m tools.evidence                 # every demo case
        uv run --group integration python -m tools.evidence case1 case5
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import ipaddress
import json
import logging
import re
import shutil
import sys
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from changetwin.errors import ChangeTwinError
from changetwin.schema import (
    CaseSpec,
    Inventory,
    RulesFile,
    check_rules_against_inventory,
    is_valid_identifier,
    load_case,
    load_inventory,
    load_rules,
)
from tools.baseline_check import BaselineInputError, rule_flow
from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    NETWORK_PREFIX_PATTERN,
    SnapshotPathError,
    format_table,
    temporary_network,
    validate_snapshot_dir,
)
from tools.experiments.common import RuleFlow

__all__ = [
    "ACTIONS",
    "EVIDENCE_FORMAT",
    "EXIT_BAD_INPUT",
    "EXIT_OK",
    "EXIT_SERVICE_ERROR",
    "MASK",
    "SNAPSHOTS",
    "TABLE_QUESTIONS",
    "BatfishEvidenceBackend",
    "BatfishService",
    "BatfishServiceError",
    "CaseInputs",
    "EvidenceBackend",
    "EvidenceInputError",
    "InputFile",
    "RunRecord",
    "answer_rows",
    "build_summary",
    "case_input_files",
    "change_diff",
    "collect_answers",
    "collect_case",
    "compare_evidence",
    "file_manifest",
    "format_summary",
    "image_from_compose",
    "load_case_inputs",
    "main",
    "mask_answer",
    "mask_line",
    "mask_text",
    "mask_value",
    "resolve_case_dir",
    "resolve_output_dir",
    "run_cases",
    "sha256_bytes",
    "write_evidence",
    "zones_touched",
]

LOGGER = logging.getLogger("changetwin.tools.evidence")

REPO_ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = REPO_ROOT / "cases"
EVIDENCE_DIR = REPO_ROOT / "evidence"
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
DEFAULT_GROUP = "demo"
NETWORK_PREFIX = "changetwin-evidence"
"""Prefix of the per-run Batfish network; a random suffix is added and the network is deleted."""

EVIDENCE_FORMAT = "changetwin-evidence/1"
SNAPSHOTS = ("old", "new")
"""Snapshot names used in Batfish and as evidence subfolders (fixed, so answers are comparable)."""
TABLE_QUESTIONS = (
    "fileParseStatus",
    "initIssues",
    "parseWarning",
    "layer3Edges",
    "undefinedReferences",
)
"""The PROJECT_SPEC section 6 table questions asked of each snapshot, without parameters."""
ACTIONS = ("SUCCESS", "FAILURE")
CONFIG_SUFFIX = ".cfg"
CASE_FILES = ("case.yaml", "rules.yaml", "inventory_old.json", "inventory_new.json")
"""The case files read as input besides the configs; every one is hashed in the manifest."""

MASK = "<masked>"
"""What a password or community string is replaced with in an evidence copy."""

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_SERVICE_ERROR = 3

JsonValue = Any
"""A value parsed from JSON (dict, list, str, int, float, bool or None)."""


class EvidenceInputError(ChangeTwinError):
    """A group, case or output name, folder or input file was rejected before Batfish was asked."""


class BatfishServiceError(ChangeTwinError):
    """Batfish could not be reached or returned an error while evidence was collected."""


# ------------------------------------------------------------------ masking (pure)

_VALUE_AFTER = frozenset({"password", "secret", "authentication-key", "key-string", "md5"})
"""Keywords whose next value (after an optional one-digit encryption type) is a secret."""
_COMMUNITY = "community"
_SERVER_KEY = frozenset({"tacacs-server", "radius-server"})
_SNMP_HOST_FLAGS = frozenset({"informs", "traps"})
_ENCRYPTION_TYPE = re.compile(r"^[0-9]$")
_TOKEN_SPLIT = re.compile(r"(\s+)")


def _secret_after(words: Sequence[str], index: int) -> int | None:
    """Return the index of the secret that follows keyword ``index``, skipping a type digit (pure).

    ``password 7 0822455D0A16`` has the type ``7`` before the value; ``password 7`` alone has only
    one token, and that token is taken as the value.

    Args:
        words: The line's words.
        index: The index of the keyword.

    Returns:
        The index of the secret value, or ``None`` when no word follows the keyword.
    """
    following = index + 1
    if following >= len(words):
        return None
    if _ENCRYPTION_TYPE.fullmatch(words[following]) and following + 1 < len(words):
        return following + 1
    return following


def _snmp_host_community(words: Sequence[str]) -> int | None:
    """Return the community index of ``snmp-server host <addr> [traps] [version v] <community>``.

    Args:
        words: The line's words, lower-cased.

    Returns:
        The index of the community string, or ``None`` if the line has none.
    """
    if words[:2] != ["snmp-server", "host"]:
        return None
    index = 3
    if index < len(words) and words[index] in _SNMP_HOST_FLAGS:
        index += 1
    if index < len(words) and words[index] == "version":
        index += 2
        if words[index - 1 : index] == ["3"]:
            index += 1
    return index if index < len(words) else None


def _secret_indexes(words: Sequence[str]) -> set[int]:
    """Return the indexes of every word on one line that is a password or community string (pure).

    The rules cover Cisco IOS ``password``/``secret`` forms (``enable``, ``username``, ``line``),
    ``snmp-server community``, ``snmp-server host ... <community>``, ``authentication-key``,
    ``key-string``, ``message-digest-key ... md5``, ``tacacs-server key``/``radius-server key``
    and the ``key <type> <value>`` line of a server block. Each keyword is checked in the original
    words, so ``password secret foo`` masks both ``secret`` and ``foo``.

    Args:
        words: The line's words (any case).

    Returns:
        The indexes to mask.
    """
    lower = [word.lower() for word in words]
    found: set[int] = set()
    for index, word in enumerate(lower):
        target: int | None = None
        if word in _VALUE_AFTER:
            target = _secret_after(lower, index)
        elif word == _COMMUNITY:
            target = index + 1 if index + 1 < len(lower) else None
        elif word == "key" and (
            (index > 0 and lower[index - 1] in _SERVER_KEY)
            or (
                index == 0
                and len(lower) == 3  # noqa: PLR2004 (key, type, value)
                and _ENCRYPTION_TYPE.fullmatch(lower[1])
            )
        ):
            target = _secret_after(lower, index)
        if target is not None:
            found.add(target)
    host = _snmp_host_community(lower)
    if host is not None:
        found.add(host)
    return found


def mask_line(line: str) -> tuple[str, int]:
    """Mask the passwords and community strings on one line, keeping its spacing (pure).

    Args:
        line: One line, with or without its line ending.

    Returns:
        The masked line and the number of values replaced (a value that already is :data:`MASK`
        is not counted, so masking twice changes nothing and counts nothing).
    """
    parts = _TOKEN_SPLIT.split(line)
    word_positions = [i for i, part in enumerate(parts) if part and not part.isspace()]
    words = [parts[i] for i in word_positions]
    replaced = 0
    for index in _secret_indexes(words):
        position = word_positions[index]
        if parts[position] != MASK:
            parts[position] = MASK
            replaced += 1
    return "".join(parts), replaced


def mask_text(text: str) -> tuple[str, int]:
    """Mask every line of a text, keeping its line endings exactly (pure).

    Args:
        text: Any text, for example a config file or a diff.

    Returns:
        The masked text and the number of values replaced.
    """
    total = 0
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        masked, count = mask_line(line)
        lines.append(masked)
        total += count
    return "".join(lines), total


def mask_value(value: JsonValue) -> tuple[JsonValue, int]:
    """Mask every string in a JSON value; numbers, booleans, nulls and keys stay as they are (pure).

    Args:
        value: A value parsed from JSON.

    Returns:
        A new value of the same shape, and the number of values replaced.
    """
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        total = 0
        items: list[JsonValue] = []
        for item in value:
            masked, count = mask_value(item)
            items.append(masked)
            total += count
        return items, total
    if isinstance(value, dict):
        total = 0
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            masked, count = mask_value(item)
            result[key] = masked
            total += count
        return result, total
    return value, 0


def mask_answer(answer: Mapping[str, JsonValue]) -> tuple[dict[str, JsonValue], int]:
    """Mask the row data of a raw answer; Batfish's own metadata stays exactly as returned (pure).

    Only ``answerElements[i].rows`` hold text taken from the configs (``Text``, ``Line_Text``,
    traces). The question, column descriptions and summary are Batfish's own text and are never
    changed, so a description that happens to contain a word such as ``key`` is not altered.

    Args:
        answer: A raw answer as returned by the service.

    Returns:
        A copy with every string inside the rows masked, and the number of values replaced.
    """
    copy: dict[str, JsonValue] = json.loads(json.dumps(answer))
    total = 0
    elements = copy.get("answerElements")
    if isinstance(elements, list):
        for element in elements:
            if isinstance(element, dict) and "rows" in element:
                element["rows"], count = mask_value(element["rows"])
                total += count
    return copy, total


# ------------------------------------------------------------------ hash manifest


@dataclass(frozen=True)
class InputFile:
    """One hashed input file.

    Attributes:
        path: The path relative to the manifest root, with ``/`` separators.
        sha256: The SHA-256 of the file's bytes, in hex.
        bytes: The file size.
    """

    path: str
    sha256: str
    bytes: int

    def as_json(self) -> dict[str, JsonValue]:
        """Return the entry as written to ``manifest.json``."""
        return {"path": self.path, "sha256": self.sha256, "bytes": self.bytes}


def sha256_bytes(data: bytes) -> str:
    """Return the SHA-256 of some bytes in hex (pure).

    Args:
        data: The bytes.

    Returns:
        64 lower-case hex digits.
    """
    return hashlib.sha256(data).hexdigest()


def file_manifest(paths: Iterable[Path], root: Path) -> list[InputFile]:
    """Hash every file and return the entries sorted by relative path.

    Args:
        paths: The files to hash.
        root: The folder the paths are written relative to; every file must resolve inside it.

    Returns:
        One entry per file, sorted by path.

    Raises:
        EvidenceInputError: If a path is a link, is not a regular file, resolves outside ``root``,
            or is given twice.
    """
    base = root.resolve()
    entries: dict[str, InputFile] = {}
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise EvidenceInputError(f"{path}: not a regular file (links are not accepted)")
        resolved = path.resolve()
        if not resolved.is_relative_to(base):
            raise EvidenceInputError(f"{path}: resolves outside {base}")
        relative = resolved.relative_to(base).as_posix()
        if relative in entries:
            raise EvidenceInputError(f"{relative}: listed twice")
        data = resolved.read_bytes()
        entries[relative] = InputFile(relative, sha256_bytes(data), len(data))
    return [entries[key] for key in sorted(entries)]


# ------------------------------------------------------------------ inputs


@dataclass(frozen=True)
class CaseInputs:
    """The validated inputs of one case.

    Attributes:
        group: The case group, for example ``demo``.
        name: The case folder name, for example ``case1``.
        folder: The resolved case folder.
        case: The validated ``case.yaml``.
        rules: The validated ``rules.yaml``.
        inventories: The validated inventory of each snapshot (``old``, ``new``).
        configs: The config files of each snapshot, sorted by name.
    """

    group: str
    name: str
    folder: Path
    case: CaseSpec
    rules: RulesFile
    inventories: Mapping[str, Inventory]
    configs: Mapping[str, tuple[Path, ...]]

    def snapshot_dir(self, snapshot: str) -> Path:
        """Return the folder of ``old`` or ``new`` (the one with ``configs/``)."""
        return self.folder / snapshot


def _checked_name(kind: str, name: str) -> str:
    """Return ``name`` if it is a valid identifier.

    Args:
        kind: What the name is, for the message.
        name: The name.

    Returns:
        The name.

    Raises:
        EvidenceInputError: If it does not match ``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$``.
    """
    if not is_valid_identifier(name):
        raise EvidenceInputError(f"{kind} {name!r} must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,63}}$")
    return name


def _child_dir(base: Path, *names: str) -> Path:
    """Return ``base/names...`` resolved, refusing anything that leaves ``base``.

    Args:
        base: The folder the result must stay inside.
        names: Validated path parts.

    Returns:
        The resolved folder (it need not exist).

    Raises:
        EvidenceInputError: If the resolved path is not exactly ``base/names...`` (for example
            because a part is a link).
    """
    resolved_base = base.resolve()
    expected = resolved_base.joinpath(*names)
    resolved = expected.resolve()
    if resolved != expected or not resolved.is_relative_to(resolved_base):
        raise EvidenceInputError(f"{'/'.join(names)} resolves to {resolved}, outside {base}")
    return resolved


def resolve_case_dir(cases_dir: Path, group: str, name: str) -> Path:
    """Return a case folder, refusing names and paths that could escape the cases folder.

    Args:
        cases_dir: The folder that holds the case groups (normally ``cases/``).
        group: The group name, for example ``demo``.
        name: The case name, for example ``case1``.

    Returns:
        The resolved ``cases_dir/group/name``.

    Raises:
        EvidenceInputError: If a name is invalid, the folder resolves elsewhere or is missing.
    """
    folder = _child_dir(cases_dir, _checked_name("group", group), _checked_name("case", name))
    if not folder.is_dir():
        raise EvidenceInputError(f"case folder {group}/{name} does not exist")
    return folder


def resolve_output_dir(evidence_dir: Path, group: str, name: str) -> Path:
    """Return the evidence folder of one case, inside the evidence folder.

    Args:
        evidence_dir: The folder that holds the evidence (normally ``evidence/``).
        group: The group name.
        name: The case name.

    Returns:
        The resolved ``evidence_dir/group/name`` (it need not exist).

    Raises:
        EvidenceInputError: If a name is invalid or the folder resolves elsewhere.
    """
    return _child_dir(evidence_dir, _checked_name("group", group), _checked_name("case", name))


def _snapshot_configs(folder: Path, snapshot: str) -> tuple[Path, ...]:
    """List one snapshot's ``*.cfg`` files, refusing links, outside files and other entries.

    Args:
        folder: The resolved case folder.
        snapshot: ``old`` or ``new``.

    Returns:
        The config files, sorted by name.

    Raises:
        EvidenceInputError: If the snapshot folder is invalid, has an entry that is not a plain
            ``*.cfg`` file, or has no config file at all.
    """
    try:
        snapshot_dir = validate_snapshot_dir(folder / snapshot, folder)
    except SnapshotPathError as exc:
        raise EvidenceInputError(str(exc)) from exc
    configs = snapshot_dir / "configs"
    files: list[Path] = []
    for path in sorted(configs.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix != CONFIG_SUFFIX:
            raise EvidenceInputError(f"{snapshot}/configs/{path.name}: only plain *.cfg files")
        if path.resolve().parent != configs.resolve():
            raise EvidenceInputError(f"{snapshot}/configs/{path.name}: resolves outside configs/")
        files.append(path)
    if not files:
        raise EvidenceInputError(f"{snapshot}/configs has no {CONFIG_SUFFIX} file")
    return tuple(files)


def load_case_inputs(cases_dir: Path, group: str, name: str) -> CaseInputs:
    """Validate and load one case's spec, rules, inventories and config file lists (no Batfish).

    Args:
        cases_dir: The folder that holds the case groups.
        group: The group name.
        name: The case name.

    Returns:
        The validated inputs.

    Raises:
        EvidenceInputError: If a name, folder or file is rejected, or the case, rules and
            inventories disagree on the topology.
    """
    folder = resolve_case_dir(cases_dir, group, name)
    for file in CASE_FILES:
        path = folder / file
        if path.is_symlink() or not path.is_file():
            raise EvidenceInputError(f"{group}/{name}/{file}: missing or not a regular file")
    try:
        case = load_case(folder / "case.yaml")
        rules = load_rules(folder / "rules.yaml")
        inventories = {
            snapshot: load_inventory(folder / f"inventory_{snapshot}.json")
            for snapshot in SNAPSHOTS
        }
        for inventory in inventories.values():
            check_rules_against_inventory(rules, inventory)
    except ChangeTwinError as exc:
        raise EvidenceInputError(f"{group}/{name}: {exc}") from exc
    topologies = {str(case.topology), str(rules.topology)} | {
        str(inventory.topology) for inventory in inventories.values()
    }
    if len(topologies) != 1:
        raise EvidenceInputError(
            f"{group}/{name}: case, rules and inventories name different topologies "
            f"{sorted(topologies)}"
        )
    configs = {snapshot: _snapshot_configs(folder, snapshot) for snapshot in SNAPSHOTS}
    return CaseInputs(group, name, folder, case, rules, inventories, configs)


def case_input_files(inputs: CaseInputs) -> list[Path]:
    """Return every input file of a case: the case files and both snapshots' configs (pure).

    Args:
        inputs: The validated inputs.

    Returns:
        The files, in no particular order (:func:`file_manifest` sorts them).
    """
    files = [inputs.folder / file for file in CASE_FILES]
    for snapshot in SNAPSHOTS:
        files.extend(inputs.configs[snapshot])
    return files


def image_from_compose(compose_file: Path) -> str:
    """Return the Batfish image pinned in ``docker-compose.yml``.

    Args:
        compose_file: The compose file.

    Returns:
        The ``image`` value of the ``batfish`` service.

    Raises:
        EvidenceInputError: If the file cannot be read or has no pinned ``batfish`` image.
    """
    try:
        data = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvidenceInputError(f"{compose_file.name}: {exc}") from exc
    image = None
    if isinstance(data, dict):
        services = data.get("services")
        if isinstance(services, dict) and isinstance(services.get("batfish"), dict):
            image = services["batfish"].get("image")
    if not isinstance(image, str) or "@sha256:" not in image:
        raise EvidenceInputError(f"{compose_file.name}: no batfish image pinned by digest")
    return image


# ------------------------------------------------------------------ reading answers (pure)


def answer_rows(answer: Mapping[str, JsonValue]) -> list[dict[str, JsonValue]]:
    """Return the rows of a raw table answer (pure).

    Args:
        answer: A raw answer as saved (``answerElements[0].rows``).

    Returns:
        The rows, unchanged.

    Raises:
        EvidenceInputError: If the answer does not have that shape.
    """
    elements = answer.get("answerElements")
    if not isinstance(elements, list) or not elements or not isinstance(elements[0], dict):
        raise EvidenceInputError("answer has no answerElements")
    rows = elements[0].get("rows")
    if not isinstance(rows, list):
        raise EvidenceInputError("answer has no rows")
    return rows


def _dispositions(rows: Iterable[Mapping[str, JsonValue]], column: str) -> list[str]:
    """Return every trace disposition in one column of the rows, sorted, each once (pure).

    Args:
        rows: Raw rows.
        column: ``Traces``, ``Snapshot_Traces`` or ``Reference_Traces``.

    Returns:
        The sorted unique dispositions.
    """
    return sorted(
        {str(trace.get("disposition")) for row in rows for trace in row.get(column) or []}
    )


def zones_touched(
    rows: Iterable[Mapping[str, JsonValue]], inventories: Iterable[Inventory]
) -> list[str]:
    """Return the zones whose subnet holds a flow's source or destination address (pure).

    This is PROJECT_SPEC section 6's "number of zones those flows touch" for
    ``differentialReachability``; the zones of both inventories are used.

    Args:
        rows: Raw ``differentialReachability`` rows.
        inventories: The inventories whose zones are matched.

    Returns:
        The zone names, sorted, each once.
    """
    zones = [
        (zone.name, ipaddress.ip_network(str(zone.cidr)))
        for inventory in inventories
        for zone in inventory.zones
    ]
    touched: set[str] = set()
    for row in rows:
        flow = row.get("Flow") or {}
        for key in ("srcIp", "dstIp"):
            address = ipaddress.ip_address(str(flow[key]))
            touched.update(name for name, network in zones if address in network)
    return sorted(touched)


# ------------------------------------------------------------------ Batfish questions


class EvidenceBackend(Protocol):
    """The Batfish questions the tool asks; :class:`BatfishEvidenceBackend` is the real one."""

    def load(self, folder: Path, snapshot: str) -> None:
        """Load a snapshot folder under the given name."""

    def table(self, question: str, snapshot: str) -> dict[str, JsonValue]:
        """Return the raw answer of one parameterless table question."""

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> dict[str, JsonValue]:
        """Return the raw ``reachability`` answer for one rule's packets and one action."""

    def differential(self, snapshot: str, reference: str, flow: RuleFlow) -> dict[str, JsonValue]:
        """Return the raw ``differentialReachability`` answer for one rule's packets."""

    def versions(self) -> dict[str, str]:
        """Return the Batfish service and pybatfish versions."""


def collect_answers(backend: EvidenceBackend, inputs: CaseInputs) -> dict[str, JsonValue]:
    """Load both snapshots and ask every question; return the raw answers by evidence path.

    The snapshots are loaded from the case folder itself, never from a masked copy (C35).

    Args:
        backend: The Batfish questions (real or, in unit tests, canned).
        inputs: The validated case.

    Returns:
        Evidence path (for example ``new/reachability/R1-FAILURE.json``) to raw answer.
    """
    answers: dict[str, JsonValue] = {}
    for snapshot in SNAPSHOTS:
        backend.load(inputs.snapshot_dir(snapshot), snapshot)
    for snapshot in SNAPSHOTS:
        for question in TABLE_QUESTIONS:
            answers[f"{snapshot}/{question}.json"] = backend.table(question, snapshot)
        for rule in inputs.rules.rules:
            flow = _flow(rule_id=str(rule.id), inputs=inputs, snapshot=snapshot)
            for action in ACTIONS:
                answers[f"{snapshot}/reachability/{rule.id}-{action}.json"] = backend.reachability(
                    snapshot, flow, action
                )
    for rule in inputs.rules.rules:
        flow = _flow(rule_id=str(rule.id), inputs=inputs, snapshot="new")
        answers[f"differentialReachability/{rule.id}.json"] = backend.differential(
            "new", "old", flow
        )
    return answers


def _flow(*, rule_id: str, inputs: CaseInputs, snapshot: str) -> RuleFlow:
    """Build one rule's packets from the snapshot's own inventory.

    Args:
        rule_id: The rule id.
        inputs: The validated case.
        snapshot: ``old`` or ``new``.

    Returns:
        The packets.

    Raises:
        EvidenceInputError: If the rule's source zone is missing from the inventory.
    """
    rule = next(item for item in inputs.rules.rules if str(item.id) == rule_id)
    try:
        return rule_flow(rule, inputs.inventories[snapshot])
    except BaselineInputError as exc:
        raise EvidenceInputError(f"{inputs.group}/{inputs.name} {snapshot}: {exc}") from exc


# ------------------------------------------------------------------ summary (pure)


def build_summary(inputs: CaseInputs, answers: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Read counts and dispositions out of the saved answers (pure; no verdict is computed).

    Args:
        inputs: The validated case.
        answers: The (masked) answers by evidence path, from :func:`collect_answers`.

    Returns:
        The summary written to ``summary.json``.
    """
    snapshots: dict[str, JsonValue] = {}
    for snapshot in SNAPSHOTS:
        status = answer_rows(answers[f"{snapshot}/fileParseStatus.json"])
        warnings = answer_rows(answers[f"{snapshot}/parseWarning.json"])
        issues = answer_rows(answers[f"{snapshot}/initIssues.json"])
        undefined = answer_rows(answers[f"{snapshot}/undefinedReferences.json"])
        edges = answer_rows(answers[f"{snapshot}/layer3Edges.json"])
        reach: dict[str, JsonValue] = {}
        for rule in inputs.rules.rules:
            for action in ACTIONS:
                rows = answer_rows(answers[f"{snapshot}/reachability/{rule.id}-{action}.json"])
                reach[f"{rule.id}-{action}"] = {
                    "rows": len(rows),
                    "dispositions": _dispositions(rows, "Traces"),
                }
        snapshots[snapshot] = {
            "fileParseStatus": [[row.get("File_Name"), row.get("Status")] for row in status],
            "parseWarning": [
                [row.get("Filename"), row.get("Line"), row.get("Text")] for row in warnings
            ],
            "initIssues": [
                [row.get("Type"), row.get("Details"), row.get("Line_Text")] for row in issues
            ],
            "undefinedReferences": [
                [row.get("File_Name"), row.get("Struct_Type"), row.get("Ref_Name")]
                for row in undefined
            ],
            "layer3Edges": len(edges),
            "reachability": reach,
        }
    differential: dict[str, JsonValue] = {}
    for rule in inputs.rules.rules:
        rows = answer_rows(answers[f"differentialReachability/{rule.id}.json"])
        zones = zones_touched(rows, inputs.inventories.values())
        differential[str(rule.id)] = {
            "changed_flows": len(rows),
            "zones_touched": len(zones),
            "zones": zones,
            "new_dispositions": _dispositions(rows, "Snapshot_Traces"),
            "old_dispositions": _dispositions(rows, "Reference_Traces"),
        }
    return {
        "case": str(inputs.case.id),
        "target_rule": str(inputs.case.target_rule),
        "snapshots": snapshots,
        "differentialReachability": differential,
    }


def format_summary(summary: Mapping[str, JsonValue]) -> str:
    """Format a summary as plain text tables (pure).

    Args:
        summary: The output of :func:`build_summary`.

    Returns:
        The text, ending with a newline.
    """
    lines = [
        f"Evidence summary for {summary['case']} (target rule {summary['target_rule']}).",
        "Counts and dispositions read from the saved Batfish answers; no verdict is computed here.",
        "",
    ]
    for snapshot in SNAPSHOTS:
        facts = summary["snapshots"][snapshot]
        lines.append(f"== {snapshot} snapshot")
        lines.append("fileParseStatus:")
        status_rows = [{"File_Name": f, "Status": s} for f, s in facts["fileParseStatus"]]
        lines.append(format_table(status_rows))
        for name, columns in (
            ("parseWarning", ("Filename", "Line", "Text")),
            ("initIssues", ("Type", "Details", "Line_Text")),
            ("undefinedReferences", ("File_Name", "Struct_Type", "Ref_Name")),
        ):
            lines.append(f"{name}:")
            lines.append(
                format_table([dict(zip(columns, row, strict=True)) for row in facts[name]])
            )
        lines.append(f"layer3Edges: {facts['layer3Edges']} directed edges")
        lines.append("reachability:")
        reach_rows = [
            {
                "Rule-Action": key,
                "Rows": value["rows"],
                "Dispositions": ",".join(value["dispositions"]) or "-",
            }
            for key, value in facts["reachability"].items()
        ]
        lines.append(format_table(reach_rows))
        lines.append("")
    lines.append("== differentialReachability (new against old as the reference)")
    diff_rows = [
        {
            "Rule": rule,
            "Changed_flows": value["changed_flows"],
            "Zones_touched": value["zones_touched"],
            "Zones": ",".join(value["zones"]) or "-",
            "New": ",".join(value["new_dispositions"]) or "-",
            "Old": ",".join(value["old_dispositions"]) or "-",
        }
        for rule, value in summary["differentialReachability"].items()
    ]
    lines.append(format_table(diff_rows))
    return "\n".join(lines) + "\n"


def change_diff(inputs: CaseInputs) -> str:
    """Return a unified diff of the old configs against the new ones (pure apart from reads).

    Args:
        inputs: The validated case.

    Returns:
        The diff text (empty if the configs are equal), with LF line endings.
    """
    old = {path.name: path for path in inputs.configs["old"]}
    new = {path.name: path for path in inputs.configs["new"]}
    chunks: list[str] = []
    for name in sorted(old.keys() | new.keys()):
        before = (
            old[name].read_text(encoding="utf-8").splitlines(keepends=True) if name in old else []
        )
        after = (
            new[name].read_text(encoding="utf-8").splitlines(keepends=True) if name in new else []
        )
        chunks.extend(
            difflib.unified_diff(
                before,
                after,
                fromfile=f"old/configs/{name}" if name in old else "/dev/null",
                tofile=f"new/configs/{name}" if name in new else "/dev/null",
            )
        )
    return "".join(line if line.endswith("\n") else line + "\n" for line in chunks)


# ------------------------------------------------------------------ comparison (pure)

VOLATILE_MANIFEST_KEYS = ("run", "versions", "outputs")
"""Manifest keys that change on every run or with the tool versions; ignored when comparing."""


def _without_volatile(path: str, value: JsonValue) -> JsonValue:
    """Drop the volatile fields of one evidence file before a comparison (pure).

    Args:
        path: The evidence path.
        value: The parsed JSON.

    Returns:
        A copy without the run time, versions and output hashes (``manifest.json``) or without
        the question's random ``instanceName`` (answer files).
    """
    if not isinstance(value, dict):
        return value
    copy = json.loads(json.dumps(value))
    if path == "manifest.json":
        for key in VOLATILE_MANIFEST_KEYS:
            copy.pop(key, None)
        return copy
    instance = (
        copy.get("question", {}).get("instance") if isinstance(copy.get("question"), dict) else None
    )
    if isinstance(instance, dict):
        instance.pop("instanceName", None)
    return copy


def _evidence_files(folder: Path) -> dict[str, Path]:
    """List the files of an evidence folder by relative path.

    Args:
        folder: The evidence folder.

    Returns:
        Relative path (``/`` separators) to file.
    """
    return {
        path.relative_to(folder).as_posix(): path
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def compare_evidence(saved: Path, fresh: Path) -> list[str]:
    """Compare two evidence folders, ignoring volatile fields.

    JSON files are compared after :func:`_without_volatile`; other files byte for byte.

    Args:
        saved: The committed evidence folder.
        fresh: A newly generated one.

    Returns:
        One plain-text difference per file; empty when they agree.
    """
    saved_files, fresh_files = _evidence_files(saved), _evidence_files(fresh)
    problems = [
        f"{path}: only in the saved evidence"
        for path in sorted(saved_files.keys() - fresh_files.keys())
    ]
    problems.extend(
        f"{path}: only in the fresh evidence"
        for path in sorted(fresh_files.keys() - saved_files.keys())
    )
    for path in sorted(saved_files.keys() & fresh_files.keys()):
        old_bytes, new_bytes = saved_files[path].read_bytes(), fresh_files[path].read_bytes()
        if path.endswith(".json"):
            same = _without_volatile(path, json.loads(old_bytes)) == _without_volatile(
                path, json.loads(new_bytes)
            )
        else:
            same = old_bytes == new_bytes
        if not same:
            problems.append(f"{path}: differs")
    return problems


# ------------------------------------------------------------------ writing


def _json_text(value: JsonValue) -> str:
    """Serialise JSON with a stable layout: keys in the order given, two-space indent, LF end.

    Args:
        value: The value.

    Returns:
        The text.
    """
    return json.dumps(value, indent=2, ensure_ascii=True) + "\n"


@contextmanager
def _fresh_folder(target: Path) -> Iterator[Path]:
    """Yield a new empty folder next to ``target`` and move it into place when the block succeeds.

    The old ``target`` is removed only after every file was written, so a failed run leaves the
    previous evidence untouched.

    Args:
        target: The final folder (already validated to lie inside the evidence folder).

    Yields:
        The temporary folder to write into.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.tmp-{uuid.uuid4().hex[:12]}"
    staging.mkdir()
    try:
        yield staging
        if target.is_symlink() or target.is_junction():
            raise EvidenceInputError(f"{target}: is a link; refusing to replace it")
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


@dataclass(frozen=True)
class RunRecord:
    """When and with which tools the answers were collected (the volatile part of a manifest).

    Attributes:
        versions: The tool versions and image (see :func:`_versions_record`).
        started_at: When the run started (timezone-aware).
        duration_s: How long collecting the answers took, in seconds.
    """

    versions: Mapping[str, str]
    started_at: dt.datetime
    duration_s: float


@dataclass(frozen=True)
class BatfishService:
    """Where Batfish runs and how the per-run networks are named.

    Attributes:
        host: The Batfish host.
        port: The Batfish port.
        prefix: The per-run network-name prefix (validated before use).
    """

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    prefix: str = NETWORK_PREFIX


def write_evidence(
    out_dir: Path,
    inputs: CaseInputs,
    answers: Mapping[str, JsonValue],
    run: RunRecord,
    repo_root: Path = REPO_ROOT,
) -> dict[str, JsonValue]:
    """Mask the evidence copies and write the whole evidence folder of one case.

    Args:
        out_dir: The case's evidence folder (from :func:`resolve_output_dir`).
        inputs: The validated case.
        answers: The raw answers from :func:`collect_answers` (masked here, never before).
        run: When and with which tools the answers were collected.
        repo_root: The root that input paths are written relative to.

    Returns:
        The manifest that was written.
    """
    masked_total = 0
    files: dict[str, str] = {}
    masked_answers: dict[str, JsonValue] = {}
    for path, answer in answers.items():
        masked, count = mask_answer(answer)
        masked_total += count
        masked_answers[path] = masked
        files[path] = _json_text(masked)
    summary = build_summary(inputs, masked_answers)
    files["summary.json"] = _json_text(summary)
    files["summary.txt"] = format_summary(summary)
    diff, count = mask_text(change_diff(inputs))
    masked_total += count
    files["change.diff"] = diff
    manifest: dict[str, JsonValue] = {
        "format": EVIDENCE_FORMAT,
        "case": {
            "group": inputs.group,
            "name": inputs.name,
            "id": str(inputs.case.id),
            "topology": str(inputs.case.topology),
            "target_rule": str(inputs.case.target_rule),
        },
        "run": {
            "started_at": run.started_at.astimezone(dt.UTC).isoformat(timespec="seconds"),
            "duration_s": round(run.duration_s, 3),
            "tool": "tools/evidence.py",
        },
        "versions": dict(run.versions),
        "batfish_snapshots": {
            snapshot: inputs.snapshot_dir(snapshot)
            .resolve()
            .relative_to(repo_root.resolve())
            .as_posix()
            for snapshot in SNAPSHOTS
        },
        "inputs": [entry.as_json() for entry in file_manifest(case_input_files(inputs), repo_root)],
        "masking": {
            "applied_to": "the evidence copies in this folder only; Batfish was given the input "
            "files listed above, unmasked (threat model C35)",
            "masked_values": masked_total,
            "replacement": MASK,
        },
        "outputs": [
            {"path": path, "sha256": sha256_bytes(text.encode("utf-8"))}
            for path, text in sorted(files.items())
        ],
    }
    with _fresh_folder(out_dir) as staging:
        for path, text in files.items():
            destination = staging / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(text, encoding="utf-8", newline="\n")
        (staging / "manifest.json").write_text(_json_text(manifest), encoding="utf-8", newline="\n")
    return manifest


# ------------------------------------------------------------------ Batfish I/O edge


class BatfishEvidenceBackend:
    """The real :class:`EvidenceBackend`: a pybatfish session already set to a network."""

    def __init__(self, session: Any) -> None:
        """Wrap a pybatfish session.

        Args:
            session: A pybatfish ``Session`` with its network set.
        """
        self._session = session

    def load(self, folder: Path, snapshot: str) -> None:
        """Load a snapshot folder (already validated by :func:`load_case_inputs`).

        Args:
            folder: The folder with ``configs/``.
            snapshot: The snapshot name.
        """
        self._session.init_snapshot(str(folder), name=snapshot, overwrite=True)

    @staticmethod
    def _raw(answer: Any) -> dict[str, JsonValue]:
        """Return the answer pybatfish received as plain JSON (a dict subclass, unchanged).

        Args:
            answer: A pybatfish ``Answer``.

        Returns:
            The same content as plain dicts and lists.
        """
        raw: dict[str, JsonValue] = json.loads(json.dumps(answer))
        return raw

    def table(self, question: str, snapshot: str) -> dict[str, JsonValue]:
        """Ask a parameterless table question.

        Args:
            question: One of :data:`TABLE_QUESTIONS`.
            snapshot: The snapshot name.

        Returns:
            The raw answer.
        """
        return self._raw(getattr(self._session.q, question)().answer(snapshot=snapshot))

    def _headers(self, flow: RuleFlow) -> tuple[Any, Any]:
        """Build the pybatfish constraints of one rule's packets.

        Args:
            flow: The packets.

        Returns:
            ``(PathConstraints, HeaderConstraints)``.
        """
        from pybatfish.datamodel.flow import HeaderConstraints, PathConstraints  # noqa: PLC0415

        headers = HeaderConstraints(
            srcIps=flow.src_ips,
            dstIps=flow.dst_ips,
            applications=list(flow.applications) or None,
        )
        return PathConstraints(startLocation=flow.start), headers

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> dict[str, JsonValue]:
        """Run ``reachability`` for one rule's packets and one action.

        Args:
            snapshot: The snapshot name.
            flow: The packets.
            action: ``SUCCESS`` or ``FAILURE``.

        Returns:
            The raw answer.
        """
        path, headers = self._headers(flow)
        question = self._session.q.reachability(
            pathConstraints=path, headers=headers, actions=action
        )
        return self._raw(question.answer(snapshot=snapshot))

    def differential(self, snapshot: str, reference: str, flow: RuleFlow) -> dict[str, JsonValue]:
        """Run ``differentialReachability`` for one rule's packets (default actions).

        Args:
            snapshot: The changed snapshot.
            reference: The reference snapshot.
            flow: The packets.

        Returns:
            The raw answer.
        """
        path, headers = self._headers(flow)
        question = self._session.q.differentialReachability(pathConstraints=path, headers=headers)
        return self._raw(question.answer(snapshot=snapshot, reference_snapshot=reference))

    def versions(self) -> dict[str, str]:
        """Return the Batfish service, its API and the pybatfish versions.

        Returns:
            ``{"batfish": ..., "batfish_api": ..., "pybatfish": ...}`` as reported.
        """
        import pybatfish  # noqa: PLC0415

        reported = self._session.get_component_versions()
        return {
            "batfish": str(reported.get("Batfish")),
            "batfish_api": str(reported.get("api_version")),
            "pybatfish": str(pybatfish.__version__),
        }


def _versions_record(backend: EvidenceBackend, image: str) -> dict[str, str]:
    """Combine the reported versions with the pinned image.

    Args:
        backend: The backend.
        image: The image from :func:`image_from_compose`.

    Returns:
        The ``versions`` block of the manifest.
    """
    return {
        **backend.versions(),
        "image": image,
        "image_source": "docker-compose.yml (the pinned service image)",
    }


def collect_case(
    backend: EvidenceBackend,
    inputs: CaseInputs,
    out_dir: Path,
    image: str,
    repo_root: Path = REPO_ROOT,
) -> dict[str, JsonValue]:
    """Collect and write the evidence of one case.

    Args:
        backend: The Batfish questions.
        inputs: The validated case.
        out_dir: The case's evidence folder.
        image: The pinned Batfish image.
        repo_root: The root that input paths are written relative to.

    Returns:
        The manifest that was written.
    """
    started_at = dt.datetime.now(dt.UTC)
    clock = time.perf_counter()
    answers = collect_answers(backend, inputs)
    duration = time.perf_counter() - clock
    run = RunRecord(_versions_record(backend, image), started_at, duration)
    return write_evidence(out_dir, inputs, answers, run, repo_root)


def run_cases(
    jobs: Sequence[tuple[CaseInputs, Path]],
    image: str,
    service: BatfishService,
    repo_root: Path = REPO_ROOT,
) -> list[dict[str, JsonValue]]:
    """Open a session and write the evidence of every case, each in its own temporary network.

    Each case gets its own temporary network, so its ``old`` and ``new`` snapshots cannot mix
    with another case's.

    Args:
        jobs: Validated cases with their evidence folders.
        image: The pinned Batfish image.
        service: Where Batfish runs and the network-name prefix (already validated).
        repo_root: The root that input paths are written relative to.

    Returns:
        One manifest per case.

    Raises:
        BatfishServiceError: If Batfish could not be reached or returned an error.
    """
    from pybatfish.client.session import Session  # noqa: PLC0415
    from pybatfish.exception import BatfishException  # noqa: PLC0415

    logging.getLogger("pybatfish").setLevel(logging.WARNING)
    manifests: list[dict[str, JsonValue]] = []
    try:
        session = Session(host=service.host, port=service.port)
        for inputs, out_dir in jobs:
            with temporary_network(session, service.prefix) as network:
                LOGGER.info("%s/%s: network %s", inputs.group, inputs.name, network)
                backend = BatfishEvidenceBackend(session)
                manifests.append(collect_case(backend, inputs, out_dir, image, repo_root))
    except (OSError, BatfishException) as exc:
        # requests' ConnectionError and HTTPError derive from OSError.
        raise BatfishServiceError(
            f"Batfish at {service.host}:{service.port} failed: {exc}"
        ) from exc
    return manifests


def _list_cases(cases_dir: Path, group: str) -> list[str]:
    """Return every case folder name of a group, sorted.

    Args:
        cases_dir: The cases folder.
        group: The validated group name.

    Returns:
        The names of the subfolders that hold a ``case.yaml``.
    """
    group_dir = _child_dir(cases_dir, _checked_name("group", group))
    if not group_dir.is_dir():
        raise EvidenceInputError(f"case group {group} does not exist")
    return sorted(
        path.name
        for path in group_dir.iterdir()
        if path.is_dir() and not path.is_symlink() and (path / "case.yaml").is_file()
    )


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser for :func:`main`.
    """
    parser = argparse.ArgumentParser(
        description="Save the raw Batfish facts of each case's old and new snapshots as evidence."
    )
    parser.add_argument("cases", nargs="*", help="case names (default: every case of the group)")
    parser.add_argument("--group", default=DEFAULT_GROUP, help="case group (default: demo)")
    parser.add_argument("--cases-dir", type=Path, default=CASES_DIR, help="default: cases/")
    parser.add_argument(
        "--evidence-dir", type=Path, default=EVIDENCE_DIR, help="default: evidence/"
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Batfish host (default 127.0.0.1)")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Batfish port (default 9996)"
    )
    parser.add_argument(
        "--network-prefix",
        default=NETWORK_PREFIX,
        help="prefix of the per-run Batfish network; a random suffix is added",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Write the evidence of the chosen cases and return the exit code.

    Exit codes: 0 the evidence of every case was written; 2 an input was rejected (nothing is sent
    to Batfish and nothing is written); 3 Batfish could not be reached or returned an error (the
    evidence written before the error is kept, the case being written is left as it was).

    Args:
        argv: The arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    try:
        if not NETWORK_PREFIX_PATTERN.fullmatch(args.network_prefix):
            raise EvidenceInputError(
                f"network prefix {args.network_prefix!r} must be 1-48 characters of "
                "[A-Za-z0-9_-], starting with a letter or digit"
            )
        names = args.cases or _list_cases(args.cases_dir, args.group)
        jobs = [
            (
                load_case_inputs(args.cases_dir, args.group, name),
                resolve_output_dir(args.evidence_dir, args.group, name),
            )
            for name in names
        ]
        image = image_from_compose(COMPOSE_FILE)
    except EvidenceInputError as exc:
        LOGGER.error("evidence: %s", exc)
        return EXIT_BAD_INPUT

    try:
        manifests = run_cases(
            jobs, image, BatfishService(args.host, args.port, args.network_prefix)
        )
    except BatfishServiceError as exc:
        LOGGER.error("evidence: %s", exc)
        return EXIT_SERVICE_ERROR

    for (inputs, out_dir), manifest in zip(jobs, manifests, strict=True):
        LOGGER.info(
            "%s/%s: wrote %d files to %s (masked values: %s)",
            inputs.group,
            inputs.name,
            len(manifest["outputs"]) + 1,
            out_dir,
            manifest["masking"]["masked_values"],
        )
        LOGGER.info("%s", (out_dir / "summary.txt").read_text(encoding="utf-8"))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
