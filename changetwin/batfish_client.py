"""Batfish client (module M2): typed facts about the old and new snapshots of a change.

The module answers the PROJECT_SPEC section 6 questions for both snapshots of a case and returns
them as frozen dataclasses (:class:`CaseFacts`). It has three layers, kept apart on purpose:

1. **Pure answer parsing** (:func:`parse_file_status`, :func:`parse_init_issues`,
   :func:`parse_parse_warnings`, :func:`parse_layer3_edges`, :func:`parse_undefined_references`,
   :func:`parse_reachability`, :func:`parse_differential`, :func:`parse_test_filters`,
   :func:`parse_filter_line_reachability`). Each takes a raw answer, the JSON dict
   the Batfish service sent (the same shape ``tools/evidence.py`` saves under ``evidence/``),
   checks its status and the column names measured in ``docs/batfish_notes.md``, and raises
   :class:`~changetwin.errors.BatfishAnswerError` for anything else. It never guesses a value.
2. **Orchestration** (:func:`collect_case_facts`, :func:`load_evidence_facts`): which questions
   are asked of which snapshot, against a :class:`BatfishBackend`. No pybatfish here either, so
   the same code runs on the saved demo evidence in unit tests.
3. **The Batfish I/O edge** (:class:`PybatfishBackend`, :class:`BatfishClient`,
   :class:`LiveCase`, :func:`temporary_network`). :meth:`BatfishClient.open_case` keeps the
   network open while the pipeline (M3) asks the follow-up questions of one case:
   ``testFilters`` for the root cause (experiment 8) and ``filterLineReachability`` for the ACL
   lint (experiment 10, issue #80). Only this layer imports pybatfish, and only inside its functions
   (through :func:`importlib.import_module`, so ``mypy --strict`` passes with and without
   pybatfish installed), so the rest of the package works without the ``integration`` group.
   Every run uses its own network ``<prefix>-<12 hex digits>`` that is deleted when the run
   ends, also on failure (``docs/batfish_notes.md``, "Per-run network names").

Behaviour this module relies on, each measured and recorded in ``docs/batfish_notes.md``:
``reachability`` returns example flows, so an ALLOW rule holds when there is no ``FAILURE`` row
(experiment 4); a missing device file is not a parse failure (experiment 5); the
``differentialReachability`` columns (experiment 6); the ``undefinedReferences`` columns
(experiment 3); and the zone bound of the impact query, one question per source zone
(experiment 9). The client computes **no verdict**: the gate and the verdict are M3 (``gate.py``,
``verdict.py``).

Example:
    Start Batfish with ``docker compose up -d``, then::

        from pathlib import Path
        from changetwin.batfish_client import BatfishClient, CaseInput, rule_packets
        from changetwin.schema import load_inventory, load_rules

        case = Path("cases/demo/case1")
        rules = load_rules(case / "rules.yaml")
        old_inv = load_inventory(case / "inventory_old.json")
        new_inv = load_inventory(case / "inventory_new.json")
        facts = BatfishClient().collect(
            CaseInput(
                case / "old",
                case / "new",
                rule_packets(rules, old_inv),
                rule_packets(rules, new_inv),
            )
        )
        facts.new.rule("R1").failure_dispositions   # ('INSUFFICIENT_INFO',)
"""

from __future__ import annotations

import importlib
import ipaddress
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

from changetwin.errors import BatfishAnswerError, BatfishInputError, BatfishServiceError
from changetwin.schema import Inventory, RulesFile

__all__ = [
    "ACTIONS",
    "DEFAULT_HOST",
    "DEFAULT_NETWORK_PREFIX",
    "DEFAULT_PORT",
    "EXPECTED_COLUMNS",
    "SUCCESS_DISPOSITIONS",
    "TABLE_QUESTIONS",
    "BatfishBackend",
    "BatfishClient",
    "BatfishVersions",
    "CaseFacts",
    "CaseInput",
    "DifferentialFlow",
    "FileStatus",
    "FilterMatch",
    "Flow",
    "FlowTraces",
    "Hop",
    "InitIssue",
    "InterfaceRef",
    "Layer3Edge",
    "LiveCase",
    "PacketSpec",
    "ParseWarning",
    "PybatfishBackend",
    "Route",
    "RuleDifferential",
    "RuleReachability",
    "SnapshotFacts",
    "SourceLines",
    "Step",
    "Trace",
    "UndefinedReference",
    "check_snapshot_dir",
    "collect_case_facts",
    "load_evidence_facts",
    "parse_differential",
    "parse_file_status",
    "parse_filter_line_reachability",
    "parse_init_issues",
    "parse_layer3_edges",
    "parse_parse_warnings",
    "parse_reachability",
    "parse_test_filters",
    "parse_undefined_references",
    "rule_packets",
    "temporary_network",
    "unique_network_name",
    "zone_packets",
    "zones_touched",
]

LOGGER = logging.getLogger("changetwin.batfish_client")

DEFAULT_HOST: Final = "127.0.0.1"
DEFAULT_PORT: Final = 9996
DEFAULT_NETWORK_PREFIX: Final = "changetwin-run"
NETWORK_PREFIX_PATTERN: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")
NETWORK_SUFFIX_LENGTH: Final = 12
SNAPSHOT_NAMES: Final = ("old", "new")
CONFIG_SUFFIXES: Final = frozenset({".cfg", ".txt"})
MAX_EVIDENCE_BYTES: Final = 16 * 1024 * 1024

ACTIONS: Final = ("SUCCESS", "FAILURE")
"""The two ``reachability`` action sets asked for every rule (PROJECT_SPEC section 6)."""

SUCCESS_DISPOSITIONS: Final = frozenset({"ACCEPTED", "DELIVERED_TO_SUBNET", "EXITS_NETWORK"})
"""Batfish's ``SUCCESS`` disposition set (the dispositions seen with ``actions=SUCCESS``)."""

TABLE_QUESTIONS: Final = (
    "fileParseStatus",
    "initIssues",
    "parseWarning",
    "layer3Edges",
    "undefinedReferences",
)
"""The parameterless questions asked of each snapshot."""

EXPECTED_COLUMNS: Final[Mapping[str, frozenset[str]]] = {
    "fileParseStatus": frozenset({"File_Name", "Status", "File_Format", "Nodes"}),
    "initIssues": frozenset(
        {"Nodes", "Source_Lines", "Type", "Details", "Line_Text", "Parser_Context"}
    ),
    "parseWarning": frozenset({"Filename", "Line", "Text", "Parser_Context", "Comment"}),
    "layer3Edges": frozenset({"Interface", "IPs", "Remote_Interface", "Remote_IPs"}),
    "undefinedReferences": frozenset({"File_Name", "Struct_Type", "Ref_Name", "Context", "Lines"}),
    "reachability": frozenset({"Flow", "Traces", "TraceCount"}),
    "differentialReachability": frozenset(
        {
            "Flow",
            "Snapshot_Traces",
            "Snapshot_TraceCount",
            "Reference_Traces",
            "Reference_TraceCount",
        }
    ),
    "testFilters": frozenset({"Node", "Filter_Name", "Flow", "Action", "Line_Content", "Trace"}),
    "filterLineReachability": frozenset(
        {
            "Sources",
            "Unreachable_Line",
            "Unreachable_Line_Action",
            "Blocking_Lines",
            "Different_Action",
            "Reason",
            "Additional_Info",
        }
    ),
}
"""The columns each question returned on the pinned image (``docs/batfish_notes.md``)."""

FILTER_ACTIONS: Final = frozenset({"PERMIT", "DENY"})
"""The ``testFilters`` ``Action`` values measured in experiments 7 and 8."""

