"""Data formats of ChangeTwin: Pydantic models and safe loaders (PROJECT_SPEC section 4).

Four formats cross the input boundary, and each one has a model here:

- :class:`Inventory` for ``inventory_old.json`` and ``inventory_new.json``,
- :class:`RulesFile` for ``rules.yaml``,
- :class:`CaseSpec` for ``case.yaml``,
- :class:`Result` for ``result.json`` (one file per case per workflow).

Every model is frozen and forbids unknown fields. Cross-field rules (devices exist, interfaces
used once, exactly one of ``dst``/``dst_devices`` and so on) are checked by model validators, so an
object of one of these classes is always valid. The JSON Schemas in ``docs/schemas/`` are exported
from these models by ``tools/export_schemas.py``. JSON Schema cannot express most cross-field rules,
so the Pydantic models are the authority; the schemas are documentation and a contract for tools.

The loaders (:func:`load_inventory`, :func:`load_rules`, :func:`load_case`, :func:`load_result`)
read a file of at most :data:`MAX_FILE_BYTES`, parse JSON with duplicate keys and ``NaN`` rejected,
or YAML **only** through :func:`yaml.safe_load`, and raise :class:`~changetwin.errors.SchemaError`
with a short message naming the file and the field. They raise no other exception for bad content.

Three checks compare files that belong together: :func:`check_rules_against_inventory`,
:func:`check_result_against_rules` and :func:`check_result_against_case`.
:func:`check_result_complete` checks that a ``changetwin`` result has every Phase 2 section, and
:func:`check_result_complete_phase3` every Phase 2 and Phase 3 section.

Phase 2 added to :class:`Result`, for the ``changetwin`` workflow only: ``rules[*].root_cause``
(:class:`RootCause`, ADRs 0006, 0009 and 0012), ``rules[*].dependency_coverage``
(:class:`DependencyCoverage`, ADR 0013 item 8), ``rollback`` (:class:`Rollback`, ADR 0013 item 4),
``unintended_impact`` (:class:`UnintendedImpact`, ADR 0007) and ``lint`` (:class:`LintFinding`,
ADR 0013 item 9). Each may be left out, so results written before Phase 2 still load.

Phase 3 added, again for ``changetwin`` only: ``rules[*].fix_hint`` (:class:`FixHint`, ADR 0012
upgrade 3; only on an UNKNOWN), ``rollout`` (:class:`Rollout`, ADR 0013 item 7) and
``lint_incomplete`` (:class:`LintNotUnderstood`, issue #81). They may be left out too;
:func:`check_result_complete_phase3` requires them. Pilot case ids carry a ``P`` (``T2-RTE-P03``).

Example:
    >>> inv = Inventory.model_validate({
    ...     "topology": "T1",
    ...     "devices": ["edge", "core"],
    ...     "links": [{"a": "edge", "a_if": "GigabitEthernet0/0",
    ...                "b": "core", "b_if": "GigabitEthernet0/0"}],
    ...     "zones": [{"name": "guest", "cidr": "10.1.10.0/24",
    ...                "device": "edge", "interface": "GigabitEthernet0/1"}],
    ... })
    >>> inv.zones[0].cidr.prefixlen
    24
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections.abc import Iterable, Mapping
from enum import StrEnum, auto
from ipaddress import IPv4Address, IPv4Network
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Any, Final, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    Strict,
    StringConstraints,
    ValidationError,
    WithJsonSchema,
    model_serializer,
    model_validator,
)

from changetwin.errors import SchemaError

__all__ = [
    "DATASET_CASE_ID_PATTERN",
    "DEVICE_PATTERN",
    "ID_PATTERN",
    "INTERFACE_PATTERN",
    "MAX_DEPTH",
    "MAX_EXHAUSTIVE_DEVICES",
    "MAX_FILE_BYTES",
    "MAX_FIX_LINES",
    "MAX_HINT_TEXT_CHARS",
    "MAX_IMPACT_FLOWS",
    "MAX_NODES",
    "MAX_PATH_HOPS",
    "MAX_ROLLOUT_SNAPSHOTS",
    "MAX_UNSAFE_STATES",
    "RESULT_VOLATILE_FIELDS",
    "RULE_IDS",
    "ZONE_PATTERN",
    "App",
    "BatfishFacts",
    "BlockCoverage",
    "BlockHint",
    "BlockProblem",
    "BlockRef",
    "CaseSpec",
    "Category",
    "ChangeType",
    "CheckStatus",
    "Checks",
    "ConfigBlockKind",
    "ConfigWarning",
    "DependencyCoverage",
    "DeviceCoverage",
    "DeviceHint",
    "Disposition",
    "Expect",
    "FixAction",
    "FixHint",
    "FixStatus",
    "FixSuggestion",
    "Flow",
    "GateCheck",
    "HintBlock",
    "HintLineStatus",
    "ImpactDirection",
    "ImpactFlow",
    "ImpactGroup",
    "ImpactStatus",
    "Inventory",
    "LineChange",
    "LineHint",
    "Link",
    "LinkCoverage",
    "LinkEndHint",
    "LinkHint",
    "LintCode",
    "LintFinding",
    "LintNotUnderstood",
    "Member",
    "Priority",
    "ResponsibleKind",
    "ResponsibleLine",
    "Result",
    "ResultBody",
    "Rollback",
    "RollbackRule",
    "RollbackStatus",
    "Rollout",
    "RolloutStatus",
    "RootCause",
    "Rule",
    "RuleId",
    "RuleResult",
    "RulesFile",
    "Snapshot",
    "ToolVersions",
    "Topology",
    "TraceHop",
    "UnintendedImpact",
    "UnsafeState",
    "Verdict",
    "Workflow",
    "Zone",
    "check_result_against_case",
    "check_result_against_rules",
    "check_result_complete",
    "check_result_complete_phase3",
    "check_rules_against_inventory",
    "is_valid_identifier",
    "json_schema",
    "load_case",
    "load_inventory",
    "load_result",
    "load_rules",
]

# ---------------------------------------------------------------- limits and patterns

MAX_FILE_BYTES: Final = 1024 * 1024
"""Largest inventory, rules, case or result file a loader reads (1 MiB). Real files are a few KB."""

MAX_NODES: Final = 100_000
"""Most values (mappings, lists and scalars) a loaded document may hold; stops YAML alias bombs."""

MAX_DEPTH: Final = 32
"""Deepest nesting a loaded document may have. The formats need at most 6 levels."""

MAX_ERRORS_SHOWN: Final = 10
"""Most validation problems listed in one :class:`SchemaError` message."""

ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
"""Identifier rule for case ids and path parameters (CLAUDE.md, threat model C13)."""

DATASET_CASE_ID_PATTERN: Final = (
    r"^(T[1-3])-(ACL|RTE|INC-DEV|INC-LNK|INC-CMD|SAFE-UW|SAFE)-P?[0-9]{2}$"
)
"""Dataset case ids (PROJECT_SPEC section 7), e.g. ``T1-ACL-01`` or ``T1-SAFE-UW-02``.

A pilot case carries a ``P`` before its number (``T2-RTE-P03``, Phase 3 decision D1), so the
generated cases of Phase 4 can never reuse a pilot id.
"""

_DATASET_CASE_ID_RE: Final = re.compile(DATASET_CASE_ID_PATTERN)

DEVICE_PATTERN: Final = r"^[a-z0-9][a-z0-9-]{0,62}$"
"""Device names: the lower-case hostname, which is also the config file name without ``.cfg``."""

ZONE_PATTERN: Final = r"^[a-z][a-z0-9_]{0,31}$"
"""Zone names such as ``guest`` or ``payroll``."""

INTERFACE_PATTERN: Final = (
    r"^(GigabitEthernet|FastEthernet|TenGigabitEthernet|Ethernet|Loopback|Serial|Tunnel|Vlan"
    r"|Port-channel)[0-9]+(/[0-9]+){0,2}(\.[0-9]+)?$"
)
"""Interface names written in full (PROJECT_SPEC section 2), e.g. ``GigabitEthernet0/1``."""

_LINE_PATTERN: Final = r"^[^\x00-\x1f\x7f]+$"
"""One line of human-written text: no line breaks and no control characters."""

_CONFIG_TEXT_PATTERN: Final = r"^[^\x00-\x08\x0a-\x1f\x7f]+$"
"""One line of config text as Batfish reports it: like :data:`_LINE_PATTERN` but tabs allowed."""

_HINT_TEXT_PATTERN: Final = r"^[^\x00-\x08\x0a-\x1f\x7f]*$"
"""A config line quoted by a fix hint: like :data:`_CONFIG_TEXT_PATTERN`, but may be empty."""

_WARNING_FILE_PATTERN: Final = r"^configs/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(cfg|txt)$"
_PROTOCOL_PATTERN: Final = r"^[A-Z][A-Z0-9_]{0,31}$"
_STEP_ACTION_PATTERN: Final = r"^[A-Z][A-Z_]{0,63}$"
_FILTER_NAME_PATTERN: Final = r"^[!-~]{1,128}$"
_GIT_COMMIT_PATTERN: Final = r"^[0-9a-f]{7,40}$"
_DIGEST_PATTERN: Final = r"^sha256:[0-9a-f]{64}$"
_VERSION_PATTERN: Final = r"^[0-9]+(\.[0-9]+){1,3}$"

MAX_PATH_HOPS: Final = 64
"""Most hops kept for one path of a failing flow (ADR 0006)."""

MAX_FIX_LINES: Final = 64
"""Most config lines one fix suggestion may hold (ADR 0006)."""

MAX_IMPACT_FLOWS: Final = 50
"""Most example flows listed as unintended impact; the rest are only counted (ADR 0007)."""

MAX_HINT_TEXT_CHARS: Final = 1000
"""Longest config line or block name a fix hint quotes; the same limit as ``ConfigWarning.text``."""

MAX_EXHAUSTIVE_DEVICES: Final = 4
"""Most changed devices for which the rollout search tries every order (ADR 0013 item 7)."""

MAX_UNSAFE_STATES: Final = 64
"""Most unsafe intermediate states a rollout lists; the rest are only counted (ADR 0013 item 7)."""

MAX_ROLLOUT_SNAPSHOTS: Final = 10_000
"""Largest snapshot cap a rollout may record."""

_ID_RE: Final = re.compile(ID_PATTERN)

_JSON_SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"


def is_valid_identifier(value: str) -> bool:
    """Tell whether a string is a valid case id or path parameter.

    Args:
        value: The candidate identifier.

    Returns:
        ``True`` if ``value`` matches :data:`ID_PATTERN` in full (a trailing newline never does).
    """
    return _ID_RE.fullmatch(value) is not None and "\n" not in value


# ---------------------------------------------------------------- enumerations


class Topology(StrEnum):
    """The three lab networks (PROJECT_SPEC section 2)."""

    T1 = "T1"
    T2 = "T2"
    T3 = "T3"


class RuleId(StrEnum):
    """The six rule ids, the same in every network (PROJECT_SPEC section 3)."""

    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"
    R5 = "R5"
    R6 = "R6"


RULE_IDS: Final[tuple[RuleId, ...]] = tuple(RuleId)
"""Every rule id in order; a rules file and a result hold each exactly once."""


class Expect(StrEnum):
    """What a rule requires for its traffic."""

    ALLOW = "ALLOW"
    DENY = "DENY"


class App(StrEnum):
    """Named applications a rule may restrict (Batfish names). ``apps: []`` means all traffic."""

    DNS = "dns"
    HTTP = "http"
    HTTPS = "https"
    SSH = "ssh"


class Category(StrEnum):
    """Case categories (PROJECT_SPEC sections 4 and 7)."""

    ACL_VIOLATION = "acl_violation"
    ROUTE_VIOLATION = "route_violation"
    INCOMPLETE_DEVICE = "incomplete_device"
    INCOMPLETE_LINK = "incomplete_link"
    INCOMPLETE_COMMAND = "incomplete_command"
    SAFE = "safe"
    SAFE_UNRELATED_WARNING = "safe_unrelated_warning"


class ChangeType(StrEnum):
    """What a change touches: ``case.yaml`` uses ACL or ROUTE, a result may say MIXED (ADR 0004)."""

    ACL = "ACL"
    ROUTE = "ROUTE"
    MIXED = "MIXED"


class _NameStrEnum(StrEnum):
    """A string enum whose ``auto()`` value is the member name unchanged (``PASS`` gives "PASS")."""

    @staticmethod
    def _generate_next_value_(name: str, start: int, count: int, last_values: list[str]) -> str:
        return name


class Verdict(_NameStrEnum):
    """The answer for one rule. Values equal the names: ``"PASS"``, ``"FAIL"``, ``"UNKNOWN"``."""

    PASS = auto()
    FAIL = auto()
    UNKNOWN = auto()


class Workflow(StrEnum):
    """The three workflows compared in the evaluation (PROJECT_SPEC section 6)."""

    BATFISH_ONLY = "batfish_only"
    ANY_WARNING = "any_warning"
    CHANGETWIN = "changetwin"


class CheckStatus(StrEnum):
    """Outcome of one coverage-gate check (C1 to C3): ``"pass"``, ``"fail"`` or ``"skipped"``."""

    # StrEnum's auto() gives the lower-case member name.
    PASS = auto()
    FAIL = auto()
    SKIPPED = auto()


class Disposition(StrEnum):
    """Batfish flow dispositions (pybatfish "Disposition Specifier": Success and Failure groups)."""

    ACCEPTED = "ACCEPTED"
    DELIVERED_TO_SUBNET = "DELIVERED_TO_SUBNET"
    EXITS_NETWORK = "EXITS_NETWORK"
    DENIED_IN = "DENIED_IN"
    DENIED_OUT = "DENIED_OUT"
    NO_ROUTE = "NO_ROUTE"
    NULL_ROUTED = "NULL_ROUTED"
    NEIGHBOR_UNREACHABLE = "NEIGHBOR_UNREACHABLE"
    LOOP = "LOOP"
    INSUFFICIENT_INFO = "INSUFFICIENT_INFO"


class Snapshot(StrEnum):
    """Which snapshot a warning came from."""

    OLD = "old"
    NEW = "new"


class Priority(StrEnum):
    """Ranking output for a confirmed FAIL (M4). Not the rule's own priority."""

    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class Member(StrEnum):
    """Team members who may confirm an expected verdict (CLAUDE.md, "Human-only work")."""

    OWAIS = "Owais"
    HASAN = "Hasan"
    JAHANZAIB = "Jahanzaib"
    HUZAIFA = "Huzaifa"


