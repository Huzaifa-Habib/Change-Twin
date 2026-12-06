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
:func:`check_result_complete` checks that a ``changetwin`` result has every Phase 2 section.

Phase 2 added to :class:`Result`, for the ``changetwin`` workflow only: ``rules[*].root_cause``
(:class:`RootCause`, ADRs 0006, 0009 and 0012), ``rules[*].dependency_coverage``
(:class:`DependencyCoverage`, ADR 0013 item 8), ``rollback`` (:class:`Rollback`, ADR 0013 item 4),
``unintended_impact`` (:class:`UnintendedImpact`, ADR 0007) and ``lint`` (:class:`LintFinding`,
ADR 0013 item 9). Each may be left out, so results written before Phase 2 still load.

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
    "MAX_FILE_BYTES",
    "MAX_FIX_LINES",
    "MAX_IMPACT_FLOWS",
    "MAX_NODES",
    "MAX_PATH_HOPS",
    "RESULT_VOLATILE_FIELDS",
    "RULE_IDS",
    "ZONE_PATTERN",
    "App",
    "BatfishFacts",
    "BlockCoverage",
    "BlockRef",
    "CaseSpec",
    "Category",
    "ChangeType",
    "CheckStatus",
    "Checks",
    "ConfigWarning",
    "DependencyCoverage",
    "DeviceCoverage",
    "Disposition",
    "Expect",
    "FixAction",
    "FixStatus",
    "FixSuggestion",
    "Flow",
    "ImpactDirection",
    "ImpactFlow",
    "ImpactGroup",
    "ImpactStatus",
    "Inventory",
    "LineChange",
    "Link",
    "LinkCoverage",
    "LintCode",
    "LintFinding",
    "Member",
    "Priority",
    "ResponsibleKind",
    "ResponsibleLine",
    "Result",
    "ResultBody",
    "Rollback",
    "RollbackRule",
    "RollbackStatus",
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
    "Verdict",
    "Workflow",
    "Zone",
    "check_result_against_case",
    "check_result_against_rules",
    "check_result_complete",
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
    r"^(T[1-3])-(ACL|RTE|INC-DEV|INC-LNK|INC-CMD|SAFE-UW|SAFE)-[0-9]{2}$"
)
"""Dataset case ids (PROJECT_SPEC section 7), e.g. ``T1-ACL-01`` or ``T1-SAFE-UW-02``."""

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
        id: Case id such as ``T1-INC-DEV-01``; its prefix must match ``topology`` and ``category``.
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
        # The field pattern guarantees the shape "Tn-<code>-NN".
        id_topology, id_code = self.id[:2], self.id[3:-3]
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
    """Check where ``root_cause`` and ``dependency_coverage`` may appear (ADRs 0012, 0013)."""
    where = f"rule {entry.rule}"
    problems: list[str] = []
    changetwin_fail = workflow == Workflow.CHANGETWIN and entry.verdict == Verdict.FAIL
    if changetwin_fail and entry.root_cause is None:
        problems.append(f"{where}: a changetwin FAIL needs a root_cause (ADR 0012)")
    if entry.root_cause is not None and not changetwin_fail:
        problems.append(f"{where}: root_cause is set only for a changetwin FAIL")
    coverage = entry.dependency_coverage
    if coverage is not None:
        if workflow != Workflow.CHANGETWIN:
            problems.append(f"{where}: dependency_coverage is set only in the changetwin workflow")
        elif entry.verdict != Verdict.UNKNOWN and coverage.ratio != 1:
            problems.append(f"{where}: {entry.verdict} needs dependency_coverage ratio 1")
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


_CHANGETWIN_ONLY_FIELDS: Final = ("rollback", "unintended_impact", "lint")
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

    The last three are set only in the ``changetwin`` workflow and are ``None`` (or left out) in
    the baseline workflows and in results from before Phase 2, so older results still load.
    :func:`check_result_complete` checks that a ``changetwin`` result has all of them.
    """

    case_id: Identifier
    workflow: Workflow
    change_type: ChangeType
    tool_versions: ToolVersions
    rules: tuple[RuleResult, ...] = Field(min_length=len(RULE_IDS), max_length=len(RULE_IDS))
    rollback: Rollback | None = None
    unintended_impact: UnintendedImpact | None = None
    lint: tuple[LintFinding, ...] | None = Field(default=None, max_length=1000)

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
        if self.lint is not None and not _strictly_increasing(
            [finding.sort_key() for finding in self.lint]
        ):
            problems.append("lint must be sorted and listed once each")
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
    missing = [field for field in _CHANGETWIN_ONLY_FIELDS if getattr(result, field) is None]
    missing.extend(
        f"rules[{index}].dependency_coverage"
        for index, entry in enumerate(result.rules)
        if entry.dependency_coverage is None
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