_RULE_FILE = re.compile(r"^(R[0-9]{1,2})-(SUCCESS|FAILURE)\.json$")


# ------------------------------------------------------------------ typed facts


@dataclass(frozen=True)
class SourceLines:
    """A Batfish ``FileLines`` value: a file and 1-based line numbers in it.

    Attributes:
        file: The file name as Batfish gives it, for example ``configs/edge.cfg``.
        lines: The 1-based line numbers.
    """

    file: str
    lines: tuple[int, ...]


@dataclass(frozen=True)
class FileStatus:
    """One ``fileParseStatus`` row.

    Attributes:
        file: ``File_Name``.
        status: ``Status``, for example ``PASSED`` or ``PARTIALLY_UNRECOGNIZED``.
        file_format: ``File_Format``.
        nodes: The node names in ``Nodes``.
    """

    file: str
    status: str
    file_format: str
    nodes: tuple[str, ...]


@dataclass(frozen=True)
class InitIssue:
    """One ``initIssues`` row.

    Attributes:
        nodes: ``Nodes`` (empty when Batfish gives none).
        source_lines: ``Source_Lines``.
        type: ``Type``, for example ``Parse warning``.
        details: ``Details``.
        line_text: ``Line_Text`` (untrusted config text).
        parser_context: ``Parser_Context``.
    """

    nodes: tuple[str, ...]
    source_lines: tuple[SourceLines, ...]
    type: str
    details: str
    line_text: str
    parser_context: str


@dataclass(frozen=True)
class ParseWarning:
    """One ``parseWarning`` row.

    Attributes:
        file: ``Filename``.
        line: ``Line``, the 1-based file line (experiment 2).
        text: ``Text`` (untrusted config text).
        parser_context: ``Parser_Context``.
        comment: ``Comment``.
    """

    file: str
    line: int
    text: str
    parser_context: str
    comment: str


@dataclass(frozen=True)
class InterfaceRef:
    """A node and one of its interfaces.

    Attributes:
        node: The node (host) name.
        interface: The interface name.
    """

    node: str
    interface: str


@dataclass(frozen=True)
class Layer3Edge:
    """One directed ``layer3Edges`` row.

    Attributes:
        interface: ``Interface``.
        ips: ``IPs``.
        remote_interface: ``Remote_Interface``.
        remote_ips: ``Remote_IPs``.
    """

    interface: InterfaceRef
    ips: tuple[str, ...]
    remote_interface: InterfaceRef
    remote_ips: tuple[str, ...]


@dataclass(frozen=True)
class UndefinedReference:
    """One ``undefinedReferences`` row (columns confirmed in experiment 3).

    Attributes:
        file: ``File_Name``.
        struct_type: ``Struct_Type``, for example ``ipv4 acl``.
        ref_name: ``Ref_Name``.
        context: ``Context``.
        lines: ``Lines``.
    """

    file: str
    struct_type: str
    ref_name: str
    context: str
    lines: SourceLines


@dataclass(frozen=True)
class Flow:
    """A Batfish flow (the example packet of a row).

    Attributes:
        ingress_node: The node where the flow starts.
        ingress_interface: The interface it enters, or ``None``.
        src_ip: The source address.
        dst_ip: The destination address.
        ip_protocol: The IP protocol, for example ``TCP``.
        src_port: The source port, or ``None``.
        dst_port: The destination port, or ``None``.
        icmp_type: The ICMP type, or ``None``.
        icmp_code: The ICMP code, or ``None``.
    """

    ingress_node: str
    ingress_interface: str | None
    src_ip: str
    dst_ip: str
    ip_protocol: str
    src_port: int | None
    dst_port: int | None
    icmp_type: int | None
    icmp_code: int | None


@dataclass(frozen=True)
class Route:
    """A route named by a ``Routing`` step.

    Attributes:
        protocol: ``static``, ``connected``, ``ospf`` and so on.
        network: The prefix, for example ``10.1.200.0/24``.
        next_hop: ``ip 10.1.255.6``, ``interface GigabitEthernet0/1`` or ``discard`` (``Null0``).
    """

    protocol: str
    network: str
    next_hop: str


@dataclass(frozen=True)
class Step:
    """One step of a trace hop.

    Attributes:
        type: The step type, for example ``Filter`` or ``Routing``.
        action: The step action, for example ``PERMITTED``, ``DENIED``, ``FORWARDED``.
        interface: The interface entered or left, for interface steps; otherwise ``None``.
        filter: The ACL name, for ``Filter`` steps; otherwise ``None``.
        filter_type: ``INGRESS_FILTER``, ``EGRESS_FILTER`` and so on, for ``Filter`` steps.
        routes: The routes used, for ``Routing`` steps.
    """

    type: str
    action: str
    interface: str | None = None
    filter: str | None = None
    filter_type: str | None = None
    routes: tuple[Route, ...] = ()


@dataclass(frozen=True)
class Hop:
    """One device on a trace.

    Attributes:
        node: The node name.
        steps: The steps, in order.
    """

    node: str
    steps: tuple[Step, ...]

    @property
    def in_interface(self) -> str | None:
        """The interface the packet entered on, from the ``EnterInputInterface`` step."""
        return next((s.interface for s in self.steps if s.type == "EnterInputInterface"), None)

    @property
    def out_interface(self) -> str | None:
        """The interface the packet left on, from the ``ExitOutputInterface`` step."""
        return next((s.interface for s in self.steps if s.type == "ExitOutputInterface"), None)


@dataclass(frozen=True)
class Trace:
    """One trace: a disposition and the hops (one per device visited).

    Attributes:
        disposition: For example ``DENIED_IN`` or ``DELIVERED_TO_SUBNET``.
        hops: The hops in path order.
    """

    disposition: str
    hops: tuple[Hop, ...]

    @property
    def nodes(self) -> tuple[str, ...]:
        """The node of each hop, in order."""
        return tuple(hop.node for hop in self.hops)


@dataclass(frozen=True)
class FlowTraces:
    """One ``reachability`` row.

    Attributes:
        flow: The example flow.
        traces: Every trace of the flow (one per path).
        trace_count: ``TraceCount`` as returned.
    """

    flow: Flow
    traces: tuple[Trace, ...]
    trace_count: int


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    """Return the values sorted, each once (pure)."""
    return tuple(sorted(set(values)))


@dataclass(frozen=True)
class RuleReachability:
    """``reachability`` for one rule on one snapshot, with ``actions=SUCCESS`` and ``FAILURE``.

    Attributes:
        rule: The rule id.
        success: The rows returned with ``actions=SUCCESS``.
        failure: The rows returned with ``actions=FAILURE``.
    """

    rule: str
    success: tuple[FlowTraces, ...]
    failure: tuple[FlowTraces, ...]

    @property
    def success_dispositions(self) -> tuple[str, ...]:
        """Every trace disposition of the SUCCESS rows, sorted, each once."""
        return _unique(t.disposition for row in self.success for t in row.traces)

    @property
    def failure_dispositions(self) -> tuple[str, ...]:
        """Every trace disposition of the FAILURE rows, sorted, each once."""
        return _unique(t.disposition for row in self.failure for t in row.traces)

    @property
    def dispositions(self) -> tuple[str, ...]:
        """Every trace disposition of both runs, sorted, each once."""
        return _unique((*self.success_dispositions, *self.failure_dispositions))

    @property
    def traces(self) -> tuple[Trace, ...]:
        """Every trace of both runs, SUCCESS first, in row order."""
        return tuple(t for row in (*self.success, *self.failure) for t in row.traces)