class ResponsibleKind(StrEnum):
    """What kind of config line decides a failing flow's new outcome (ADR 0006)."""

    ACL_LINE = "ACL_LINE"
    ROUTE = "ROUTE"


class LineChange(StrEnum):
    """How the responsible line differs between the old and new config (ADR 0006)."""

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"
    UNCHANGED = "unchanged"


class FixAction(StrEnum):
    """The fixed set of edits a fix suggestion may propose (ADR 0006). Advice only."""

    REMOVE_LINE = "remove_line"
    RESTORE_LINE = "restore_line"
    RESTORE_ROUTE = "restore_route"
    MOVE_LINE = "move_line"


class FixStatus(StrEnum):
    """Whether Batfish confirmed a fix on a patched copy (ADR 0006)."""

    VERIFIED = "verified"
    NOT_VERIFIED = "not_verified"


class ImpactDirection(StrEnum):
    """How a flow outside the rule checks changed between old and new (ADR 0007)."""

    NEWLY_ALLOWED = "newly_allowed"
    NEWLY_BLOCKED = "newly_blocked"


class ImpactStatus(StrEnum):
    """How complete the unintended-impact list is (ADR 0007)."""

    COMPLETE = "complete"
    CAPPED = "capped"
    TIMED_OUT = "timed_out"
    INCOMPLETE_INPUT = "incomplete_input"
    ERROR = "error"


class RollbackStatus(StrEnum):
    """Summary of the rollback check over the six rules (ADR 0013 item 4)."""

    RESTORES_ALL = "restores_all"
    BREAKS_RULES = "breaks_rules"
    UNKNOWN = "unknown"


class GateCheck(StrEnum):
    """The coverage-gate check a fix hint answers: ``C1`` device, ``C2`` link, ``C3`` warning."""

    C1 = "C1"
    C2 = "C2"
    C3 = "C3"


class ConfigBlockKind(StrEnum):
    """What a config block configures; the values of M1's ``ios_blocks.BlockKind``."""

    ACL = "acl"
    ROUTING = "routing"
    INTERFACE = "interface"
    BANNER = "banner"
    OTHER = "other"


class HintLineStatus(StrEnum):
    """Whether the line a warning names was found in the parsed configs (M1 ``LineStatus``)."""

    FOUND = "found"
    NO_LINE = "no_line"
    FILE_NOT_READ = "file_not_read"
    OUTSIDE_FILE = "outside_file"


class BlockProblem(StrEnum):
    """Why a dependency block failed C3 without a warning on one of its lines."""

    NOT_DEFINED = "not_defined"
    """An ACL is applied to an interface but not defined."""
    NOT_FOUND = "not_found"
    """The dependency block is not in the device's config."""


class RolloutStatus(StrEnum):
    """Outcome of the safe rollout order search (ADR 0013 item 7). A closed set.

    Only ``safe_order_found`` names a safe order; every other status means "no order is known to be
    safe" and is never shown as safe.
    """

    SAFE_ORDER_FOUND = "safe_order_found"
    """An order was found whose every intermediate state has no FAIL and no UNKNOWN."""
    NO_SAFE_ORDER_FOUND = "no_safe_order_found"
    """The search ended without a safe order (a proof only when ``exhaustive`` is true)."""
    NOT_APPLICABLE = "not_applicable"
    """The change touches at most one device, so there are no intermediate states."""
    NOT_CHECKED = "not_checked"
    """The rollout check was turned off for this run."""
    CAPPED = "capped"
    """The search stopped at the snapshot cap."""
    TIMED_OUT = "timed_out"
    """The search stopped at the time limit."""
    INCOMPLETE_INPUT = "incomplete_input"
    """A gate check failed on the forward change, so intermediate states cannot be judged."""
    ERROR = "error"
    """The search failed; the reason says why."""


class LintCode(StrEnum):
    """Advisory ACL lint codes (ADR 0013 item 9). A finding never changes a verdict."""

    PERMIT_IP_ANY_ANY = "PERMIT_IP_ANY_ANY"
    DENY_REMOVED_ABOVE_PERMIT = "DENY_REMOVED_ABOVE_PERMIT"
    SHADOWED_LINE = "SHADOWED_LINE"
    SHADOWING_LINE = "SHADOWING_LINE"
    DENY_WITHOUT_LOG = "DENY_WITHOUT_LOG"


_CATEGORY_CODE: Final[dict[Category, str]] = {
    Category.ACL_VIOLATION: "ACL",
    Category.ROUTE_VIOLATION: "RTE",
    Category.INCOMPLETE_DEVICE: "INC-DEV",
    Category.INCOMPLETE_LINK: "INC-LNK",
    Category.INCOMPLETE_COMMAND: "INC-CMD",
    Category.SAFE: "SAFE",
    Category.SAFE_UNRELATED_WARNING: "SAFE-UW",
}

_CATEGORY_EXPECTED: Final[dict[Category, Verdict]] = {
    Category.ACL_VIOLATION: Verdict.FAIL,
    Category.ROUTE_VIOLATION: Verdict.FAIL,
    Category.INCOMPLETE_DEVICE: Verdict.UNKNOWN,
    Category.INCOMPLETE_LINK: Verdict.UNKNOWN,
    Category.INCOMPLETE_COMMAND: Verdict.UNKNOWN,
    Category.SAFE: Verdict.PASS,
    Category.SAFE_UNRELATED_WARNING: Verdict.PASS,
}

_CATEGORY_CHANGE_TYPE: Final[dict[Category, ChangeType]] = {
    Category.ACL_VIOLATION: ChangeType.ACL,
    Category.ROUTE_VIOLATION: ChangeType.ROUTE,
}

# ---------------------------------------------------------------- constrained types


Identifier = Annotated[str, Strict(), StringConstraints(pattern=ID_PATTERN)]
DeviceName = Annotated[str, Strict(), StringConstraints(pattern=DEVICE_PATTERN)]
ZoneName = Annotated[str, Strict(), StringConstraints(pattern=ZONE_PATTERN)]
InterfaceName = Annotated[
    str, Strict(), StringConstraints(pattern=INTERFACE_PATTERN, max_length=64)
]
Name = Annotated[str, Strict(), StringConstraints(pattern=_LINE_PATTERN, max_length=80)]
Description = Annotated[str, Strict(), StringConstraints(pattern=_LINE_PATTERN, max_length=300)]
Reason = Annotated[str, Strict(), StringConstraints(pattern=_LINE_PATTERN, max_length=500)]
ConfigText = Annotated[
    str, Strict(), StringConstraints(pattern=_CONFIG_TEXT_PATTERN, max_length=1000)
]
BlockName = Annotated[
    str, Strict(), StringConstraints(pattern=_CONFIG_TEXT_PATTERN, max_length=300)
]
WarningFile = Annotated[str, Strict(), StringConstraints(pattern=_WARNING_FILE_PATTERN)]
GitCommit = Annotated[str, Strict(), StringConstraints(pattern=_GIT_COMMIT_PATTERN)]
ImageDigest = Annotated[str, Strict(), StringConstraints(pattern=_DIGEST_PATTERN)]
Version = Annotated[str, Strict(), StringConstraints(pattern=_VERSION_PATTERN, max_length=32)]
RulePriority = Annotated[int, Strict(), Field(ge=1, le=3)]
Count = Annotated[int, Strict(), Field(ge=0, le=10_000_000)]
LineNumber = Annotated[int, Strict(), Field(ge=1, le=10_000_000)]
StrictBoolean = Annotated[bool, Strict()]
Protocol = Annotated[str, Strict(), StringConstraints(pattern=_PROTOCOL_PATTERN)]
Port = Annotated[int, Strict(), Field(ge=0, le=65535)]
Location = Annotated[str, Strict(), StringConstraints(pattern=_LINE_PATTERN, max_length=200)]
StepAction = Annotated[str, Strict(), StringConstraints(pattern=_STEP_ACTION_PATTERN)]
FilterName = Annotated[str, Strict(), StringConstraints(pattern=_FILTER_NAME_PATTERN)]
Ratio = Annotated[float, Strict(), Field(ge=0, le=1, allow_inf_nan=False)]
HintText = Annotated[
    str,
    Strict(),
    StringConstraints(pattern=_HINT_TEXT_PATTERN, max_length=MAX_HINT_TEXT_CHARS),
]
SnapshotCap = Annotated[int, Strict(), Field(ge=1, le=MAX_ROLLOUT_SNAPSHOTS)]


def _string_or_datetime(value: object) -> object:
    """Accept only an ISO 8601 string or a datetime, never a number (Unix time)."""
    if isinstance(value, str | dt.datetime):
        return value
    msg = "must be an ISO 8601 date-time string"
    raise ValueError(msg)


def _require_utc(value: dt.datetime) -> dt.datetime:
    """Reject a time that is not in UTC."""
    if value.utcoffset() != dt.timedelta(0):
        msg = "must be in UTC (end with Z or +00:00)"
        raise ValueError(msg)
    return value


UtcDatetime = Annotated[
    dt.datetime,
    BeforeValidator(_string_or_datetime),
    AfterValidator(_require_utc),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]


# ---------------------------------------------------------------- helpers


def _duplicates[T](items: Iterable[T]) -> list[T]:
    """Return the items that occur more than once, in first-seen order."""
    seen: set[T] = set()
    repeated: list[T] = []
    for item in items:
        if item in seen and item not in repeated:
            repeated.append(item)
        seen.add(item)
    return repeated


def _strictly_increasing(keys: list[Any]) -> bool:
    """Tell whether every key is smaller than the next one (sorted, and no repeats)."""
    return all(first < second for first, second in pairwise(keys))


def _join(items: Iterable[object]) -> str:
    return ", ".join(str(item) for item in items)


def _raise_if(problems: list[str]) -> None:
    """Raise one ValueError listing every problem, if there is any."""
    if problems:
        raise ValueError("; ".join(problems))


