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
    "MAX_NODES",
    "RESULT_VOLATILE_FIELDS",
    "RULE_IDS",
    "ZONE_PATTERN",
    "App",
    "BatfishFacts",
    "CaseSpec",
    "Category",
    "ChangeType",
    "CheckStatus",
    "Checks",
    "ConfigWarning",
    "Disposition",
    "Expect",
    "Inventory",
    "Link",
    "Member",
    "Priority",
    "Result",
    "ResultBody",
    "Rule",
    "RuleId",
    "RuleResult",
    "RulesFile",
    "Snapshot",
    "ToolVersions",
    "Topology",
    "Verdict",
    "Workflow",
    "Zone",
    "check_result_against_case",
    "check_result_against_rules",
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
_GIT_COMMIT_PATTERN: Final = r"^[0-9a-f]{7,40}$"
_DIGEST_PATTERN: Final = r"^sha256:[0-9a-f]{64}$"
_VERSION_PATTERN: Final = r"^[0-9]+(\.[0-9]+){1,3}$"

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
    if entry.priority is not None and (
        workflow != Workflow.CHANGETWIN or entry.verdict != Verdict.FAIL
    ):
        problems.append(f"{where}: priority is set only for a changetwin FAIL")
    return problems


class ResultBody(_Model):
    """A result without its volatile fields: the shape of a golden file (``tests/golden/``).

    Attributes:
        case_id: Case id (dataset id or an upload id matching :data:`ID_PATTERN`).
        workflow: Which workflow produced the result.
        change_type: ACL, ROUTE or MIXED (ADR 0004).
        tool_versions: Batfish image digest and pybatfish version.
        rules: One entry per rule, R1 to R6 in order.
    """

    case_id: Identifier
    workflow: Workflow
    change_type: ChangeType
    tool_versions: ToolVersions
    rules: tuple[RuleResult, ...] = Field(min_length=len(RULE_IDS), max_length=len(RULE_IDS))

    @model_validator(mode="after")
    def _consistent(self) -> ResultBody:
        problems: list[str] = []
        ids = tuple(entry.rule for entry in self.rules)
        if ids != RULE_IDS:
            problems.append(f"rules must be R1 to R6 in order, found {_join(ids)}")
        for entry in self.rules:
            problems.extend(_workflow_problems(self.workflow, entry))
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