@dataclass(frozen=True)
class DifferentialFlow:
    """One ``differentialReachability`` row: a flow whose outcome differs.

    Attributes:
        flow: The example flow.
        snapshot_traces: Its traces in the new snapshot.
        snapshot_trace_count: ``Snapshot_TraceCount``.
        reference_traces: Its traces in the reference (old) snapshot.
        reference_trace_count: ``Reference_TraceCount``.
    """

    flow: Flow
    snapshot_traces: tuple[Trace, ...]
    snapshot_trace_count: int
    reference_traces: tuple[Trace, ...]
    reference_trace_count: int


@dataclass(frozen=True)
class RuleDifferential:
    """``differentialReachability`` (new against old) for one set of packets.

    Attributes:
        name: The rule id, or the source zone name for the impact query.
        flows: The changed example flows.
    """

    name: str
    flows: tuple[DifferentialFlow, ...]

    @property
    def changed_flows(self) -> int:
        """The number of changed example flows (rows, not packets: experiment 6)."""
        return len(self.flows)


@dataclass(frozen=True)
class FilterMatch:
    """One ``testFilters`` row: what an ACL did with one flow, and the line that matched.

    Experiments 7 and 8 (``docs/batfish_notes.md``) measured the columns ``Node, Filter_Name, Flow,
    Action, Line_Content, Trace``; ``Trace`` holds a ``vendorStructureId`` with the config file
    (``configs/edge.cfg``) but no line number.

    Attributes:
        action: ``PERMIT`` or ``DENY``.
        line_content: The matching ACL line as Batfish prints it
            (``5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443``), or ``None``.
        filename: The config file named by the trace's ``vendorStructureId``, or ``None``.
    """

    action: str
    line_content: str | None
    filename: str | None


@dataclass(frozen=True)
class SnapshotFacts:
    """Every PROJECT_SPEC section 6 fact about one snapshot.

    Attributes:
        snapshot: ``old`` or ``new``.
        files: ``fileParseStatus``.
        init_issues: ``initIssues``.
        parse_warnings: ``parseWarning``.
        layer3_edges: ``layer3Edges``.
        undefined_references: ``undefinedReferences``.
        reachability: One entry per rule, in rule order.
    """

    snapshot: str
    files: tuple[FileStatus, ...]
    init_issues: tuple[InitIssue, ...]
    parse_warnings: tuple[ParseWarning, ...]
    layer3_edges: tuple[Layer3Edge, ...]
    undefined_references: tuple[UndefinedReference, ...]
    reachability: tuple[RuleReachability, ...]

    def rule(self, rule_id: str) -> RuleReachability:
        """Return the reachability facts of one rule.

        Args:
            rule_id: The rule id, for example ``R1``.

        Returns:
            The rule's facts.

        Raises:
            KeyError: If the rule was not asked.
        """
        for item in self.reachability:
            if item.rule == rule_id:
                return item
        raise KeyError(rule_id)

    @property
    def nodes(self) -> tuple[str, ...]:
        """Every node named in ``fileParseStatus``, sorted, each once."""
        return _unique(node for row in self.files for node in row.nodes)


@dataclass(frozen=True)
class BatfishVersions:
    """The versions that produced the facts.

    Attributes:
        batfish: The Batfish service version.
        batfish_api: Its API version.
        pybatfish: The pybatfish version.
    """

    batfish: str
    batfish_api: str
    pybatfish: str


@dataclass(frozen=True)
class CaseFacts:
    """The facts of both snapshots of a case.

    Attributes:
        old: The old snapshot.
        new: The new snapshot.
        differential: ``differentialReachability`` (new against old) per rule, in rule order.
        versions: The versions that produced the facts.
        impact: The zone-bounded impact query (ADR 0007), one entry per source zone, or
            ``None`` when it was not asked.
    """

    old: SnapshotFacts
    new: SnapshotFacts
    differential: tuple[RuleDifferential, ...]
    versions: BatfishVersions
    impact: tuple[RuleDifferential, ...] | None = field(default=None)

    def snapshot(self, name: str) -> SnapshotFacts:
        """Return ``old`` or ``new``.

        Args:
            name: ``old`` or ``new``.

        Returns:
            The snapshot's facts.

        Raises:
            KeyError: For any other name.
        """
        if name == "old":
            return self.old
        if name == "new":
            return self.new
        raise KeyError(name)

    def rule_differential(self, rule_id: str) -> RuleDifferential:
        """Return the ``differentialReachability`` facts of one rule.

        Args:
            rule_id: The rule id.

        Returns:
            The rule's changed flows.

        Raises:
            KeyError: If the rule was not asked.
        """
        for item in self.differential:
            if item.name == rule_id:
                return item
        raise KeyError(rule_id)


# ------------------------------------------------------------------ reading raw JSON (pure)


def _fail(where: str, what: str) -> BatfishAnswerError:
    """Build the error for a value that does not have the expected shape."""
    return BatfishAnswerError(f"{where}: {what}")


def _obj(value: object, where: str) -> Mapping[str, object]:
    """Return ``value`` as a JSON object, or raise."""
    if not isinstance(value, Mapping):
        raise _fail(where, f"expected an object, got {type(value).__name__}")
    return value


def _list(value: object, where: str, *, nullable: bool = False) -> list[object]:
    """Return ``value`` as a JSON list (``None`` as empty when ``nullable``), or raise."""
    if value is None and nullable:
        return []
    if not isinstance(value, list):
        raise _fail(where, f"expected a list, got {type(value).__name__}")
    return value


def _str(value: object, where: str) -> str:
    """Return ``value`` as a string, or raise."""
    if not isinstance(value, str):
        raise _fail(where, f"expected text, got {type(value).__name__}")
    return value


def _opt_str(value: object, where: str) -> str | None:
    """Return ``value`` as a string or ``None``, or raise."""
    return None if value is None else _str(value, where)


def _int(value: object, where: str) -> int:
    """Return ``value`` as an integer (``bool`` is refused), or raise."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(where, f"expected an integer, got {type(value).__name__}")
    return value


def _opt_int(value: object, where: str) -> int | None:
    """Return ``value`` as an integer or ``None``, or raise."""
    return None if value is None else _int(value, where)


def _strs(value: object, where: str, *, nullable: bool = False) -> tuple[str, ...]:
    """Return a JSON list of strings as a tuple, or raise."""
    items = _list(value, where, nullable=nullable)
    return tuple(_str(item, f"{where}[{index}]") for index, item in enumerate(items))


def _node_name(value: object, where: str) -> str:
    """Return a node given as text or as ``{"name": ...}``, or raise."""
    if isinstance(value, str):
        return value
    return _str(_obj(value, where).get("name"), f"{where}.name")


def _table(answer: object, question: str) -> list[Mapping[str, object]]:
    """Check a raw table answer and return its rows.

    The answer must have status ``SUCCESS``, one answer element, the columns of
    :data:`EXPECTED_COLUMNS` and a list of row objects.

    Args:
        answer: The raw answer.
        question: The question name (a key of :data:`EXPECTED_COLUMNS`).

    Returns:
        The rows.

    Raises:
        BatfishAnswerError: If any of the above does not hold.
    """
    root = _obj(answer, question)
    status = root.get("status")
    if status != "SUCCESS":
        raise _fail(question, f"answer status is {status!r}, not 'SUCCESS'")
    elements = _list(root.get("answerElements"), f"{question}.answerElements")
    if not elements:
        raise _fail(question, "answer has no answer element")
    element = _obj(elements[0], f"{question}.answerElements[0]")
    metadata = _obj(element.get("metadata"), f"{question}.metadata")
    columns = _list(metadata.get("columnMetadata"), f"{question}.columnMetadata")
    names = frozenset(
        _str(_obj(column, f"{question}.columnMetadata").get("name"), f"{question}.column")
        for column in columns
    )
    expected = EXPECTED_COLUMNS[question]
    if names != expected:
        missing = sorted(expected - names)
        extra = sorted(names - expected)
        raise _fail(
            question, f"columns differ from the measured ones: missing {missing}, extra {extra}"
        )
    rows = _list(element.get("rows"), f"{question}.rows")
    return [_obj(row, f"{question}.rows[{index}]") for index, row in enumerate(rows)]


def _source_lines(value: object, where: str) -> SourceLines:
    """Parse a ``FileLines`` value."""
    data = _obj(value, where)
    lines = _list(data.get("lines"), f"{where}.lines")
    return SourceLines(
        file=_str(data.get("filename"), f"{where}.filename"),
        lines=tuple(_int(line, f"{where}.lines[{i}]") for i, line in enumerate(lines)),
    )


def _interface(value: object, where: str) -> InterfaceRef:
    """Parse an ``Interface`` value (``{"hostname": ..., "interface": ...}``)."""
    data = _obj(value, where)
    return InterfaceRef(
        node=_str(data.get("hostname"), f"{where}.hostname"),
        interface=_str(data.get("interface"), f"{where}.interface"),
    )


def parse_file_status(answer: object) -> tuple[FileStatus, ...]:
    """Parse a raw ``fileParseStatus`` answer (pure).

    Args:
        answer: The raw answer.

    Returns:
        One entry per row, in row order.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = "fileParseStatus"
    return tuple(
        FileStatus(
            file=_str(row.get("File_Name"), f"{where}.File_Name"),
            status=_str(row.get("Status"), f"{where}.Status"),
            file_format=_str(row.get("File_Format"), f"{where}.File_Format"),
            nodes=tuple(
                _node_name(node, f"{where}.Nodes")
                for node in _list(row.get("Nodes"), f"{where}.Nodes", nullable=True)
            ),
        )
        for row in _table(answer, where)
    )