class _Model(BaseModel):
    """Base for every format model: frozen, unknown fields rejected, defaults validated."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_default=True,
        regex_engine="rust-regex",
    )


# ---------------------------------------------------------------- inventory


class Link(_Model):
    """A point-to-point link between two device interfaces.

    Attributes:
        a: Device at one end.
        a_if: Its interface, written in full.
        b: Device at the other end; must differ from ``a``.
        b_if: Its interface, written in full.
    """

    a: DeviceName
    a_if: InterfaceName
    b: DeviceName
    b_if: InterfaceName

    @model_validator(mode="after")
    def _distinct_ends(self) -> Link:
        if self.a == self.b:
            msg = f"link from '{self.a}' to itself is not allowed"
            raise ValueError(msg)
        return self

    def sort_key(self) -> tuple[str, str, str, str]:
        """Return the key results use to sort links.

        Returns:
            ``(a, a_if, b, b_if)``.
        """
        return (self.a, self.a_if, self.b, self.b_if)


class Zone(_Model):
    """A named subnet attached to one device interface.

    Attributes:
        name: Zone name, unique in the inventory.
        cidr: The subnet, with host bits zero (``10.1.10.0/24``, not ``10.1.10.1/24``).
        device: The device the subnet is attached to.
        interface: The interface on that device.
    """

    name: ZoneName
    cidr: IPv4Network
    device: DeviceName
    interface: InterfaceName


class Inventory(_Model):
    """The engineer's description of a network (``inventory_old.json`` / ``inventory_new.json``).

    In incomplete-input cases the inventory still lists a device whose file is missing, because the
    engineer knows it exists.

    Attributes:
        topology: Which lab network this is.
        devices: Device names, each once.
        links: Expected links.
        zones: Named subnets.
    """

    topology: Topology
    devices: tuple[DeviceName, ...] = Field(min_length=1, max_length=64)
    links: tuple[Link, ...] = Field(max_length=256)
    zones: tuple[Zone, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _consistent(self) -> Inventory:
        problems: list[str] = []
        repeated = _duplicates(self.devices)
        if repeated:
            problems.append(f"device listed more than once: {_join(repeated)}")
        known = set(self.devices)
        for index, link in enumerate(self.links):
            for end in (link.a, link.b):
                if end not in known:
                    problems.append(f"links[{index}]: device '{end}' is not in devices")
        for index, zone in enumerate(self.zones):
            if zone.device not in known:
                problems.append(
                    f"zones[{index}] '{zone.name}': device '{zone.device}' is not in devices"
                )
        ports = [(link.a, link.a_if) for link in self.links]
        ports += [(link.b, link.b_if) for link in self.links]
        ports += [(zone.device, zone.interface) for zone in self.zones]
        for device, interface in _duplicates(ports):
            problems.append(f"interface {device} {interface} is used more than once")
        repeated_zones = _duplicates(zone.name for zone in self.zones)
        if repeated_zones:
            problems.append(f"zone name used more than once: {_join(repeated_zones)}")
        for i, first in enumerate(self.zones):
            for second in self.zones[i + 1 :]:
                if first.cidr.overlaps(second.cidr):
                    problems.append(
                        f"zones '{first.name}' ({first.cidr}) and '{second.name}' "
                        f"({second.cidr}) overlap"
                    )
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- rules

_DST_DEVICES_TYPE = Annotated[tuple[DeviceName, ...], Field(min_length=1, max_length=64)]
_OPTIONAL_KEYS: Final = ("dst", "dst_devices")


class Rule(_Model):
    """One named rule from ``rules.yaml``.

    Exactly one of ``dst`` (a zone) or ``dst_devices`` is given; the other key is left out (an
    explicit ``null`` is rejected). ``apps: []`` means all traffic.

    Attributes:
        id: Rule id, R1 to R6.
        name: Short human name.
        src: Source zone.
        dst: Destination zone, or ``None`` when ``dst_devices`` is used.
        dst_devices: Destination devices, or ``None`` when ``dst`` is used.
        dst_ips: Destination addresses. A subnet such as ``10.1.20.0/24`` is allowed with ``dst``;
            with ``dst_devices`` each entry is one address, in the same order as the devices.
        apps: Applications; empty means all traffic.
        expect: ALLOW or DENY.
        priority: The rule's priority, 1 (low) to 3 (high).
        protected: Whether the rule protects a sensitive service.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {"required": ["dst"], "not": {"required": ["dst_devices"]}},
                {"required": ["dst_devices"], "not": {"required": ["dst"]}},
            ]
        }
    )

    id: RuleId
    name: Name
    src: ZoneName
    dst: Annotated[ZoneName | None, WithJsonSchema({"type": "string", "pattern": ZONE_PATTERN})] = (
        None
    )
    dst_devices: Annotated[
        _DST_DEVICES_TYPE | None,
        WithJsonSchema(
            {
                "type": "array",
                "items": {"type": "string", "pattern": DEVICE_PATTERN},
                "minItems": 1,
                "maxItems": 64,
            }
        ),
    ] = None
    dst_ips: tuple[IPv4Address | IPv4Network, ...] = Field(min_length=1, max_length=64)
    apps: tuple[App, ...] = Field(max_length=len(App))
    expect: Expect
    priority: RulePriority
    protected: StrictBoolean

    @model_validator(mode="before")
    @classmethod
    def _no_explicit_null(cls, data: object) -> object:
        if isinstance(data, Mapping):
            for key in _OPTIONAL_KEYS:
                if key in data and data[key] is None:
                    msg = f"'{key}' must be left out, not null"
                    raise ValueError(msg)
        return data

    @model_validator(mode="after")
    def _consistent(self) -> Rule:
        problems: list[str] = []
        if (self.dst is None) == (self.dst_devices is None):
            problems.append("exactly one of 'dst' or 'dst_devices' is required")
        if self.dst is not None and self.dst == self.src:
            problems.append(f"src and dst are the same zone '{self.src}'")
        if _duplicates(self.dst_ips):
            problems.append(f"dst_ips repeated: {_join(_duplicates(self.dst_ips))}")
        if _duplicates(self.apps):
            problems.append(f"apps repeated: {_join(_duplicates(self.apps))}")
        if self.dst_devices is not None:
            if _duplicates(self.dst_devices):
                problems.append(f"dst_devices repeated: {_join(_duplicates(self.dst_devices))}")
            if len(self.dst_ips) != len(self.dst_devices):
                problems.append("dst_ips must hold one address per entry in dst_devices")
            if any(isinstance(ip, IPv4Network) for ip in self.dst_ips):
                problems.append("with dst_devices, every dst_ips entry must be a single address")
        _raise_if(problems)
        return self

    @model_serializer(mode="wrap")
    def _leave_out_absent(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for key in _OPTIONAL_KEYS:
            if data.get(key) is None:
                data.pop(key, None)
        return data


class RulesFile(_Model):
    """The rules of one network (``rules.yaml``): all six rules, each once.

    Attributes:
        topology: Which lab network the rules belong to.
        rules: The six rules R1 to R6, in any order.
    """

    topology: Topology
    rules: tuple[Rule, ...] = Field(min_length=len(RULE_IDS), max_length=len(RULE_IDS))

    @model_validator(mode="after")
    def _all_six(self) -> RulesFile:
        ids = [rule.id for rule in self.rules]
        problems: list[str] = []
        if _duplicates(ids):
            problems.append(f"rule id used more than once: {_join(_duplicates(ids))}")
        missing = [rule_id for rule_id in RULE_IDS if rule_id not in ids]
        if missing:
            problems.append(f"missing rules: {_join(missing)}")
        _raise_if(problems)
        return self

    def by_id(self, rule_id: RuleId) -> Rule:
        """Return the rule with the given id.

        Args:
            rule_id: One of R1 to R6.

        Returns:
            The matching rule (it always exists after validation).
        """
        return next(rule for rule in self.rules if rule.id == rule_id)


# ---------------------------------------------------------------- case


class CaseSpec(_Model):
    """One dataset case (``case.yaml``).

    ``expected`` is written before the case is run. ``expected_confirmed_by`` must be present:
    ``null`` for a draft, or the name of the member who confirmed the expected verdict (CLAUDE.md).

    Attributes:
        id: Case id such as ``T1-INC-DEV-01`` (or ``T1-INC-DEV-P01`` for a pilot case); its prefix
            must match ``topology`` and ``category``.
        topology: Which lab network.
        category: One of the seven categories.
        change_type: ACL or ROUTE.
        target_rule: The rule the change is aimed at.
        expected: Expected verdict; fixed by the category.
        description: One line describing the change.
        expected_confirmed_by: Member who confirmed ``expected``, or ``None`` for a draft.
    """

    id: Annotated[str, Strict(), StringConstraints(pattern=DATASET_CASE_ID_PATTERN)]
    topology: Topology
    category: Category
    change_type: Literal[ChangeType.ACL, ChangeType.ROUTE]
    target_rule: RuleId
    expected: Verdict
    description: Description
    expected_confirmed_by: Member | None

    @model_validator(mode="after")
    def _consistent(self) -> CaseSpec:
        problems: list[str] = []
        # The field pattern guarantees the shape "Tn-<code>-NN" or "Tn-<code>-PNN".
        match = _DATASET_CASE_ID_RE.fullmatch(self.id)
        if match is None:  # pragma: no cover - the field pattern already matched
            msg = f"id '{self.id}' is not a dataset case id"
            raise ValueError(msg)
        id_topology, id_code = match.group(1), match.group(2)
        if id_topology != self.topology:
            problems.append(f"id '{self.id}' does not start with topology {self.topology}")
        if id_code != _CATEGORY_CODE[self.category]:
            problems.append(
                f"id '{self.id}' needs the code {_CATEGORY_CODE[self.category]} "
                f"for category {self.category}"
            )
        required_type = _CATEGORY_CHANGE_TYPE.get(self.category)
        if required_type is not None and self.change_type != required_type:
            problems.append(f"category {self.category} needs change_type {required_type}")
        if self.expected != _CATEGORY_EXPECTED[self.category]:
            problems.append(
                f"category {self.category} needs expected {_CATEGORY_EXPECTED[self.category]}"
            )
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- result


class Checks(_Model):
    """Outcome of the coverage-gate checks for one rule.

    Attributes:
        C1: Device check.
        C2: Link check.
        C3: Warning check.
    """

    C1: CheckStatus
    C2: CheckStatus
    C3: CheckStatus

    def statuses(self) -> tuple[CheckStatus, CheckStatus, CheckStatus]:
        """Return the three statuses in order.

        Returns:
            ``(C1, C2, C3)``.
        """
        return (self.C1, self.C2, self.C3)


class ConfigWarning(_Model):
    """One ``parseWarning``, ``initIssues`` or ``undefinedReferences`` entry, mapped to a block.

    Attributes:
        snapshot: The snapshot the warning came from.
        file: Config path inside the snapshot, e.g. ``configs/core.cfg``.
        line: 1-based line number, or ``None`` if Batfish gave none.
        text: The config text or detail Batfish reported (untrusted, plain text only).
        block: The config block the line belongs to, or ``None`` if it could not be mapped.
        device: The device, or ``None`` if unknown.
    """

    snapshot: Snapshot
    file: WarningFile
    line: LineNumber | None
    text: ConfigText
    block: BlockName | None
    device: DeviceName | None

    def sort_key(self) -> tuple[str, str, int, str, str, str]:
        """Return the key results use to sort warnings; it orders every field, so ties are equal.

        Returns:
            ``(snapshot, file, line or 0, text, block or "", device or "")``.
        """
        return (
            self.snapshot,
            self.file,
            self.line or 0,
            self.text,
            self.block or "",
            self.device or "",
        )


class BatfishFacts(_Model):
    """Batfish facts for one rule.

    Attributes:
        old_ok: Whether the rule's traffic got through in the old snapshot.
        new_ok: The same for the new snapshot.
        dispositions: Every trace disposition seen, sorted, each once.
        diff_flows: Flows changed between old and new (``differentialReachability``).
        diff_zones: Zones those flows touch.
        trace_hops: Largest ``len(trace.hops)`` over every new-snapshot trace (batfish_notes.md).
    """

    old_ok: StrictBoolean
    new_ok: StrictBoolean
    dispositions: tuple[Disposition, ...] = Field(max_length=len(Disposition))
    diff_flows: Count
    diff_zones: Count
    trace_hops: Count

    @model_validator(mode="after")
    def _sorted_dispositions(self) -> BatfishFacts:
        if not _strictly_increasing(list(self.dispositions)):
            msg = "dispositions must be sorted and listed once each"
            raise ValueError(msg)
        return self


def _batfish_verdict(expect: Expect, old_ok: bool, new_ok: bool) -> Verdict:
    """The Batfish verdict of PROJECT_SPEC section 6, used here only as a consistency check."""
    if expect == Expect.DENY:
        return Verdict.FAIL if new_ok and not old_ok else Verdict.PASS
    return Verdict.FAIL if old_ok and not new_ok else Verdict.PASS


# ---------------------------------------------------------------- root cause (ADRs 0006, 0012)


class Flow(_Model):
    """One concrete packet: the failing flow of a rule, or a flow in the impact list.

    Attributes:
        src_ip: Source address.
        dst_ip: Destination address.
        protocol: IP protocol as Batfish names it, e.g. ``TCP``, ``UDP`` or ``ICMP``.
        dst_port: Destination port, or ``None`` when the protocol has none.
        start_location: Where Batfish started the flow, e.g. ``@enter(edge[GigabitEthernet0/1])``.
    """

    src_ip: IPv4Address
    dst_ip: IPv4Address
    protocol: Protocol
    dst_port: Port | None
    start_location: Location

    def sort_key(self) -> tuple[int, int, str, int, str]:
        """Return the fixed sort order of ADR 0006 (source, destination, protocol, port).

        Returns:
            ``(src_ip, dst_ip, protocol, dst_port or -1, start_location)``, addresses as integers.
        """
        port = -1 if self.dst_port is None else self.dst_port
        return (int(self.src_ip), int(self.dst_ip), self.protocol, port, self.start_location)


class TraceHop(_Model):
    """One device on a flow's path, from a Batfish trace (ADRs 0006 and 0009).

    Attributes:
        device: The device (Batfish node name).
        in_interface: Interface the flow entered on, or ``None`` (for example, it started here).
        out_interface: Interface the flow left by, or ``None`` (dropped or delivered here).
        action: The deciding Batfish step type on this hop, e.g. ``FORWARDED`` or ``DENIED``.
        filter: Name of the ACL that acted on the flow at this hop, or ``None``.
    """

    device: DeviceName
    in_interface: InterfaceName | None
    out_interface: InterfaceName | None
    action: StepAction
    filter: FilterName | None


class ResponsibleLine(_Model):
    """The config line that decides a failing flow's new outcome, mapped to both files (ADR 0006).

    Attributes:
        kind: An ACL line or a route.
        change: How the line differs between the old and new config.
        device: The device the line is on.
        file: Config path inside the snapshot, e.g. ``configs/edge.cfg``.
        block: The config block that holds the line.
        old_line: 1-based line number in the old file, or ``None`` if the line is not there.
        new_line: 1-based line number in the new file, or ``None`` if the line is not there.
        text: The line (untrusted, plain text only; masked in report copies only).
    """

    kind: ResponsibleKind
    change: LineChange
    device: DeviceName
    file: WarningFile
    block: BlockName
    old_line: LineNumber | None
    new_line: LineNumber | None
    text: ConfigText

    @model_validator(mode="after")
    def _lines_match_change(self) -> ResponsibleLine:
        needs_old = self.change != LineChange.ADDED
        needs_new = self.change != LineChange.REMOVED
        problems: list[str] = []
        if needs_old != (self.old_line is not None):
            problems.append(
                f"a line that is {self.change} needs old_line {_set_or_null(needs_old)}"
            )
        if needs_new != (self.new_line is not None):
            problems.append(
                f"a line that is {self.change} needs new_line {_set_or_null(needs_new)}"
            )
        _raise_if(problems)
        return self


def _set_or_null(required: bool) -> str:
    return "set" if required else "null"


class FixSuggestion(_Model):
    """The smallest edit that would restore the rule: advice only, never applied (ADR 0006).

    Attributes:
        action: One of the fixed edit actions.
        device: The device to edit.
        file: Config path inside the snapshot.
        block: The config block to edit.
        lines: The config lines the action works on (untrusted, plain text only).
        status: ``verified`` only if Batfish confirmed the fix on a patched copy.
        status_reason: Why the fix is not verified (required then), or a note, or ``None``.
    """

    action: FixAction
    device: DeviceName
    file: WarningFile
    block: BlockName
    lines: tuple[ConfigText, ...] = Field(min_length=1, max_length=MAX_FIX_LINES)
    status: FixStatus
    status_reason: Reason | None

    @model_validator(mode="after")
    def _reason_when_not_verified(self) -> FixSuggestion:
        if self.status == FixStatus.NOT_VERIFIED and self.status_reason is None:
            msg = "a fix that is not_verified needs a status_reason"
            raise ValueError(msg)
        return self


class RootCause(_Model):
    """Why a ``changetwin`` FAIL happened: the flow, its paths, the line and the fix (ADR 0006).

    Exactly one of ``responsible`` and ``not_found_reason`` is set: the tool never guesses a line
    (ADR 0012). A fix is proposed only for a found line, on the same device and file.

    Attributes:
        flow: The failing flow (the first in the fixed sort order when several fail).
        old_path: Its hops in the old snapshot.
        new_path: Its hops in the new snapshot.
        old_disposition: Its Batfish disposition in the old snapshot.
        new_disposition: Its Batfish disposition in the new snapshot.
        responsible: The responsible config line, or ``None`` if none was found.
        not_found_reason: Why no line was found, or ``None`` if one was.
        fix: The proposed fix, or ``None``.
    """

    flow: Flow
    old_path: tuple[TraceHop, ...] = Field(min_length=1, max_length=MAX_PATH_HOPS)
    new_path: tuple[TraceHop, ...] = Field(min_length=1, max_length=MAX_PATH_HOPS)
    old_disposition: Disposition
    new_disposition: Disposition
    responsible: ResponsibleLine | None
    not_found_reason: Reason | None
    fix: FixSuggestion | None

    @model_validator(mode="after")
    def _consistent(self) -> RootCause:
        problems: list[str] = []
        if (self.responsible is None) == (self.not_found_reason is None):
            problems.append("exactly one of 'responsible' or 'not_found_reason' is required")
        if self.fix is not None:
            if self.responsible is None:
                problems.append("a fix needs a responsible line")
            elif (self.fix.device, self.fix.file) != (
                self.responsible.device,
                self.responsible.file,
            ):
                problems.append("a fix must edit the device and file of the responsible line")
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- dependency coverage (ADR 0013)


class DeviceCoverage(_Model):
    """Dependency devices with a usable file (C1).

    Attributes:
        ok: Devices present.
        total: Devices in the rule's dependency set.
        missing: The devices not present, sorted.
    """

    ok: Count
    total: Count
    missing: tuple[DeviceName, ...] = Field(max_length=64)

    @model_validator(mode="after")
    def _consistent(self) -> DeviceCoverage:
        _raise_if(_coverage_problems(self.ok, self.total, list(self.missing), "missing"))
        return self


class LinkCoverage(_Model):
    """Dependency links found in ``layer3Edges`` (C2).

    Attributes:
        ok: Links present.
        total: Links in the rule's dependency set.
        missing: The links not present, sorted.
    """

    ok: Count
    total: Count
    missing: tuple[Link, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def _consistent(self) -> LinkCoverage:
        keys = [link.sort_key() for link in self.missing]
        _raise_if(_coverage_problems(self.ok, self.total, keys, "missing"))
        return self


class BlockRef(_Model):
    """One config block of one device.

    Attributes:
        device: The device.
        block: The block's first line, as M1's block parser names it.
    """

    device: DeviceName
    block: BlockName


class BlockCoverage(_Model):
    """Dependency config blocks with no related warning (C3).

    Attributes:
        ok: Blocks understood.
        total: Blocks in the rule's dependency set.
        not_understood: The blocks with a related warning, sorted by device then block.
    """

    ok: Count
    total: Count
    not_understood: tuple[BlockRef, ...] = Field(max_length=1000)

    @model_validator(mode="after")
    def _consistent(self) -> BlockCoverage:
        keys = [(ref.device, ref.block) for ref in self.not_understood]
        _raise_if(_coverage_problems(self.ok, self.total, keys, "not_understood"))
        return self


def _coverage_problems(ok: int, total: int, keys: list[Any], field: str) -> list[str]:
    """Check one coverage kind: ``ok <= total``, one listed item per gap, sorted and unique."""
    problems: list[str] = []
    if ok > total:
        problems.append(f"ok ({ok}) is larger than total ({total})")
    elif len(keys) != total - ok:
        problems.append(f"{field} must list exactly total - ok = {total - ok} items")
    if not _strictly_increasing(keys):
        problems.append(f"{field} must be sorted and listed once each")
    return problems


class DependencyCoverage(_Model):
    """How much of a rule's dependency set is present and understood (ADR 0013 item 8).

    Evidence only: it never changes a verdict. ``ratio`` is all ``ok`` divided by all ``total``,
    rounded to four places. It is not the ML feature ``coverage_ratio``.

    Attributes:
        devices: Device coverage (C1).
        links: Link coverage (C2).
        blocks: Block coverage (C3).
        ratio: Overall share present and understood, 0 to 1.
    """

    devices: DeviceCoverage
    links: LinkCoverage
    blocks: BlockCoverage
    ratio: Ratio

    @model_validator(mode="after")
    def _ratio_matches(self) -> DependencyCoverage:
        ok = self.devices.ok + self.links.ok + self.blocks.ok
        total = self.devices.total + self.links.total + self.blocks.total
        if total == 0:
            msg = "a dependency set holds at least one item (the source device)"
            raise ValueError(msg)
        expected = round(ok / total, 4)
        if self.ratio != expected:
            msg = f"ratio must be {ok}/{total} rounded to four places ({expected})"
            raise ValueError(msg)
        return self


# ---------------------------------------------------------------- unintended impact (ADR 0007)


class ImpactFlow(_Model):
    """One changed flow found by the bounded ``differentialReachability`` query.

    Attributes:
        flow: The flow.
        src_zone: Its source zone, or ``None``.
        dst_zone: Its destination zone, or ``None`` (e.g. a router loopback).
        direction: ``newly_allowed`` or ``newly_blocked``.
        old_dispositions: Its dispositions in the old snapshot, sorted, each once.
        new_dispositions: Its dispositions in the new snapshot, sorted, each once.
        covered_by: The rule whose traffic it is, or ``None`` for a side effect.
    """

    flow: Flow
    src_zone: ZoneName | None
    dst_zone: ZoneName | None
    direction: ImpactDirection
    old_dispositions: tuple[Disposition, ...] = Field(min_length=1, max_length=len(Disposition))
    new_dispositions: tuple[Disposition, ...] = Field(min_length=1, max_length=len(Disposition))
    covered_by: RuleId | None

    @model_validator(mode="after")
    def _sorted_dispositions(self) -> ImpactFlow:
        problems = [
            f"{field} must be sorted and listed once each"
            for field, values in (
                ("old_dispositions", self.old_dispositions),
                ("new_dispositions", self.new_dispositions),
            )
            if not _strictly_increasing(list(values))
        ]
        _raise_if(problems)
        return self

    def group_key(self) -> tuple[str, str, str]:
        """Return the summary group this flow belongs to.

        Returns:
            ``(src_zone or "", dst_zone or "", direction)``.
        """
        return (self.src_zone or "", self.dst_zone or "", self.direction)

    def sort_key(self) -> tuple[str, str, tuple[int, int, str, int, str]]:
        """Return the fixed list order of ADR 0007: source zone, destination zone, then the flow.

        Returns:
            ``(src_zone or "", dst_zone or "", flow.sort_key())``.
        """
        return (self.src_zone or "", self.dst_zone or "", self.flow.sort_key())


class ImpactGroup(_Model):
    """How many changed flows share a source zone, destination zone and direction.

    Attributes:
        src_zone: Source zone, or ``None``.
        dst_zone: Destination zone, or ``None``.
        direction: ``newly_allowed`` or ``newly_blocked``.
        count: Flows in the group (at least one).
    """

    src_zone: ZoneName | None
    dst_zone: ZoneName | None
    direction: ImpactDirection
    count: Annotated[int, Strict(), Field(ge=1, le=10_000_000)]

    def group_key(self) -> tuple[str, str, str]:
        """Return the key groups are sorted by.

        Returns:
            ``(src_zone or "", dst_zone or "", direction)``.
        """
        return (self.src_zone or "", self.dst_zone or "", self.direction)


_EMPTY_IMPACT_STATUSES: Final = frozenset({ImpactStatus.TIMED_OUT, ImpactStatus.ERROR})
_IMPACT_STATUSES_WITH_REASON: Final = frozenset(
    {ImpactStatus.TIMED_OUT, ImpactStatus.ERROR, ImpactStatus.INCOMPLETE_INPUT}
)


class UnintendedImpact(_Model):
    """Changed flows beyond R1 to R6: evidence only, never a verdict (ADR 0007).

    Attributes:
        status: ``complete``, ``capped``, ``timed_out``, ``incomplete_input`` or ``error``.
        status_reason: Why the list is not complete (required for ``timed_out``, ``error`` and
            ``incomplete_input``), or ``None``.
        flows_found: How many changed flows the query returned.
        flows: At most :data:`MAX_IMPACT_FLOWS` of them, in the fixed order.
        groups: Every found flow counted by (source zone, destination zone, direction), sorted.
    """

    status: ImpactStatus
    status_reason: Reason | None
    flows_found: Count
    flows: tuple[ImpactFlow, ...] = Field(max_length=MAX_IMPACT_FLOWS)
    groups: tuple[ImpactGroup, ...] = Field(max_length=10_000)

    @model_validator(mode="after")
    def _consistent(self) -> UnintendedImpact:
        problems: list[str] = []
        listed = len(self.flows)
        if not _strictly_increasing([flow.sort_key() for flow in self.flows]):
            problems.append("flows must be sorted and listed once each")
        if not _strictly_increasing([group.group_key() for group in self.groups]):
            problems.append("groups must be sorted and listed once each")
        if listed > self.flows_found:
            problems.append(f"{listed} flows listed but flows_found is {self.flows_found}")
        if sum(group.count for group in self.groups) != self.flows_found:
            problems.append("the group counts must add up to flows_found")
        known_groups = {group.group_key() for group in self.groups}
        if any(flow.group_key() not in known_groups for flow in self.flows):
            problems.append("every listed flow needs its group in groups")
        if self.status == ImpactStatus.COMPLETE and listed != self.flows_found:
            problems.append("status complete needs every found flow listed")
        if self.status == ImpactStatus.CAPPED and not (
            listed == MAX_IMPACT_FLOWS < self.flows_found
        ):
            problems.append(f"status capped needs {MAX_IMPACT_FLOWS} flows listed and more found")
        if self.status in _EMPTY_IMPACT_STATUSES and self.flows_found != 0:
            problems.append(f"status {self.status} lists and counts no flows")
        if self.status in _IMPACT_STATUSES_WITH_REASON and self.status_reason is None:
            problems.append(f"status {self.status} needs a status_reason")
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- rollback (ADR 0013 item 4)


class RollbackRule(_Model):
    """The rollback verdict for one rule: does backing the change out keep the rule?

    Attributes:
        rule: Rule id.
        verdict: PASS, FAIL or UNKNOWN (UNKNOWN when the gate failed for the rule).
        reason: One line explaining the verdict.
    """

    rule: RuleId
    verdict: Verdict
    reason: Reason


class Rollback(_Model):
    """The rollback check: the same rules and gate with the snapshots swapped (ADR 0013 item 4).

    It models the end state (the old configs), not the order of rollback commands, and never
    changes the forward verdict.

    Attributes:
        status: ``restores_all`` (every rule PASS), ``breaks_rules`` (any FAIL) or ``unknown``
            (any UNKNOWN and no FAIL).
        rules: One entry per rule, R1 to R6 in order.
    """

    status: RollbackStatus
    rules: tuple[RollbackRule, ...] = Field(min_length=len(RULE_IDS), max_length=len(RULE_IDS))

    @model_validator(mode="after")
    def _consistent(self) -> Rollback:
        problems: list[str] = []
        ids = tuple(entry.rule for entry in self.rules)
        if ids != RULE_IDS:
            problems.append(f"rollback rules must be R1 to R6 in order, found {_join(ids)}")
        verdicts = {entry.verdict for entry in self.rules}
        if Verdict.FAIL in verdicts:
            expected = RollbackStatus.BREAKS_RULES
        elif Verdict.UNKNOWN in verdicts:
            expected = RollbackStatus.UNKNOWN
        else:
            expected = RollbackStatus.RESTORES_ALL
        if self.status != expected:
            problems.append(f"rollback status must be {expected} for these verdicts")
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- ACL lint (ADR 0013 item 9)


class LintFinding(_Model):
    """One advisory finding on the ACL diff. It never changes a verdict (ADR 0013 item 9).

    Attributes:
        code: The finding's fixed code.
        device: The device.
        file: Config path inside the snapshot.
        block: The ACL block.
        line: 1-based line number (in the old file for a removed line, otherwise the new file).
        text: The config line (untrusted, plain text only).
        message: The fixed-template message.
        batfish_confirmed: Whether ``filterLineReachability`` confirmed it, or ``None`` if not
            checked.
    """

    code: LintCode
    device: DeviceName
    file: WarningFile
    block: BlockName
    line: LineNumber
    text: ConfigText
    message: Reason
    batfish_confirmed: StrictBoolean | None

    def sort_key(self) -> tuple[str, str, int, str, str, str, str, int]:
        """Return the key results use to sort findings; it orders every field, so ties are equal.

        Returns:
            ``(device, file, line, code, block, text, message, confirmed)`` with ``confirmed``
            -1 for ``None``, 0 for false and 1 for true.
        """
        confirmed = -1 if self.batfish_confirmed is None else int(self.batfish_confirmed)
        return (
            self.device,
            self.file,
            self.line,
            self.code,
            self.block,
            self.text,
            self.message,
            confirmed,
        )


# ---------------------------------------------------------------- fix hint (ADR 0012 upgrade 3)


def _device_files(device: str) -> tuple[str, str]:
    """Return the two config files a device may have, ``.cfg`` first (PROJECT_SPEC section 2)."""
    return (f"configs/{device}.cfg", f"configs/{device}.txt")


class DeviceHint(_Model):
    """C1: a dependency device without a usable config file (from M1 ``DeviceFileFact``).

    Attributes:
        device: The device name from the inventory.
        expected_file: The file the engineer should supply, always ``configs/<device>.cfg``.
        present_files: The files of this device that are present, sorted. Empty means the file is
            missing; one or more means a file is there but Batfish could not use it.
    """

    device: DeviceName
    expected_file: WarningFile
    present_files: tuple[WarningFile, ...] = Field(max_length=2)

    @model_validator(mode="after")
    def _files_of_the_device(self) -> DeviceHint:
        problems: list[str] = []
        allowed = _device_files(self.device)
        if self.expected_file != allowed[0]:
            problems.append(f"expected_file must be {allowed[0]}")
        if any(name not in allowed for name in self.present_files):
            problems.append(f"present_files may only name {allowed[0]} or {allowed[1]}")
        if not _strictly_increasing(list(self.present_files)):
            problems.append("present_files must be sorted and listed once each")
        _raise_if(problems)
        return self


class LinkEndHint(_Model):
    """One end of a missing link (from M1 ``LinkEndFact``).

    Attributes:
        device: The device name.
        interface: The interface name, written in full.
        config_file: The device's parsed config file, or ``None`` when it has no single one.
        interface_configured: Whether that config has an ``interface <name>`` block, or ``None``
            when there is no config file to look in.
    """

    device: DeviceName
    interface: InterfaceName
    config_file: WarningFile | None
    interface_configured: StrictBoolean | None

    @model_validator(mode="after")
    def _consistent(self) -> LinkEndHint:
        problems: list[str] = []
        if (self.config_file is None) != (self.interface_configured is None):
            problems.append("interface_configured is set exactly when config_file is set")
        if self.config_file is not None and self.config_file not in _device_files(self.device):
            problems.append(f"config_file must be a file of device '{self.device}'")
        _raise_if(problems)
        return self


class LinkHint(_Model):
    """C2: a dependency link missing from ``layer3Edges``, both ends as the inventory writes them.

    Attributes:
        a: The end the inventory lists as ``a``.
        b: The end the inventory lists as ``b``.
    """

    a: LinkEndHint
    b: LinkEndHint

    @model_validator(mode="after")
    def _distinct_ends(self) -> LinkHint:
        if self.a.device == self.b.device:
            msg = f"link from '{self.a.device}' to itself is not allowed"
            raise ValueError(msg)
        return self

    def link(self) -> Link:
        """Return the link as ``missing_links`` stores it.

        Returns:
            The :class:`Link` with ``a``, ``a_if``, ``b`` and ``b_if``.
        """
        return Link(a=self.a.device, a_if=self.a.interface, b=self.b.device, b_if=self.b.interface)


class HintBlock(_Model):
    """A config block named by a line hint (from M1 ``BlockFact``).

    Attributes:
        kind: What the block configures.
        name: The block header, cut to :data:`MAX_HINT_TEXT_CHARS` (untrusted, plain text only).
        name_cut: Whether the name was cut.
        start: The 1-based line of the header.
        end: The 1-based last line, inclusive.
    """

    kind: ConfigBlockKind
    name: HintText
    name_cut: StrictBoolean
    start: LineNumber
    end: LineNumber

    @model_validator(mode="after")
    def _consistent(self) -> HintBlock:
        problems: list[str] = []
        if not self.name:
            problems.append("a block name cannot be empty")
        if self.start > self.end:
            problems.append("a block cannot end before it starts")
        if self.name_cut and len(self.name) != MAX_HINT_TEXT_CHARS:
            problems.append(f"a cut name holds exactly {MAX_HINT_TEXT_CHARS} characters")
        _raise_if(problems)
        return self


_HINT_STATUSES_WITH_LINE: Final = frozenset({HintLineStatus.FOUND, HintLineStatus.OUTSIDE_FILE})
"""Line statuses that need a line number (``file_not_read`` may have one or not)."""


class LineHint(_Model):
    """C3: the line a related warning names, quoted with its block (from M1 ``LineFact``).

    The hint quotes the line Batfish warned about and never claims it is the culprit, because some
    warnings name the line after the command (Phase 1 experiment 1, i01 and i02); ``previous`` is
    the block that ends just before it.

    Attributes:
        snapshot: The snapshot of the warning.
        file: Config path inside the snapshot.
        line: 1-based line number, or ``None`` if the warning gives none.
        status: Whether the line was found in the parsed config.
        text: The line as in the file (escaped, untrusted, plain text only), or ``None`` unless
            ``status`` is ``found``. May be empty for a blank line.
        text_cut: Whether ``text`` was cut to :data:`MAX_HINT_TEXT_CHARS`.
        block: The block that holds the line, or ``None``.
        previous: The block that ends on the line before, when that is another block, or ``None``.
    """

    snapshot: Snapshot
    file: WarningFile
    line: LineNumber | None
    status: HintLineStatus
    text: HintText | None
    text_cut: StrictBoolean
    block: HintBlock | None
    previous: HintBlock | None

    @model_validator(mode="after")
    def _consistent(self) -> LineHint:
        problems: list[str] = []
        found = self.status == HintLineStatus.FOUND
        if self.status == HintLineStatus.NO_LINE and self.line is not None:
            problems.append("status no_line needs line null")
        if self.line is None and self.status in _HINT_STATUSES_WITH_LINE:
            problems.append(f"status {self.status} needs a line number")
        if found != (self.text is not None):
            problems.append("text is set exactly when status is found")
        if self.text_cut and (self.text is None or len(self.text) != MAX_HINT_TEXT_CHARS):
            problems.append(f"a cut text holds exactly {MAX_HINT_TEXT_CHARS} characters")
        if not found and (self.block is not None or self.previous is not None):
            problems.append("block and previous are set only for a found line")
        if self.line is not None:
            if self.block is not None and not self.block.start <= self.line <= self.block.end:
                problems.append("block must hold the line")
            if self.previous is not None and self.previous.end != self.line - 1:
                problems.append("previous must end on the line before")
        _raise_if(problems)
        return self

    def warning_key(self) -> tuple[str, str, int | None]:
        """Return the key that ties this hint to a related warning.

        Returns:
            ``(snapshot, file, line)``.
        """
        return (self.snapshot, self.file, self.line)

    def sort_key(self) -> tuple[str, str, int, str]:
        """Return the key line hints are sorted by.

        Returns:
            ``(snapshot, file, line or 0, text or "")``.
        """
        return (self.snapshot, self.file, self.line or 0, self.text or "")


class BlockHint(_Model):
    """C3: a dependency block that failed without a warning on one of its lines.

    Attributes:
        device: The device.
        block: The block name as the gate stores it (untrusted, plain text only).
        problem: ``not_defined`` (an applied ACL is not defined) or ``not_found``.
    """

    device: DeviceName
    block: BlockName
    problem: BlockProblem

    def sort_key(self) -> tuple[str, str, str]:
        """Return the key block hints are sorted by.

        Returns:
            ``(device, block, problem)``.
        """
        return (self.device, self.block, self.problem)


_HINT_PARTS: Final[dict[GateCheck, tuple[str, ...]]] = {
    GateCheck.C1: ("devices", "insufficient_info"),
    GateCheck.C2: ("links",),
    GateCheck.C3: ("lines", "blocks"),
}
"""Which :class:`FixHint` fields belong to each gate check."""


class FixHint(_Model):
    """What input to supply so a ``changetwin`` UNKNOWN can be answered (ADR 0012 upgrade 3).

    Advice in words only: a hint never holds a config edit, is never run through Batfish and never
    changes the verdict. It answers the first gate check that failed (the later ones are skipped),
    and only the fields of that check are filled. All text is untrusted and shown as plain text.

    Attributes:
        check: The failed gate check the hint answers.
        summary: One short sentence for the engineer, from a fixed template.
        devices: C1, devices without a usable file, sorted by device.
        insufficient_info: C1, whether a traced flow ended in ``INSUFFICIENT_INFO``.
        links: C2, missing links, sorted by link.
        lines: C3, lines that related warnings name, sorted.
        blocks: C3, dependency blocks that are undefined or not found, sorted.
    """

    check: GateCheck
    summary: Reason
    devices: tuple[DeviceHint, ...] = Field(max_length=64)
    insufficient_info: StrictBoolean
    links: tuple[LinkHint, ...] = Field(max_length=256)
    lines: tuple[LineHint, ...] = Field(max_length=1000)
    blocks: tuple[BlockHint, ...] = Field(max_length=1000)

    @model_validator(mode="after")
    def _consistent(self) -> FixHint:
        problems: list[str] = []
        own = _HINT_PARTS[self.check]
        filled = [name for parts in _HINT_PARTS.values() for name in parts if getattr(self, name)]
        problems.extend(
            f"{name} is for a {check} hint, not a {self.check} hint"
            for check, parts in _HINT_PARTS.items()
            for name in parts
            if name in filled and name not in own
        )
        if not any(name in filled for name in own):
            problems.append(f"a {self.check} hint needs at least one of: {_join(own)}")
        ordered: dict[str, list[Any]] = {
            "devices": [hint.device for hint in self.devices],
            "links": [hint.link().sort_key() for hint in self.links],
            "lines": [hint.sort_key() for hint in self.lines],
            "blocks": [hint.sort_key() for hint in self.blocks],
        }
        problems.extend(
            f"{name} must be sorted and listed once each"
            for name, keys in ordered.items()
            if not _strictly_increasing(keys)
        )
        _raise_if(problems)
        return self


# ---------------------------------------------------------------- rollout (ADR 0013 item 7)


class UnsafeState(_Model):
    """An intermediate state that breaks a rule: old configs plus the new configs of ``applied``.

    Attributes:
        applied: The changed devices whose new config is applied in this state, sorted.
        rule: The rule that is not PASS in this state.
        verdict: FAIL or UNKNOWN.
        reason: One line explaining the verdict.
    """

    applied: tuple[DeviceName, ...] = Field(min_length=1, max_length=64)
    rule: RuleId
    verdict: Verdict
    reason: Reason

    @model_validator(mode="after")
    def _consistent(self) -> UnsafeState:
        problems: list[str] = []
        if self.verdict == Verdict.PASS:
            problems.append("an unsafe state has a FAIL or UNKNOWN verdict")
        if not _strictly_increasing(list(self.applied)):
            problems.append("applied must be sorted and listed once each")
        _raise_if(problems)
        return self

    def sort_key(self) -> tuple[int, tuple[str, ...], str]:
        """Return the fixed list order: fewer devices first, then the devices, then the rule.

        Returns:
            ``(len(applied), applied, rule)``.
        """
        return (len(self.applied), self.applied, self.rule)


_ROLLOUT_SEARCHED: Final = frozenset(
    {RolloutStatus.SAFE_ORDER_FOUND, RolloutStatus.NO_SAFE_ORDER_FOUND}
)
"""Statuses of a search that finished."""

_ROLLOUT_NEEDS_TWO: Final = _ROLLOUT_SEARCHED | {RolloutStatus.CAPPED}
"""Statuses that need at least two changed devices (there is something to order)."""

_ROLLOUT_NOT_RUN: Final = frozenset({RolloutStatus.NOT_APPLICABLE, RolloutStatus.NOT_CHECKED})
"""Statuses for which no intermediate state is evaluated."""

_ROLLOUT_NEEDS_REASON: Final = frozenset(
    {
        RolloutStatus.NOT_CHECKED,
        RolloutStatus.CAPPED,
        RolloutStatus.TIMED_OUT,
        RolloutStatus.INCOMPLETE_INPUT,
        RolloutStatus.ERROR,
    }
)
"""Statuses that need a ``status_reason``."""

_ROLLOUT_AFTER_GATE_FAILURE: Final = frozenset(
    {RolloutStatus.INCOMPLETE_INPUT, RolloutStatus.NOT_APPLICABLE, RolloutStatus.NOT_CHECKED}
)
"""The only rollout statuses allowed when a gate check failed on the forward change."""


def _order_problems(
    name: str, order: tuple[str, ...] | None, devices: tuple[str, ...]
) -> list[str]:
    """An order must hold every changed device exactly once."""
    if order is not None and sorted(order) != list(devices):
        return [f"{name} must be an order of exactly the changed devices"]
    return []


class Rollout(_Model):
    """The safe rollout order check over intermediate states (ADR 0013 item 7).

    Each intermediate state is the old configs with the new configs of some changed devices
    applied. An order is safe when no state on it has a FAIL or UNKNOWN. The check never changes
    the forward verdicts, and only ``safe_order_found`` may be shown as safe.

    Attributes:
        status: The outcome, one of :class:`RolloutStatus`.
        status_reason: Why the search did not run or did not finish (required for
            ``not_checked``, ``capped``, ``timed_out``, ``incomplete_input`` and ``error``).
        devices_changed: The devices the change touches, sorted.
        user_order: The order the user gave, checked first, or ``None``.
        exhaustive: True when the search covered every order (a finished search of at most
            :data:`MAX_EXHAUSTIVE_DEVICES` devices), so ``no_safe_order_found`` is a proof. False
            for the greedy search, which is shown as "not exhaustive", and when no search ran.
        safe_order: The safe order, set only for ``safe_order_found``.
        states_checked: How many intermediate snapshots were evaluated.
        snapshot_cap: The most intermediate snapshots the run allowed.
        unsafe_states_found: How many (state, rule) pairs were not PASS.
        unsafe_states: At most :data:`MAX_UNSAFE_STATES` of them, in the fixed order.
    """

    status: RolloutStatus
    status_reason: Reason | None
    devices_changed: tuple[DeviceName, ...] = Field(max_length=64)
    user_order: tuple[DeviceName, ...] | None = Field(max_length=64)
    exhaustive: StrictBoolean
    safe_order: tuple[DeviceName, ...] | None = Field(max_length=64)
    states_checked: Count
    snapshot_cap: SnapshotCap
    unsafe_states_found: Count
    unsafe_states: tuple[UnsafeState, ...] = Field(max_length=MAX_UNSAFE_STATES)

    @model_validator(mode="after")
    def _consistent(self) -> Rollout:
        devices = self.devices_changed
        problems: list[str] = []
        if not _strictly_increasing(list(devices)):
            problems.append("devices_changed must be sorted and listed once each")
        problems.extend(_order_problems("user_order", self.user_order, devices))
        problems.extend(_order_problems("safe_order", self.safe_order, devices))
        if (self.safe_order is not None) != (self.status == RolloutStatus.SAFE_ORDER_FOUND):
            problems.append("safe_order is set exactly when status is safe_order_found")
        if self.status in _ROLLOUT_NEEDS_REASON and self.status_reason is None:
            problems.append(f"status {self.status} needs a status_reason")
        if self.status == RolloutStatus.NOT_APPLICABLE and len(devices) > 1:
            problems.append("status not_applicable is for at most one changed device")
        if self.status in _ROLLOUT_NEEDS_TWO and len(devices) < 2:  # noqa: PLR2004
            problems.append(f"status {self.status} needs at least two changed devices")
        problems.extend(self._search_problems())
        problems.extend(self._state_problems())
        _raise_if(problems)
        return self

    def _search_problems(self) -> list[str]:
        """Check ``exhaustive``, the state counts and the snapshot cap."""
        count = len(self.devices_changed)
        small = count <= MAX_EXHAUSTIVE_DEVICES
        searched = self.status in _ROLLOUT_SEARCHED
        problems: list[str] = []
        if self.exhaustive and not (small and searched):
            problems.append(
                "exhaustive is true only for a finished search of at most "
                f"{MAX_EXHAUSTIVE_DEVICES} changed devices"
            )
        if searched and small and not self.exhaustive:
            problems.append(f"a search of at most {MAX_EXHAUSTIVE_DEVICES} devices is exhaustive")
        if self.states_checked > self.snapshot_cap:
            problems.append("states_checked cannot exceed snapshot_cap")
        if self.status == RolloutStatus.CAPPED and self.states_checked != self.snapshot_cap:
            problems.append("status capped needs states_checked equal to snapshot_cap")
        if self.exhaustive and self.states_checked > 2**count - 2:
            problems.append(f"an exhaustive search checks at most 2^k - 2 = {2**count - 2} states")
        if self.status in _ROLLOUT_NOT_RUN and (self.states_checked or self.unsafe_states_found):
            problems.append(f"status {self.status} checks no states")
        if self.status == RolloutStatus.NO_SAFE_ORDER_FOUND and not self.unsafe_states_found:
            problems.append("status no_safe_order_found needs at least one unsafe state")
        return problems

    def _state_problems(self) -> list[str]:
        """Check the listed unsafe states and that the safe order avoids them."""
        listed = len(self.unsafe_states)
        problems: list[str] = []
        if not _strictly_increasing([state.sort_key() for state in self.unsafe_states]):
            problems.append("unsafe_states must be sorted and listed once each")
        if listed > self.unsafe_states_found:
            problems.append(
                f"{listed} unsafe states listed but unsafe_states_found is "
                f"{self.unsafe_states_found}"
            )
        elif listed < MAX_UNSAFE_STATES and listed != self.unsafe_states_found:
            problems.append(f"unsafe_states lists every found state, up to {MAX_UNSAFE_STATES}")
        if self.unsafe_states_found > self.states_checked * len(RULE_IDS):
            problems.append("unsafe_states_found cannot exceed six rules per checked state")
        changed = set(self.devices_changed)
        if any(not set(state.applied) < changed for state in self.unsafe_states):
            problems.append("each unsafe state applies a proper subset of devices_changed")
        if self.safe_order is not None:
            order = self.safe_order
            passed = {tuple(sorted(order[:size])) for size in range(1, len(order))}
            if any(state.applied in passed for state in self.unsafe_states):
                problems.append("safe_order passes through a listed unsafe state")
        return problems


# ---------------------------------------------------------------- lint gaps (issue #81)


_PHASE_3_RULE_FIELDS: Final = ("fix_hint", "root_cause_not_built")
"""Fields of :class:`RuleResult` added in Phase 3."""


def _drop_null(data: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    """Leave Phase 3 fields out of the output when they are null.

    Results and golden files written before Phase 3 do not have these keys, so a result without
    them serialises to the same bytes as before (no golden change), and a result that has them
    shows them.
    """
    for field in fields:
        if data.get(field, False) is None:
            del data[field]
    return data


class LintNotUnderstood(_Model):
    """A line or block the ACL lint could not read, so its lint is incomplete (issue #81).

    With any entry here, an empty ``lint`` does not mean the ACL is clean. Copied from M1's
    ``acl_lint.NotUnderstood``.

    Attributes:
        file: Config path inside the snapshot.
        block: The block name, or ``None`` when the whole file was skipped.
        line: The 1-based line (old file for a removed line, otherwise the new file), or ``None``.
        text: The line text (escaped, untrusted, plain text only), or ``None`` when there is none.
        reason: Why it was not understood (fixed wording).
    """

    file: WarningFile
    block: BlockName | None
    line: LineNumber | None
    text: ConfigText | None
    reason: Reason

    def sort_key(self) -> tuple[str, str, int, str, str]:
        """Return the key results use to sort these entries; it orders every field.

        Returns:
            ``(file, block or "", line or 0, text or "", reason)``.
        """
        return (self.file, self.block or "", self.line or 0, self.text or "", self.reason)


class RuleResult(_Model):
    """The result for one rule.

    ``name``, ``expect``, ``rule_priority`` and ``protected`` are copies of the rule in
    ``rules.yaml`` (the single source of truth); :func:`check_result_against_rules` verifies them
    (ADR 0004).

    Attributes:
        rule: Rule id.
        name: Copy of the rule name.
        expect: Copy of the rule's ``expect``.
        rule_priority: Copy of the rule's ``priority`` (1 to 3).
        protected: Copy of the rule's ``protected`` flag.
        verdict: PASS, FAIL or UNKNOWN.
        reason: One line explaining the verdict.
        checks: Coverage-gate outcomes.
        missing_devices: Dependency devices without a usable file, sorted.
        missing_links: Dependency links missing from ``layer3Edges``, sorted.
        related_warnings: Warnings inside the dependency set (or unmapped), sorted.
        unrelated_warnings: Warnings outside it, sorted; each has a block.
        batfish: Batfish facts.
        priority: Ranking output (High/Medium/Low) for a ChangeTwin FAIL, otherwise ``None``.
        root_cause: Required on every ``changetwin`` FAIL, ``None`` everywhere else (ADRs 0006,
            0012).
        dependency_coverage: ``changetwin`` only (ADR 0013 item 8); ``ratio`` 1 on a PASS or FAIL.
            ``None`` (or left out) in the baseline workflows and in results from before Phase 2.
        fix_hint: Set only on a ``changetwin`` UNKNOWN (ADR 0012 upgrade 3) and ``None``
            everywhere else. Left out in results from before Phase 3;
            :func:`check_result_complete_phase3` requires it on every ``changetwin`` UNKNOWN.
        root_cause_not_built: Why no root cause could be built for a ``changetwin`` FAIL (no
            failing flow or no path to report, issue #107). A ``changetwin`` FAIL has exactly one
            of ``root_cause`` and this; ``None`` everywhere else. The verdict stays FAIL.
    """

    rule: RuleId
    name: Name
    expect: Expect
    rule_priority: RulePriority
    protected: StrictBoolean
    verdict: Verdict
    reason: Reason
    checks: Checks
    missing_devices: tuple[DeviceName, ...] = Field(max_length=64)
    missing_links: tuple[Link, ...] = Field(max_length=256)
    related_warnings: tuple[ConfigWarning, ...] = Field(max_length=1000)
    unrelated_warnings: tuple[ConfigWarning, ...] = Field(max_length=1000)
    batfish: BatfishFacts
    priority: Priority | None
    root_cause: RootCause | None = None
    dependency_coverage: DependencyCoverage | None = None
    fix_hint: FixHint | None = None
    root_cause_not_built: Reason | None = None

    @model_serializer(mode="wrap")
    def _leave_out_absent(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return _drop_null(handler(self), _PHASE_3_RULE_FIELDS)

    @model_validator(mode="after")
    def _consistent(self) -> RuleResult:
        problems: list[str] = []
        ordered: dict[str, list[Any]] = {
            "missing_devices": list(self.missing_devices),
            "missing_links": [link.sort_key() for link in self.missing_links],
            "related_warnings": [warning.sort_key() for warning in self.related_warnings],
            "unrelated_warnings": [warning.sort_key() for warning in self.unrelated_warnings],
        }
        problems.extend(
            f"{field} must be sorted and listed once each"
            for field, keys in ordered.items()
            if not _strictly_increasing(keys)
        )
        if any(warning.block is None for warning in self.unrelated_warnings):
            problems.append("an unrelated warning needs a block (an unmapped warning is related)")
        if self.verdict != Verdict.UNKNOWN:
            expected = _batfish_verdict(self.expect, self.batfish.old_ok, self.batfish.new_ok)
            if self.verdict != expected:
                problems.append(
                    f"verdict {self.verdict} contradicts the Batfish facts "
                    f"(expect {self.expect}, old_ok {self.batfish.old_ok}, "
                    f"new_ok {self.batfish.new_ok} give {expected})"
                )
        _raise_if(problems)
        return self


class ToolVersions(_Model):
    """Versions of the analysis tools used for a result.

    Attributes:
        batfish_image: Batfish image digest, ``sha256:`` plus 64 hex digits.
        pybatfish: pybatfish version, e.g. ``2026.9.17.3748``.
    """

    batfish_image: ImageDigest
    pybatfish: Version


def _workflow_problems(workflow: Workflow, entry: RuleResult) -> list[str]:
    """Check one rule entry against the rules of its workflow (PROJECT_SPEC section 6)."""
    where = f"rule {entry.rule}"
    problems: list[str] = []
    statuses = entry.checks.statuses()
    if workflow == Workflow.CHANGETWIN:
        failed = CheckStatus.FAIL in statuses
        if entry.verdict == Verdict.UNKNOWN and not failed:
            problems.append(f"{where}: UNKNOWN needs at least one failed check")
        if entry.verdict != Verdict.UNKNOWN and statuses != (CheckStatus.PASS,) * 3:
            problems.append(f"{where}: {entry.verdict} needs C1, C2 and C3 all 'pass'")
        if entry.missing_devices and entry.checks.C1 != CheckStatus.FAIL:
            problems.append(f"{where}: missing_devices needs C1 'fail'")
        if Disposition.INSUFFICIENT_INFO in entry.batfish.dispositions and (
            entry.checks.C1 != CheckStatus.FAIL
        ):
            problems.append(f"{where}: an INSUFFICIENT_INFO trace needs C1 'fail'")
        if entry.missing_links and entry.checks.C2 != CheckStatus.FAIL:
            problems.append(f"{where}: missing_links needs C2 'fail'")
        if entry.related_warnings and entry.checks.C3 != CheckStatus.FAIL:
            problems.append(f"{where}: related_warnings needs C3 'fail'")
    else:
        if statuses != (CheckStatus.SKIPPED,) * 3:
            problems.append(f"{where}: workflow {workflow} runs no gate checks (all 'skipped')")
        if workflow == Workflow.BATFISH_ONLY and entry.verdict == Verdict.UNKNOWN:
            problems.append(f"{where}: workflow batfish_only never answers UNKNOWN")
    changetwin_fail = workflow == Workflow.CHANGETWIN and entry.verdict == Verdict.FAIL
    if entry.priority is not None and not changetwin_fail:
        problems.append(f"{where}: priority is set only for a changetwin FAIL")
    problems.extend(_explanation_problems(workflow, entry))
    return problems


def _explanation_problems(workflow: Workflow, entry: RuleResult) -> list[str]:
    """Check where the explanation fields may appear (ADRs 0012, 0013; issue #107)."""
    where = f"rule {entry.rule}"
    problems: list[str] = []
    changetwin_fail = workflow == Workflow.CHANGETWIN and entry.verdict == Verdict.FAIL
    not_built = entry.root_cause_not_built
    if changetwin_fail and entry.root_cause is None and not_built is None:
        problems.append(
            f"{where}: a changetwin FAIL needs a root_cause (ADR 0012) or root_cause_not_built"
        )
    if changetwin_fail and entry.root_cause is not None and not_built is not None:
        problems.append(f"{where}: set exactly one of root_cause and root_cause_not_built")
    if entry.root_cause is not None and not changetwin_fail:
        problems.append(f"{where}: root_cause is set only for a changetwin FAIL")
    if not_built is not None and not changetwin_fail:
        problems.append(f"{where}: root_cause_not_built is set only for a changetwin FAIL")
    coverage = entry.dependency_coverage
    if coverage is not None:
        if workflow != Workflow.CHANGETWIN:
            problems.append(f"{where}: dependency_coverage is set only in the changetwin workflow")
        elif entry.verdict != Verdict.UNKNOWN and coverage.ratio != 1:
            problems.append(f"{where}: {entry.verdict} needs dependency_coverage ratio 1")
    if entry.fix_hint is not None:
        if workflow != Workflow.CHANGETWIN or entry.verdict != Verdict.UNKNOWN:
            problems.append(f"{where}: fix_hint is set only on a changetwin UNKNOWN (ADR 0012)")
        else:
            problems.extend(f"{where}: {problem}" for problem in _hint_problems(entry))
    return problems


def _hint_problems(entry: RuleResult) -> list[str]:
    """Check a fix hint against the gate outcome of its rule: same check, same findings."""
    hint = entry.fix_hint
    if hint is None:  # pragma: no cover - the caller checks
        return []
    failed = [
        GateCheck(name)
        for name, status in zip(("C1", "C2", "C3"), entry.checks.statuses(), strict=True)
        if status == CheckStatus.FAIL
    ]
    problems: list[str] = []
    if failed and hint.check != failed[0]:
        problems.append(f"fix_hint answers {hint.check} but the first failed check is {failed[0]}")
    if any(device.device not in entry.missing_devices for device in hint.devices):
        problems.append("every fix_hint device must be in missing_devices")
    if any(link.link() not in entry.missing_links for link in hint.links):
        problems.append("every fix_hint link must be in missing_links")
    warned = {(w.snapshot, w.file, w.line) for w in entry.related_warnings}
    if any(line.warning_key() not in warned for line in hint.lines):
        problems.append("every fix_hint line must match a related warning (snapshot, file, line)")
    return problems


def _rollback_problems(rules: tuple[RuleResult, ...], rollback: Rollback) -> list[str]:
    """Check each rollback verdict against the forward entry: same gate, swapped snapshots."""
    problems: list[str] = []
    for entry, back in zip(rules, rollback.rules, strict=True):
        where = f"rollback rule {back.rule}"
        if (entry.verdict == Verdict.UNKNOWN) != (back.verdict == Verdict.UNKNOWN):
            problems.append(f"{where}: UNKNOWN exactly when the forward verdict is UNKNOWN")
        elif back.verdict != Verdict.UNKNOWN:
            # Rolling back runs the change from new to old: old_ok and new_ok swap roles.
            expected = _batfish_verdict(entry.expect, entry.batfish.new_ok, entry.batfish.old_ok)
            if back.verdict != expected:
                problems.append(
                    f"{where}: verdict {back.verdict} contradicts the swapped Batfish facts "
                    f"(gives {expected})"
                )
    return problems


def _impact_problems(rules: tuple[RuleResult, ...], impact: UnintendedImpact) -> list[str]:
    """A failed gate check anywhere means the impact list may be missing flows (ADR 0007)."""
    gate_failed = any(CheckStatus.FAIL in entry.checks.statuses() for entry in rules)
    if gate_failed and impact.status in {ImpactStatus.COMPLETE, ImpactStatus.CAPPED}:
        return [
            "unintended_impact: a failed gate check needs status incomplete_input, "
            "timed_out or error"
        ]
    return []


def _rollout_problems(rules: tuple[RuleResult, ...], rollout: Rollout) -> list[str]:
    """A failed gate check means intermediate states cannot be judged (ADR 0013 item 7)."""
    gate_failed = any(CheckStatus.FAIL in entry.checks.statuses() for entry in rules)
    if gate_failed and rollout.status not in _ROLLOUT_AFTER_GATE_FAILURE:
        return [
            "rollout: a failed gate check needs status incomplete_input, not_applicable "
            "or not_checked"
        ]
    return []


_PHASE_2_FIELDS: Final = ("rollback", "unintended_impact", "lint")
"""Top-level fields added in Phase 2; :func:`check_result_complete` requires them."""

_PHASE_3_FIELDS: Final = ("rollout", "lint_incomplete")
"""Top-level fields added in Phase 3; :func:`check_result_complete_phase3` requires them."""

_CHANGETWIN_ONLY_FIELDS: Final = _PHASE_2_FIELDS + _PHASE_3_FIELDS
"""Top-level :class:`ResultBody` fields that only the ``changetwin`` workflow sets."""


class ResultBody(_Model):
    """A result without its volatile fields: the shape of a golden file (``tests/golden/``).

    Attributes:
        case_id: Case id (dataset id or an upload id matching :data:`ID_PATTERN`).
        workflow: Which workflow produced the result.
        change_type: ACL, ROUTE or MIXED (ADR 0004).
        tool_versions: Batfish image digest and pybatfish version.
        rules: One entry per rule, R1 to R6 in order.
        rollback: The rollback check (ADR 0013 item 4).
        unintended_impact: Changed flows beyond R1 to R6 (ADR 0007).
        lint: Advisory ACL findings, sorted (ADR 0013 item 9).
        rollout: The safe rollout order check (ADR 0013 item 7, Phase 3).
        lint_incomplete: The lines and blocks the lint could not read, sorted (issue #81,
            Phase 3). Empty means the lint read every changed ACL block.

    The last five are set only in the ``changetwin`` workflow and are ``None`` (or left out) in
    the baseline workflows and in older results, so those still load.
    :func:`check_result_complete` checks that a ``changetwin`` result has the Phase 2 ones and
    :func:`check_result_complete_phase3` the Phase 3 ones as well.
    """

    case_id: Identifier
    workflow: Workflow
    change_type: ChangeType
    tool_versions: ToolVersions
    rules: tuple[RuleResult, ...] = Field(min_length=len(RULE_IDS), max_length=len(RULE_IDS))
    rollback: Rollback | None = None
    unintended_impact: UnintendedImpact | None = None
    lint: tuple[LintFinding, ...] | None = Field(default=None, max_length=1000)
    rollout: Rollout | None = None
    lint_incomplete: tuple[LintNotUnderstood, ...] | None = Field(default=None, max_length=1000)

    @model_serializer(mode="wrap")
    def _leave_out_absent(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return _drop_null(handler(self), _PHASE_3_FIELDS)

    @model_validator(mode="after")
    def _consistent(self) -> ResultBody:
        problems: list[str] = []
        ids = tuple(entry.rule for entry in self.rules)
        if ids != RULE_IDS:
            problems.append(f"rules must be R1 to R6 in order, found {_join(ids)}")
        for entry in self.rules:
            problems.extend(_workflow_problems(self.workflow, entry))
        if self.workflow != Workflow.CHANGETWIN:
            problems.extend(
                f"{field} is set only in the changetwin workflow"
                for field in _CHANGETWIN_ONLY_FIELDS
                if getattr(self, field) is not None
            )
        else:
            if self.rollback is not None and ids == RULE_IDS:
                problems.extend(_rollback_problems(self.rules, self.rollback))
            if self.unintended_impact is not None:
                problems.extend(_impact_problems(self.rules, self.unintended_impact))
            if self.rollout is not None:
                problems.extend(_rollout_problems(self.rules, self.rollout))
        if self.lint is not None and not _strictly_increasing(
            [finding.sort_key() for finding in self.lint]
        ):
            problems.append("lint must be sorted and listed once each")
        if self.lint_incomplete is not None and not _strictly_increasing(
            [item.sort_key() for item in self.lint_incomplete]
        ):
            problems.append("lint_incomplete must be sorted and listed once each")
        _raise_if(problems)
        return self


class Result(ResultBody):
    """A full ``result.json``: :class:`ResultBody` plus the volatile fields.

    Attributes:
        git_commit: Commit of the code that produced the result (7 to 40 lower-case hex digits).
        created_at: When the result was produced, in UTC.
    """

    git_commit: GitCommit
    created_at: UtcDatetime


RESULT_VOLATILE_FIELDS: Final = frozenset({"created_at", "git_commit"})
"""Fields of :class:`Result` that change on every run and are not in :class:`ResultBody`."""


# ---------------------------------------------------------------- cross-file checks


def check_rules_against_inventory(rules: RulesFile, inventory: Inventory) -> None:
    """Check that every zone and device a rule names exists in the inventory.

    Args:
        rules: A validated rules file.
        inventory: The inventory of the same network.

    Raises:
        SchemaError: If the topologies differ or a rule names an unknown zone or device.
    """
    problems: list[str] = []
    if rules.topology != inventory.topology:
        problems.append(f"rules are for {rules.topology}, inventory is {inventory.topology}")
    zones = {zone.name for zone in inventory.zones}
    devices = set(inventory.devices)
    for rule in rules.rules:
        names = [rule.src] if rule.dst is None else [rule.src, rule.dst]
        problems.extend(
            f"rule {rule.id}: zone '{name}' is not in the inventory"
            for name in names
            if name not in zones
        )
        problems.extend(
            f"rule {rule.id}: device '{device}' is not in the inventory"
            for device in rule.dst_devices or ()
            if device not in devices
        )
    if problems:
        raise SchemaError("rules.yaml does not match the inventory: " + "; ".join(problems))


def check_result_against_rules(result: ResultBody, rules: RulesFile) -> None:
    """Check that the rule copies in a result equal the rules file (the source of truth).

    Args:
        result: A validated result (or golden result body).
        rules: The rules file the result was produced from.

    Raises:
        SchemaError: If ``name``, ``expect``, ``rule_priority`` or ``protected`` differ.
    """
    problems: list[str] = []
    for entry in result.rules:
        rule = rules.by_id(entry.rule)
        copies = {
            "name": (entry.name, rule.name),
            "expect": (entry.expect, rule.expect),
            "rule_priority": (entry.rule_priority, rule.priority),
            "protected": (entry.protected, rule.protected),
        }
        problems.extend(
            f"rule {entry.rule}: {field} is {found!r}, rules.yaml has {wanted!r}"
            for field, (found, wanted) in copies.items()
            if found != wanted
        )
    if problems:
        raise SchemaError(
            f"result {result.case_id} does not match rules.yaml: " + "; ".join(problems)
        )


def check_result_against_case(result: ResultBody, case: CaseSpec) -> None:
    """Check that a dataset result belongs to its case and copies its change type.

    Args:
        result: A validated result.
        case: The case it was produced for.

    Raises:
        SchemaError: If the case id or the change type differ.
    """
    problems: list[str] = []
    if result.case_id != case.id:
        problems.append(f"case_id is {result.case_id}, case.yaml has {case.id}")
    if result.change_type != case.change_type:
        problems.append(f"change_type is {result.change_type}, case.yaml has {case.change_type}")
    if problems:
        raise SchemaError("result does not match case.yaml: " + "; ".join(problems))


def check_result_complete(result: ResultBody) -> None:
    """Check that a ``changetwin`` result carries every Phase 2 section.

    The model lets these sections be left out so that results written before Phase 2 still load.
    The pipeline and the golden files of Phase 2 on must have them: ``rollback``,
    ``unintended_impact`` and ``lint`` (ADRs 0007 and 0013), and ``dependency_coverage`` on every
    rule (ADR 0013 item 8). The baseline workflows carry none of them, so they always pass.

    Args:
        result: A validated result (or golden result body).

    Raises:
        SchemaError: If a ``changetwin`` result lacks one of these sections.
    """
    if result.workflow != Workflow.CHANGETWIN:
        return
    missing = [field for field in _PHASE_2_FIELDS if getattr(result, field) is None]
    missing.extend(
        f"rules[{index}].dependency_coverage"
        for index, entry in enumerate(result.rules)
        if entry.dependency_coverage is None
    )
    if missing:
        raise SchemaError(f"result {result.case_id} is missing: " + ", ".join(missing))


def check_result_complete_phase3(result: ResultBody) -> None:
    """Check that a ``changetwin`` result carries every Phase 2 and Phase 3 section.

    On top of :func:`check_result_complete`, a ``changetwin`` result needs ``rollout`` (ADR 0013
    item 7), ``lint_incomplete`` (issue #81) and a ``fix_hint`` on every UNKNOWN rule (ADR 0012
    upgrade 3). The model itself already rejects a ``fix_hint`` anywhere else. Results written
    before Phase 3 (the Phase 2 golden files) load but do not pass this check; the pipeline
    switches to it once it writes these fields (Phase 3 tasks 6 and 8).

    Args:
        result: A validated result (or golden result body).

    Raises:
        SchemaError: If a ``changetwin`` result lacks one of these sections.
    """
    check_result_complete(result)
    if result.workflow != Workflow.CHANGETWIN:
        return
    missing = [field for field in _PHASE_3_FIELDS if getattr(result, field) is None]
    missing.extend(
        f"rules[{index}].fix_hint"
        for index, entry in enumerate(result.rules)
        if entry.verdict == Verdict.UNKNOWN and entry.fix_hint is None
    )
    if missing:
        raise SchemaError(f"result {result.case_id} is missing: " + ", ".join(missing))


# ---------------------------------------------------------------- loaders


def _read_text(path: Path, suffixes: tuple[str, ...]) -> str:
    """Read a small UTF-8 file, enforcing the suffix, the size cap and no symlink."""
    name = path.as_posix()
    if path.suffix not in suffixes:
        msg = f"{name}: expected a {' or '.join(suffixes)} file"
        raise SchemaError(msg)
    if path.is_symlink():
        msg = f"{name}: symlinks are not accepted"
        raise SchemaError(msg)
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        msg = f"{name}: cannot read file ({exc.strerror or type(exc).__name__})"
        raise SchemaError(msg) from exc
    if len(raw) > MAX_FILE_BYTES:
        msg = f"{name}: file is larger than {MAX_FILE_BYTES} bytes"
        raise SchemaError(msg)
    if raw.startswith(b"\xef\xbb\xbf"):
        msg = f"{name}: file starts with a byte order mark; save it as UTF-8 without BOM"
        raise SchemaError(msg)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{name}: not valid UTF-8 (byte {exc.start})"
        raise SchemaError(msg) from exc


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """``object_pairs_hook`` for :func:`json.loads` that rejects a repeated key."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            msg = f"duplicate key '{key}'"
            raise ValueError(msg)
        result[key] = value
    return result


def _reject_constant(name: str) -> object:
    """``parse_constant`` for :func:`json.loads`: NaN and Infinity are not JSON."""
    msg = f"{name} is not allowed"
    raise ValueError(msg)


def _parse_json(text: str, name: str) -> object:
    try:
        return json.loads(
            text, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant
        )
    except json.JSONDecodeError as exc:
        msg = f"{name}: not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})"
        raise SchemaError(msg) from exc
    except ValueError as exc:
        msg = f"{name}: not valid JSON ({exc})"
        raise SchemaError(msg) from exc
    except RecursionError as exc:
        msg = f"{name}: nested more than {MAX_DEPTH} levels"
        raise SchemaError(msg) from exc


def _parse_yaml(text: str, name: str) -> object:
    try:
        return yaml.safe_load(text)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}: " if mark is not None else ""
        msg = f"{name}: not valid YAML ({where}{exc.problem or exc.context or 'parse error'})"
        raise SchemaError(msg) from exc
    except yaml.YAMLError as exc:
        msg = f"{name}: not valid YAML ({type(exc).__name__})"
        raise SchemaError(msg) from exc
    except RecursionError as exc:
        msg = f"{name}: nested more than {MAX_DEPTH} levels"
        raise SchemaError(msg) from exc


def _check_document(data: object, name: str) -> dict[str, object]:
    """Check the top level is a mapping, keys are strings, floats finite and the size bounded."""
    if not isinstance(data, dict):
        found = "nothing" if data is None else type(data).__name__
        msg = f"{name}: the top level must be a mapping (an object), found {found}"
        raise SchemaError(msg)
    nodes = 0
    stack: list[tuple[object, int]] = [(data, 1)]
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES:
            msg = f"{name}: document holds more than {MAX_NODES} values"
            raise SchemaError(msg)
        if depth > MAX_DEPTH:
            msg = f"{name}: nested more than {MAX_DEPTH} levels"
            raise SchemaError(msg)
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    msg = f"{name}: every key must be a string, found {type(key).__name__}"
                    raise SchemaError(msg)
                stack.append((item, depth + 1))
        elif isinstance(value, list | tuple | set | frozenset):
            stack.extend((item, depth + 1) for item in value)
        elif isinstance(value, float) and not math.isfinite(value):
            msg = f"{name}: numbers must be finite"
            raise SchemaError(msg)
    return data


def _format_errors(exc: ValidationError) -> str:
    """Summarise a ValidationError as ``field: message`` items, without the input values."""
    items = []
    for error in exc.errors(include_url=False, include_input=False, include_context=False):
        where = ".".join(str(part) for part in error["loc"]) or "<top level>"
        items.append(f"{where}: {error['msg'][:300]}")
    shown = items[:MAX_ERRORS_SHOWN]
    if len(items) > MAX_ERRORS_SHOWN:
        shown.append(f"and {len(items) - MAX_ERRORS_SHOWN} more")
    return "; ".join(shown)


def _validate[M: BaseModel](model: type[M], data: dict[str, object], name: str) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        msg = f"{name}: does not match the {model.__name__} format ({_format_errors(exc)})"
        raise SchemaError(msg) from exc
    except RecursionError as exc:  # pragma: no cover - blocked earlier by MAX_DEPTH
        msg = f"{name}: nested too deeply"
        raise SchemaError(msg) from exc


def _load_json[M: BaseModel](path: Path, model: type[M]) -> M:
    name = path.as_posix()
    data = _check_document(_parse_json(_read_text(path, (".json",)), name), name)
    return _validate(model, data, name)


def _load_yaml[M: BaseModel](path: Path, model: type[M]) -> M:
    name = path.as_posix()
    data = _check_document(_parse_yaml(_read_text(path, (".yaml",)), name), name)
    return _validate(model, data, name)


def load_inventory(path: Path) -> Inventory:
    """Load and validate an ``inventory_old.json`` or ``inventory_new.json``.

    Args:
        path: Path to a ``.json`` file.

    Returns:
        The validated inventory.

    Raises:
        SchemaError: If the file cannot be read, is too large, is not valid JSON, or does not match
            :class:`Inventory`.
    """
    return _load_json(path, Inventory)


def load_rules(path: Path) -> RulesFile:
    """Load and validate a ``rules.yaml`` (YAML parsed only with :func:`yaml.safe_load`).

    Args:
        path: Path to a ``.yaml`` file.

    Returns:
        The validated rules file.

    Raises:
        SchemaError: If the file cannot be read, is too large, is not valid YAML (including unsafe
            tags such as ``!!python/object``), or does not match :class:`RulesFile`.
    """
    return _load_yaml(path, RulesFile)


def load_case(path: Path) -> CaseSpec:
    """Load and validate a ``case.yaml`` (YAML parsed only with :func:`yaml.safe_load`).

    Args:
        path: Path to a ``.yaml`` file.

    Returns:
        The validated case.

    Raises:
        SchemaError: If the file cannot be read, is too large, is not valid YAML, or does not match
            :class:`CaseSpec`.
    """
    return _load_yaml(path, CaseSpec)


def load_result(path: Path) -> Result:
    """Load and validate a ``result.json``.

    Args:
        path: Path to a ``.json`` file.

    Returns:
        The validated result.

    Raises:
        SchemaError: If the file cannot be read, is too large, is not valid JSON, or does not match
            :class:`Result`.
    """
    return _load_json(path, Result)


def json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return the JSON Schema (Draft 2020-12) of a format model, as exported to ``docs/schemas/``.

    Args:
        model: One of :class:`Inventory`, :class:`RulesFile`, :class:`CaseSpec`, :class:`Result`.

    Returns:
        The schema with ``$schema`` set. Cross-field rules are only in the Pydantic model.
    """
    schema = model.model_json_schema(mode="validation")
    schema["$schema"] = _JSON_SCHEMA_DIALECT
    schema["$comment"] = (
        "Generated by tools/export_schemas.py from changetwin/schema.py; do not edit. "
        "Cross-field rules are enforced only by the Pydantic models."
    )
    return schema