def parse_init_issues(answer: object) -> tuple[InitIssue, ...]:
    """Parse a raw ``initIssues`` answer (pure).

    Args:
        answer: The raw answer.

    Returns:
        One entry per row, in row order. ``Nodes`` may be ``null`` (seen in demo case 3).

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = "initIssues"
    return tuple(
        InitIssue(
            nodes=tuple(
                _node_name(node, f"{where}.Nodes")
                for node in _list(row.get("Nodes"), f"{where}.Nodes", nullable=True)
            ),
            source_lines=tuple(
                _source_lines(item, f"{where}.Source_Lines")
                for item in _list(row.get("Source_Lines"), f"{where}.Source_Lines", nullable=True)
            ),
            type=_str(row.get("Type"), f"{where}.Type"),
            details=_str(row.get("Details"), f"{where}.Details"),
            line_text=_opt_str(row.get("Line_Text"), f"{where}.Line_Text") or "",
            parser_context=_opt_str(row.get("Parser_Context"), f"{where}.Parser_Context") or "",
        )
        for row in _table(answer, where)
    )


def parse_parse_warnings(answer: object) -> tuple[ParseWarning, ...]:
    """Parse a raw ``parseWarning`` answer (pure).

    Args:
        answer: The raw answer.

    Returns:
        One entry per row, in row order.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = "parseWarning"
    return tuple(
        ParseWarning(
            file=_str(row.get("Filename"), f"{where}.Filename"),
            line=_int(row.get("Line"), f"{where}.Line"),
            text=_str(row.get("Text"), f"{where}.Text"),
            parser_context=_opt_str(row.get("Parser_Context"), f"{where}.Parser_Context") or "",
            comment=_opt_str(row.get("Comment"), f"{where}.Comment") or "",
        )
        for row in _table(answer, where)
    )


def parse_layer3_edges(answer: object) -> tuple[Layer3Edge, ...]:
    """Parse a raw ``layer3Edges`` answer (pure).

    Args:
        answer: The raw answer.

    Returns:
        One entry per directed edge, in row order.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = "layer3Edges"
    return tuple(
        Layer3Edge(
            interface=_interface(row.get("Interface"), f"{where}.Interface"),
            ips=_strs(row.get("IPs"), f"{where}.IPs", nullable=True),
            remote_interface=_interface(row.get("Remote_Interface"), f"{where}.Remote_Interface"),
            remote_ips=_strs(row.get("Remote_IPs"), f"{where}.Remote_IPs", nullable=True),
        )
        for row in _table(answer, where)
    )


def parse_undefined_references(answer: object) -> tuple[UndefinedReference, ...]:
    """Parse a raw ``undefinedReferences`` answer (pure).

    Args:
        answer: The raw answer.

    Returns:
        One entry per row, in row order.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = "undefinedReferences"
    return tuple(
        UndefinedReference(
            file=_str(row.get("File_Name"), f"{where}.File_Name"),
            struct_type=_str(row.get("Struct_Type"), f"{where}.Struct_Type"),
            ref_name=_str(row.get("Ref_Name"), f"{where}.Ref_Name"),
            context=_str(row.get("Context"), f"{where}.Context"),
            lines=_source_lines(row.get("Lines"), f"{where}.Lines"),
        )
        for row in _table(answer, where)
    )


def _flow(value: object, where: str) -> Flow:
    """Parse a raw ``Flow`` value."""
    data = _obj(value, where)
    return Flow(
        ingress_node=_str(data.get("ingressNode"), f"{where}.ingressNode"),
        ingress_interface=_opt_str(data.get("ingressInterface"), f"{where}.ingressInterface"),
        src_ip=_str(data.get("srcIp"), f"{where}.srcIp"),
        dst_ip=_str(data.get("dstIp"), f"{where}.dstIp"),
        ip_protocol=_str(data.get("ipProtocol"), f"{where}.ipProtocol"),
        src_port=_opt_int(data.get("srcPort"), f"{where}.srcPort"),
        dst_port=_opt_int(data.get("dstPort"), f"{where}.dstPort"),
        icmp_type=_opt_int(data.get("icmpType"), f"{where}.icmpType"),
        icmp_code=_opt_int(data.get("icmpCode"), f"{where}.icmpCode"),
    )


def _next_hop(route: Mapping[str, object], where: str) -> str:
    """Return a raw route's next hop as text (``ip 10.1.255.6``, ``discard``, ...)."""
    hop = route.get("nextHop")
    if hop is None:
        ip = _opt_str(route.get("nextHopIp"), f"{where}.nextHopIp")
        return f"ip {ip}" if ip else ""
    data = _obj(hop, f"{where}.nextHop")
    kind = _str(data.get("type"), f"{where}.nextHop.type")
    for key in ("ip", "interface", "vrf"):
        value = data.get(key)
        if value is not None:
            return f"{kind} {_str(value, f'{where}.nextHop.{key}')}"
    return kind


def _step(value: object, where: str) -> Step:
    """Parse one raw trace step."""
    data = _obj(value, where)
    kind = _str(data.get("type"), f"{where}.type")
    action = _str(data.get("action"), f"{where}.action")
    raw_detail = data.get("detail")
    detail = {} if raw_detail is None else _obj(raw_detail, f"{where}.detail")
    if kind == "Filter":
        return Step(
            kind,
            action,
            interface=_opt_str(detail.get("inputInterface"), f"{where}.inputInterface"),
            filter=_str(detail.get("filter"), f"{where}.filter"),
            filter_type=_opt_str(detail.get("type"), f"{where}.filterType"),
        )
    if kind == "Routing":
        routes = tuple(
            Route(
                protocol=_str(route.get("protocol"), f"{where}.routes.protocol"),
                network=_str(route.get("network"), f"{where}.routes.network"),
                next_hop=_next_hop(route, f"{where}.routes"),
            )
            for route in (
                _obj(item, f"{where}.routes")
                for item in _list(detail.get("routes"), f"{where}.routes", nullable=True)
            )
        )
        return Step(kind, action, routes=routes)
    for key in ("inputInterface", "outputInterface"):
        value = detail.get(key)
        if isinstance(value, Mapping):
            return Step(kind, action, interface=_interface(value, f"{where}.{key}").interface)
    return Step(kind, action)


def _trace(value: object, where: str) -> Trace:
    """Parse one raw trace."""
    data = _obj(value, where)
    hops: list[Hop] = []
    for index, raw_hop in enumerate(_list(data.get("hops"), f"{where}.hops")):
        hop_where = f"{where}.hops[{index}]"
        hop = _obj(raw_hop, hop_where)
        steps = _list(hop.get("steps"), f"{hop_where}.steps")
        hops.append(
            Hop(
                node=_node_name(hop.get("node"), f"{hop_where}.node"),
                steps=tuple(_step(step, f"{hop_where}.steps") for step in steps),
            )
        )
    return Trace(_str(data.get("disposition"), f"{where}.disposition"), tuple(hops))


def _traces(value: object, where: str) -> tuple[Trace, ...]:
    """Parse a raw list of traces."""
    return tuple(_trace(item, where) for item in _list(value, where, nullable=True))


def _reachability_rows(answer: object, where: str) -> tuple[FlowTraces, ...]:
    """Parse the rows of one raw ``reachability`` answer."""
    return tuple(
        FlowTraces(
            flow=_flow(row.get("Flow"), f"{where}.Flow"),
            traces=_traces(row.get("Traces"), f"{where}.Traces"),
            trace_count=_int(row.get("TraceCount"), f"{where}.TraceCount"),
        )
        for row in _table(answer, "reachability")
    )


def parse_reachability(rule: str, success: object, failure: object) -> RuleReachability:
    """Parse the two raw ``reachability`` answers of one rule (pure).

    Args:
        rule: The rule id.
        success: The raw answer asked with ``actions=SUCCESS``.
        failure: The raw answer asked with ``actions=FAILURE``.

    Returns:
        The rule's reachability facts.

    Raises:
        BatfishAnswerError: If either answer does not have the measured shape.
    """
    return RuleReachability(
        rule=rule,
        success=_reachability_rows(success, f"reachability {rule} SUCCESS"),
        failure=_reachability_rows(failure, f"reachability {rule} FAILURE"),
    )


def parse_differential(name: str, answer: object) -> RuleDifferential:
    """Parse a raw ``differentialReachability`` answer (pure).

    Args:
        name: The rule id (or source zone) the packets belong to.
        answer: The raw answer (new snapshot against the old one as the reference).

    Returns:
        The changed flows.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape.
    """
    where = f"differentialReachability {name}"
    return RuleDifferential(
        name=name,
        flows=tuple(
            DifferentialFlow(
                flow=_flow(row.get("Flow"), f"{where}.Flow"),
                snapshot_traces=_traces(row.get("Snapshot_Traces"), f"{where}.Snapshot_Traces"),
                snapshot_trace_count=_int(
                    row.get("Snapshot_TraceCount"), f"{where}.Snapshot_TraceCount"
                ),
                reference_traces=_traces(row.get("Reference_Traces"), f"{where}.Reference_Traces"),
                reference_trace_count=_int(
                    row.get("Reference_TraceCount"), f"{where}.Reference_TraceCount"
                ),
            )
            for row in _table(answer, "differentialReachability")
        ),
    )


def _vendor_filename(trace: object, where: str) -> str | None:
    """Return the first ``vendorStructureId.filename`` of a ``testFilters`` trace, or ``None``."""
    for index, item in enumerate(_list(trace, where, nullable=True)):
        element = _obj(item, f"{where}[{index}]").get("traceElement")
        if element is None:
            continue
        fragments = _obj(element, f"{where}[{index}].traceElement").get("fragments")
        for fragment in _list(fragments, f"{where}[{index}].fragments", nullable=True):
            vendor = _obj(fragment, f"{where}[{index}].fragment").get("vendorStructureId")
            if vendor is not None:
                data = _obj(vendor, f"{where}[{index}].vendorStructureId")
                return _str(data.get("filename"), f"{where}[{index}].filename")
    return None


def parse_test_filters(answer: object) -> FilterMatch | None:
    """Parse a ``testFilters`` answer asked for one node, one ACL and one flow.

    Args:
        answer: The raw answer.

    Returns:
        The single row, or ``None`` when Batfish returned no row.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape, has more than one row,
            or its ``Action`` is not ``PERMIT`` or ``DENY``.
    """
    rows = _table(answer, "testFilters")
    if not rows:
        return None
    if len(rows) > 1:
        raise _fail("testFilters", f"expected at most one row for one flow, got {len(rows)}")
    row = rows[0]
    action = _str(row.get("Action"), "testFilters.Action")
    if action not in FILTER_ACTIONS:
        raise _fail("testFilters.Action", f"unexpected action {action[:40]!r}")
    return FilterMatch(
        action=action,
        line_content=_opt_str(row.get("Line_Content"), "testFilters.Line_Content"),
        filename=_vendor_filename(row.get("Trace"), "testFilters.Trace"),
    )


def parse_filter_line_reachability(answer: object) -> tuple[Mapping[str, object], ...]:
    """Check a ``filterLineReachability`` answer and return its rows as plain JSON objects.

    Experiment 10 (``docs/batfish_notes.md``) measured the columns ``Sources, Unreachable_Line,
    Unreachable_Line_Action, Blocking_Lines, Different_Action, Reason, Additional_Info``. Only the
    envelope and the columns are checked here; the advisory lint (M1,
    ``changetwin.acl_lint.parse_unreachable_rows``) reads the row values strictly.

    Args:
        answer: The raw answer.

    Returns:
        The rows, in Batfish's order.

    Raises:
        BatfishAnswerError: If the answer does not have the measured shape (status, one answer
            element, the measured columns, a list of row objects).
    """
    return tuple(_table(answer, "filterLineReachability"))


def zones_touched(
    differential: RuleDifferential, inventories: Iterable[Inventory]
) -> tuple[str, ...]:
    """Return the zones whose subnet holds a changed flow's source or destination (pure).

    This is PROJECT_SPEC section 6's "number of zones those flows touch"; it uses the same rule as
    ``tools/evidence.py`` so the saved ``summary.txt`` and the engine agree.

    Args:
        differential: The changed flows.
        inventories: The inventories whose zones are matched (old and new).

    Returns:
        The zone names, sorted, each once.
    """
    zones = [
        (str(zone.name), ipaddress.ip_network(str(zone.cidr)))
        for inventory in inventories
        for zone in inventory.zones
    ]
    touched: set[str] = set()
    for item in differential.flows:
        for address in (item.flow.src_ip, item.flow.dst_ip):
            ip = ipaddress.ip_address(address)
            touched.update(name for name, network in zones if ip in network)
    return tuple(sorted(touched))


# ------------------------------------------------------------------ packets (pure)


@dataclass(frozen=True)
class PacketSpec:
    """The packets of one question: where they start and their header limits.

    Attributes:
        name: The rule id, or the source zone name for the impact query.
        start: The Batfish start location, ``@enter(node[interface])``.
        src_ips: The source addresses (comma-separated subnets).
        dst_ips: The destination addresses (comma-separated).
        applications: Batfish application names; empty means all traffic.
    """

    name: str
    start: str
    src_ips: str
    dst_ips: str
    applications: tuple[str, ...] = ()


def rule_packets(rules: RulesFile, inventory: Inventory) -> tuple[PacketSpec, ...]:
    """Build each rule's ``reachability`` packets from the snapshot's inventory (pure).

    The traffic enters the source zone's interface on the zone's device, with the zone's subnet as
    source; the destinations are the rule's ``dst_ips``; ``apps: []`` means all traffic. This is
    the rule ``tools/baseline_check.py`` uses, checked against experiment 4's T1 flows in the unit
    tests.

    Args:
        rules: The validated rules.
        inventory: The inventory of the snapshot the packets are for.

    Returns:
        One spec per rule, in rule order.

    Raises:
        BatfishInputError: If a rule's source zone is not in the inventory.
    """
    zones = {str(zone.name): zone for zone in inventory.zones}
    specs: list[PacketSpec] = []
    for rule in rules.rules:
        zone = zones.get(str(rule.src))
        if zone is None:
            raise BatfishInputError(f"{rule.id}: source zone {rule.src} is not in the inventory")
        specs.append(
            PacketSpec(
                name=str(rule.id),
                start=f"@enter({zone.device}[{zone.interface}])",
                src_ips=str(zone.cidr),
                dst_ips=",".join(str(ip) for ip in rule.dst_ips),
                applications=tuple(str(app) for app in rule.apps),
            )
        )
    return tuple(specs)


def zone_packets(inventory: Inventory) -> tuple[PacketSpec, ...]:
    """Build the ADR 0007 impact bound: one spec per source zone (pure).

    Each spec starts at its zone's interface with its zone's subnet as source and every zone
    subnet as destination. Experiment 9 showed that one joint question over every zone lets Batfish
    pick a source address of one zone entering at another zone's interface, so the zones are asked
    one by one.

    Args:
        inventory: The new snapshot's inventory.

    Returns:
        One spec per zone, in inventory order.
    """
    subnets = ",".join(str(zone.cidr) for zone in inventory.zones)
    return tuple(
        PacketSpec(
            name=str(zone.name),
            start=f"@enter({zone.device}[{zone.interface}])",
            src_ips=str(zone.cidr),
            dst_ips=subnets,
        )
        for zone in inventory.zones
    )


# ------------------------------------------------------------------ orchestration


class BatfishBackend(Protocol):
    """The Batfish questions the client asks; :class:`PybatfishBackend` is the real one."""

    def load_snapshot(self, folder: Path, name: str) -> None:
        """Load a checked snapshot folder under a name."""

    def table(self, question: str, snapshot: str) -> object:
        """Return the raw answer of one of :data:`TABLE_QUESTIONS`."""

    def reachability(self, snapshot: str, packets: PacketSpec, action: str) -> object:
        """Return the raw ``reachability`` answer for one set of packets and action."""

    def differential(self, snapshot: str, reference: str, packets: PacketSpec) -> object:
        """Return the raw ``differentialReachability`` answer for one set of packets."""

    def versions(self) -> BatfishVersions:
        """Return the service and pybatfish versions."""


def _snapshot_facts(
    backend: BatfishBackend, snapshot: str, packets: Sequence[PacketSpec]
) -> SnapshotFacts:
    """Ask every per-snapshot question and parse the answers."""
    return SnapshotFacts(
        snapshot=snapshot,
        files=parse_file_status(backend.table("fileParseStatus", snapshot)),
        init_issues=parse_init_issues(backend.table("initIssues", snapshot)),
        parse_warnings=parse_parse_warnings(backend.table("parseWarning", snapshot)),
        layer3_edges=parse_layer3_edges(backend.table("layer3Edges", snapshot)),
        undefined_references=parse_undefined_references(
            backend.table("undefinedReferences", snapshot)
        ),
        reachability=tuple(
            parse_reachability(
                spec.name,
                backend.reachability(snapshot, spec, "SUCCESS"),
                backend.reachability(snapshot, spec, "FAILURE"),
            )
            for spec in packets
        ),
    )


@dataclass(frozen=True)
class CaseInput:
    """What the client is asked about one case.

    Attributes:
        old_dir: The old snapshot folder (with ``configs/``).
        new_dir: The new snapshot folder.
        old_packets: The rules' packets from the old inventory (:func:`rule_packets`).
        new_packets: The rules' packets from the new inventory, same rules in the same order.
        impact_packets: The ADR 0007 bound (:func:`zone_packets`), or ``None`` to skip the impact
            query.
    """

    old_dir: Path
    new_dir: Path
    old_packets: tuple[PacketSpec, ...]
    new_packets: tuple[PacketSpec, ...]
    impact_packets: tuple[PacketSpec, ...] | None = None


def collect_case_facts(backend: BatfishBackend, case: CaseInput) -> CaseFacts:
    """Load both snapshots, ask every PROJECT_SPEC section 6 question and parse the answers.

    Each snapshot's ``reachability`` uses its own inventory's packets (a change can move a zone);
    ``differentialReachability`` uses the new packets, as ``tools/evidence.py`` does. Both folders
    are checked with :func:`check_snapshot_dir` before anything is loaded; they are given to Batfish
    exactly as they are on disk (never masked, threat model C35).

    Args:
        backend: The Batfish questions (real, or canned in unit tests).
        case: The folders and packets.

    Returns:
        The facts of both snapshots.

    Raises:
        BatfishInputError: If a folder is not acceptable or the packet lists name different rules.
        BatfishAnswerError: If an answer does not have the measured shape.
    """
    if [spec.name for spec in case.old_packets] != [spec.name for spec in case.new_packets]:
        raise BatfishInputError("old and new packets must name the same rules in the same order")
    folders = {"old": check_snapshot_dir(case.old_dir), "new": check_snapshot_dir(case.new_dir)}
    for name in SNAPSHOT_NAMES:
        backend.load_snapshot(folders[name], name)
    old = _snapshot_facts(backend, "old", case.old_packets)
    new = _snapshot_facts(backend, "new", case.new_packets)
    differential = tuple(
        parse_differential(spec.name, backend.differential("new", "old", spec))
        for spec in case.new_packets
    )
    impact = None
    if case.impact_packets is not None:
        impact = tuple(
            parse_differential(spec.name, backend.differential("new", "old", spec))
            for spec in case.impact_packets
        )
    return CaseFacts(old, new, differential, backend.versions(), impact)


def check_snapshot_dir(folder: Path) -> Path:
    """Check a snapshot folder before it is given to Batfish; return it resolved.

    The folder must be a real directory (not a link) holding a real ``configs/`` directory whose
    entries are all regular ``.cfg`` or ``.txt`` files (CLAUDE.md upload rules), with no links.

    Args:
        folder: The snapshot folder.

    Returns:
        The resolved folder.

    Raises:
        BatfishInputError: If any of the above does not hold.
    """
    if folder.is_symlink() or not folder.is_dir():
        raise BatfishInputError(f"snapshot folder {folder.name!r} is not a directory")
    configs = folder / "configs"
    if configs.is_symlink() or not configs.is_dir():
        raise BatfishInputError(f"snapshot folder {folder.name!r} has no configs/ directory")
    entries = sorted(configs.iterdir())
    if not entries:
        raise BatfishInputError(f"snapshot folder {folder.name!r} has no config files")
    for entry in entries:
        if entry.is_symlink() or not entry.is_file():
            raise BatfishInputError(f"configs/{entry.name}: not a regular file")
        if entry.suffix.lower() not in CONFIG_SUFFIXES:
            raise BatfishInputError(f"configs/{entry.name}: only .cfg and .txt files are allowed")
    return folder.resolve()


def _read_json(path: Path) -> object:
    """Read one saved evidence answer (at most :data:`MAX_EVIDENCE_BYTES`)."""
    if path.is_symlink() or not path.is_file():
        raise BatfishInputError(f"evidence file {path.name!r} is missing")
    if path.stat().st_size > MAX_EVIDENCE_BYTES:
        raise BatfishInputError(f"evidence file {path.name!r} is larger than 16 MiB")
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BatfishAnswerError(f"evidence file {path.name!r} is not JSON: {exc}") from exc
    return data


def _evidence_rules(folder: Path) -> list[str]:
    """Return the rule ids that have both actions saved under ``old/reachability``."""
    found: dict[str, set[str]] = {}
    reach = folder / "old" / "reachability"
    if not reach.is_dir():
        raise BatfishInputError(f"evidence folder {folder.name!r} has no old/reachability")
    for path in reach.iterdir():
        match = _RULE_FILE.fullmatch(path.name)
        if match:
            found.setdefault(match[1], set()).add(match[2])
    return sorted(
        (rule for rule, actions in found.items() if actions == set(ACTIONS)),
        key=lambda rule: int(rule[1:]),
    )


def load_evidence_facts(folder: Path) -> CaseFacts:
    """Parse the raw answers saved by ``tools/evidence.py`` into :class:`CaseFacts`.

    The folder layout is ``evidence/<group>/<case>/`` (``evidence/README.md``): ``old/`` and
    ``new/`` with the table answers and ``reachability/<rule>-<action>.json``,
    ``differentialReachability/<rule>.json`` and ``manifest.json`` (for the versions). Used by the
    gate's unit tests (task 8) to run on real saved Batfish output without a Batfish service.

    Args:
        folder: The case's evidence folder.

    Returns:
        The facts, with ``impact`` set to ``None`` (the evidence tool does not ask it).

    Raises:
        BatfishInputError: If a file is missing or too large.
        BatfishAnswerError: If a saved answer does not have the measured shape.
    """
    rules = _evidence_rules(folder)
    manifest = _obj(_read_json(folder / "manifest.json"), "manifest.json")
    versions = _obj(manifest.get("versions"), "manifest.json versions")

    def snapshot(name: str) -> SnapshotFacts:
        base = folder / name
        return SnapshotFacts(
            snapshot=name,
            files=parse_file_status(_read_json(base / "fileParseStatus.json")),
            init_issues=parse_init_issues(_read_json(base / "initIssues.json")),
            parse_warnings=parse_parse_warnings(_read_json(base / "parseWarning.json")),
            layer3_edges=parse_layer3_edges(_read_json(base / "layer3Edges.json")),
            undefined_references=parse_undefined_references(
                _read_json(base / "undefinedReferences.json")
            ),
            reachability=tuple(
                parse_reachability(
                    rule,
                    _read_json(base / "reachability" / f"{rule}-SUCCESS.json"),
                    _read_json(base / "reachability" / f"{rule}-FAILURE.json"),
                )
                for rule in rules
            ),
        )

    return CaseFacts(
        old=snapshot("old"),
        new=snapshot("new"),
        differential=tuple(
            parse_differential(
                rule, _read_json(folder / "differentialReachability" / f"{rule}.json")
            )
            for rule in rules
        ),
        versions=BatfishVersions(
            batfish=_str(versions.get("batfish"), "manifest.json versions.batfish"),
            batfish_api=_str(versions.get("batfish_api"), "manifest.json versions.batfish_api"),
            pybatfish=_str(versions.get("pybatfish"), "manifest.json versions.pybatfish"),
        ),
    )


# ------------------------------------------------------------------ Batfish I/O edge


def unique_network_name(prefix: str) -> str:
    """Return a network name no other run will choose: ``<prefix>-<12 hex digits>``.

    Args:
        prefix: A readable fixed part matching :data:`NETWORK_PREFIX_PATTERN`.

    Returns:
        The name.

    Raises:
        BatfishInputError: If the prefix does not match the pattern.
    """
    if not NETWORK_PREFIX_PATTERN.fullmatch(prefix):
        raise BatfishInputError(
            f"network prefix {prefix!r} must be 1-48 characters of [A-Za-z0-9_-], "
            "starting with a letter or digit"
        )
    return f"{prefix}-{uuid.uuid4().hex[:NETWORK_SUFFIX_LENGTH]}"


@contextmanager
def temporary_network(
    session: Any, prefix: str, delete_errors: tuple[type[BaseException], ...] = (OSError,)
) -> Iterator[str]:
    """Point a pybatfish session at a new, uniquely named network and delete it afterwards.

    The network is deleted when the block ends, normally or with an exception. A failed delete is
    logged as a warning (it is never silent) and does not replace the block's own outcome.

    Args:
        session: A pybatfish ``Session`` (or any object with ``set_network`` and
            ``delete_network``).
        prefix: The network-name prefix (:func:`unique_network_name`).
        delete_errors: The exception types a failed delete may raise; ``requests`` errors derive
            from ``OSError``, and :class:`BatfishClient` adds pybatfish's ``BatfishException``.

    Yields:
        The network name.

    Raises:
        BatfishInputError: If the prefix is invalid (nothing is created then).
    """
    name = unique_network_name(prefix)
    session.set_network(name)
    LOGGER.debug("using Batfish network %s", name)
    try:
        yield name
    finally:
        try:
            session.delete_network(name)
        except delete_errors as exc:
            LOGGER.warning("could not delete Batfish network %s: %s", name, exc)
        else:
            LOGGER.debug("deleted Batfish network %s", name)


class PybatfishBackend:
    """The real :class:`BatfishBackend`: a pybatfish session already set to a network."""

    def __init__(self, session: Any) -> None:
        """Wrap a pybatfish session.

        Args:
            session: A pybatfish ``Session`` with its network set.
        """
        self._session = session

    @staticmethod
    def _raw(answer: Any) -> object:
        """Return an answer as the plain JSON the service sent (pybatfish answers are dicts)."""
        raw: object = json.loads(json.dumps(answer))
        return raw

    def load_snapshot(self, folder: Path, name: str) -> None:
        """Upload a snapshot folder.

        Args:
            folder: A folder checked by :func:`check_snapshot_dir`.
            name: The snapshot name.
        """
        self._session.init_snapshot(str(folder), name=name, overwrite=True)

    def table(self, question: str, snapshot: str) -> object:
        """Ask one of :data:`TABLE_QUESTIONS`.

        Args:
            question: The question name.
            snapshot: The snapshot name.

        Returns:
            The raw answer.

        Raises:
            ValueError: If the question is not one of :data:`TABLE_QUESTIONS`.
        """
        if question not in TABLE_QUESTIONS:
            raise ValueError(f"not a table question: {question}")
        return self._raw(getattr(self._session.q, question)().answer(snapshot=snapshot))

    @staticmethod
    def _constraints(packets: PacketSpec) -> tuple[Any, Any]:
        """Build pybatfish ``PathConstraints`` and ``HeaderConstraints`` for packets."""
        flow = importlib.import_module("pybatfish.datamodel.flow")
        headers = flow.HeaderConstraints(
            srcIps=packets.src_ips,
            dstIps=packets.dst_ips,
            applications=list(packets.applications) or None,
        )
        return flow.PathConstraints(startLocation=packets.start), headers

    def reachability(self, snapshot: str, packets: PacketSpec, action: str) -> object:
        """Run ``reachability`` for one set of packets and one action.

        Args:
            snapshot: The snapshot name.
            packets: The packets.
            action: ``SUCCESS`` or ``FAILURE``.

        Returns:
            The raw answer.
        """
        path, headers = self._constraints(packets)
        question = self._session.q.reachability(
            pathConstraints=path, headers=headers, actions=action
        )
        return self._raw(question.answer(snapshot=snapshot))

    def differential(self, snapshot: str, reference: str, packets: PacketSpec) -> object:
        """Run ``differentialReachability`` for one set of packets (default actions).

        Args:
            snapshot: The changed snapshot.
            reference: The reference snapshot.
            packets: The packets.

        Returns:
            The raw answer.
        """
        path, headers = self._constraints(packets)
        question = self._session.q.differentialReachability(pathConstraints=path, headers=headers)
        return self._raw(question.answer(snapshot=snapshot, reference_snapshot=reference))

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: Flow, start: str | None
    ) -> object:
        """Run ``testFilters`` for one ACL and one flow, with the arguments experiment 8 used.

        Args:
            snapshot: The snapshot name.
            node: The node of the ACL.
            filter_name: The ACL name.
            flow: The flow; its addresses, protocol and ports become the headers.
            start: The start location ``@enter(node[interface])``, or ``None``.

        Returns:
            The raw answer (parse it with :func:`parse_test_filters`).
        """
        module = importlib.import_module("pybatfish.datamodel.flow")
        headers = module.HeaderConstraints(
            srcIps=flow.src_ip,
            dstIps=flow.dst_ip,
            ipProtocols=[flow.ip_protocol],
            srcPorts=None if flow.src_port is None else str(flow.src_port),
            dstPorts=None if flow.dst_port is None else str(flow.dst_port),
        )
        kwargs: dict[str, Any] = {"headers": headers, "nodes": node, "filters": filter_name}
        if start is not None:
            kwargs["startLocation"] = start
        return self._raw(self._session.q.testFilters(**kwargs).answer(snapshot=snapshot))

    def filter_line_reachability(self, snapshot: str, node: str) -> object:
        """Run ``filterLineReachability`` for the ACLs of one node (experiment 10's arguments).

        Args:
            snapshot: The snapshot name.
            node: The node whose ACLs are checked.

        Returns:
            The raw answer (check it with :func:`parse_filter_line_reachability`).
        """
        question = self._session.q.filterLineReachability(nodes=node)
        return self._raw(question.answer(snapshot=snapshot))

    def versions(self) -> BatfishVersions:
        """Return the versions the service and package report.

        Returns:
            The versions.
        """
        pybatfish = importlib.import_module("pybatfish")
        reported = self._session.get_component_versions()
        return BatfishVersions(
            batfish=str(reported.get("Batfish")),
            batfish_api=str(reported.get("api_version")),
            pybatfish=str(pybatfish.__version__),
        )


def _open_session(host: str, port: int) -> Any:
    """Open a pybatfish session (no network chosen yet)."""
    session = importlib.import_module("pybatfish.client.session")
    logging.getLogger("pybatfish").setLevel(logging.WARNING)
    return session.Session(host=host, port=port)


def _service_errors() -> tuple[type[BaseException], ...]:
    """Return the exception types that mean "the Batfish service failed"."""
    exception = importlib.import_module("pybatfish.exception")
    batfish_exception: type[BaseException] = exception.BatfishException
    return (OSError, batfish_exception)


@dataclass(frozen=True)
class LiveCase:
    """One case loaded in a live Batfish network: its facts and its follow-up questions.

    Made by :meth:`BatfishClient.open_case` and valid only inside its ``with`` block (the network
    is deleted when the block ends). Service failures of the follow-up questions are raised as
    :class:`~changetwin.errors.BatfishServiceError`, like those of :meth:`BatfishClient.collect`.

    Attributes:
        facts: The facts of both snapshots.
        backend: The backend bound to the open network.
        service_errors: The exception types that mean "the Batfish service failed".
    """

    facts: CaseFacts
    backend: PybatfishBackend
    service_errors: tuple[type[BaseException], ...]

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: Flow, start: str | None, /
    ) -> FilterMatch | None:
        """Ask ``testFilters`` for one ACL and one flow (the root cause's ``FilterLookup``).

        Args:
            snapshot: ``old`` or ``new``.
            node: The node of the ACL.
            filter_name: The ACL name.
            flow: The flow.
            start: The start location ``@enter(node[interface])``, or ``None``.

        Returns:
            The parsed row, or ``None`` when Batfish returned no row.

        Raises:
            BatfishServiceError: If the service fails.
            BatfishAnswerError: If the answer does not have the measured shape.
        """
        try:
            raw = self.backend.test_filters(snapshot, node, filter_name, flow, start)
        except self.service_errors as exc:
            LOGGER.error("testFilters failed: %s", exc)
            raise BatfishServiceError("Batfish failed while asking testFilters") from exc
        return parse_test_filters(raw)

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...]:
        """Ask ``filterLineReachability`` for the ACLs of one node (the lint's confirmation).

        Args:
            snapshot: ``old`` or ``new``.
            node: The node.

        Returns:
            The checked rows (:func:`parse_filter_line_reachability`).

        Raises:
            BatfishServiceError: If the service fails.
            BatfishAnswerError: If the answer does not have the measured shape.
        """
        try:
            raw = self.backend.filter_line_reachability(snapshot, node)
        except self.service_errors as exc:
            LOGGER.error("filterLineReachability failed: %s", exc)
            raise BatfishServiceError("Batfish failed while asking filterLineReachability") from exc
        return parse_filter_line_reachability(raw)


@dataclass(frozen=True)
class BatfishClient:
    """Collects :class:`CaseFacts` from a running Batfish service.

    Attributes:
        host: The Batfish host (Compose binds it to ``127.0.0.1``).
        port: The Batfish port.
        network_prefix: The prefix of the per-run network name.
        session_factory: Opens a session for ``(host, port)``; the default opens a pybatfish
            ``Session``. Tests give a fake.
    """

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    network_prefix: str = DEFAULT_NETWORK_PREFIX
    session_factory: Callable[[str, int], Any] = _open_session

    def collect(self, case: CaseInput) -> CaseFacts:
        """Collect the facts of both snapshots in a new network that is deleted afterwards.

        Args:
            case: The folders and packets.

        Returns:
            The facts.

        Raises:
            BatfishInputError: If a folder, the packets or the prefix are not acceptable.
            BatfishServiceError: If Batfish cannot be reached or fails.
            BatfishAnswerError: If an answer does not have the measured shape.
        """
        with self.open_case(case) as live:
            return live.facts

    @contextmanager
    def open_case(self, case: CaseInput) -> Iterator[LiveCase]:
        """Load a case in a new network, keep it open for follow-up questions, then delete it.

        Args:
            case: The folders and packets.

        Yields:
            The facts and the follow-up questions of the case (:class:`LiveCase`).

        Raises:
            BatfishInputError: If a folder, the packets or the prefix are not acceptable.
            BatfishServiceError: If Batfish cannot be reached or fails while the facts are
                collected.
            BatfishAnswerError: If an answer does not have the measured shape.
        """
        unique_network_name(self.network_prefix)  # validate before connecting
        errors = _service_errors()
        with ExitStack() as stack:
            try:
                session = self.session_factory(self.host, self.port)
                network = stack.enter_context(
                    temporary_network(session, self.network_prefix, errors)
                )
                LOGGER.info("collecting Batfish facts in network %s", network)
                backend = PybatfishBackend(session)
                facts = collect_case_facts(backend, case)
            except errors as exc:
                LOGGER.error("Batfish at %s:%d failed: %s", self.host, self.port, exc)
                raise BatfishServiceError(
                    f"Batfish at {self.host}:{self.port} failed; "
                    "is it running (docker compose up -d)?"
                ) from exc
            # Errors raised by the caller's block pass through unchanged; the network is still
            # deleted. LiveCase wraps the service errors of its own questions.
            yield LiveCase(facts, backend, errors)
