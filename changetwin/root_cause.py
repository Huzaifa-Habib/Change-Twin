"""Root cause, verified fix and unintended impact of a ``changetwin`` FAIL (module M3).

For every rule that the ``changetwin`` workflow judged FAIL, after the coverage gate passed it
(Phase 1 finding 3: on a network Batfish did not fully understand, the filter questions name the
wrong line), this module explains the FAIL with the evidence of ADRs 0006, 0009 and 0012:

1. **The failing flow** (:func:`failing_flow`): one concrete packet whose outcome turned bad, with
   its trace in the old and in the new snapshot. Candidates come from the rule's
   ``differentialReachability`` rows (one flow, both traces) and from ``reachability`` rows whose
   flow is identical in both snapshots. The first in the fixed order of ADR 0006 (source,
   destination, protocol, port) is kept, so the choice never depends on Batfish's row order.
2. **The path** (:func:`trace_path`): one :class:`~changetwin.schema.TraceHop` per device.
3. **The responsible line** (:func:`find_acl_line`, :func:`find_route_line`):
   - when the blocked trace ends in ``DENIED_IN`` or ``DENIED_OUT``, the ACL named by its
     ``Filter`` step, and the line ``testFilters`` matched in each snapshot (experiment 8:
     ``Line_Content`` and the file, no line number). The line is mapped to the old and new file
     by its text, inside that ACL's block, with M1's parser;
   - otherwise the route: the first hop where the old and new ``Routing`` steps differ, and the
     static ``ip route`` line of that route in each file (experiment 8: the trace names the route,
     no config line).
   The line that was added or changed is responsible; if none was, a removed one is. If no such
   line is found, the root cause says why in ``not_found_reason``. It never guesses.
4. **The fix** (advice only): remove an added line, put back a removed one, or restore a changed
   one, built only from parsed lines of the old or new config. :class:`FixVerifier` applies it to
   a patched copy of the new snapshot (``changetwin.ios_blocks.patched_copy``, a fresh temporary
   folder; the user's files are only read) and asks a judge, the pipeline's Batfish run and gate,
   for the verdicts there. The fix is ``verified`` only if the rule passes there (a
   ``changetwin`` PASS needs C1 to C3 to pass) and no rule that passed on the new snapshot fails.
   A time limit, an error or a failed condition gives ``not_verified`` with the reason. The
   verdict is never changed.
5. **Unintended impact** (:func:`impact_report`, ADR 0007): the changed flows of the zone-bounded
   ``differentialReachability`` query, with zones, direction and the rule that covers each flow,
   capped at 50, grouped, and marked ``incomplete_input`` when the gate failed for any rule.

Everything here except :class:`FixVerifier` is pure. Batfish strings and config text are untrusted:
text stored in a result goes through :func:`changetwin.gate.display_text` or
:func:`changetwin.gate.reason_text`, and every value is validated by the result models; a value
that does not fit raises :class:`~changetwin.errors.RootCauseError` (fail closed).

Example:
    >>> from changetwin.schema import Expect
    >>> from changetwin.batfish_client import Hop, Step
    >>> hop = Hop("edge", (Step("EnterInputInterface", "RECEIVED", interface="GigabitEthernet0/1"),
    ...                    Step("Filter", "DENIED", filter="GUEST_IN")))
    >>> hop_action(hop), hop_filter(hop)
    ('DENIED', 'GUEST_IN')
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from pydantic import ValidationError

from changetwin.batfish_client import (
    SUCCESS_DISPOSITIONS,
    DifferentialFlow,
    FilterMatch,
    Hop,
    Route,
    RuleDifferential,
    RuleReachability,
    Trace,
)
from changetwin.batfish_client import Flow as BatfishFlow
from changetwin.errors import ChangeTwinError, RootCauseError
from changetwin.gate import device_of_file, display_text, reason_text
from changetwin.ios_blocks import Block, ConfigLine, EditAction, LineEdit, ParsedConfig
from changetwin.ios_blocks import patched_copy as make_patched_copy
from changetwin.schema import (
    MAX_IMPACT_FLOWS,
    MAX_PATH_HOPS,
    CheckStatus,
    Disposition,
    Expect,
    FixAction,
    FixStatus,
    FixSuggestion,
    Flow,
    ImpactDirection,
    ImpactFlow,
    ImpactGroup,
    ImpactStatus,
    Inventory,
    LineChange,
    ResponsibleKind,
    ResponsibleLine,
    RootCause,
    RuleId,
    RulesFile,
    TraceHop,
    Verdict,
    Workflow,
)
from changetwin.schema import UnintendedImpact as Impact
from changetwin.verdict import RuleVerdict

__all__ = [
    "ACL_DISPOSITIONS",
    "APP_PORTS",
    "DEFAULT_VERIFY_SECONDS",
    "FilterLookup",
    "FixVerifier",
    "FlowPair",
    "Judge",
    "LineFinding",
    "build_root_cause",
    "failing_flow",
    "find_acl_line",
    "find_route_line",
    "fix_status",
    "hop_action",
    "hop_filter",
    "impact_report",
    "impact_unavailable",
    "log_abandoned_outcome",
    "schema_flow",
    "start_location",
    "trace_path",
]

LOGGER = logging.getLogger(__name__)

ACL_DISPOSITIONS: Final = frozenset({"DENIED_IN", "DENIED_OUT"})
"""Dispositions decided by an ACL; any other bad outcome is looked for in the routes."""

DEFAULT_VERIFY_SECONDS: Final = 120.0
"""Time limit of one fix verification run (ADR 0006; experiment 9 answered in under 14 s)."""

APP_PORTS: Final[Mapping[str, frozenset[tuple[str, int]]]] = {
    "https": frozenset({("TCP", 443)}),
    "http": frozenset({("TCP", 80)}),
    "ssh": frozenset({("TCP", 22)}),
    "dns": frozenset({("UDP", 53), ("TCP", 53)}),
}
"""The IANA well-known protocol and port of each rule application, for ``covered_by``."""

_PASSING_STEPS: Final = frozenset({"RECEIVED", "TRANSMITTED"})
_FILTER_STEP: Final = "Filter"
_ROUTING_STEP: Final = "Routing"
_DENIED: Final = "DENIED"
_STATIC: Final = "static"
_NULL_INTERFACE: Final = "null0"
_IP_ROUTE: Final = re.compile(r"ip route (\S{1,64}) (\S{1,64}) (\S{1,64})(?: [^\n]{0,900})?")
_SEQUENCE: Final = re.compile(r"[0-9]{1,10}")
_MAX_LINE_CHARS: Final = 1000
_SHOWN_CHARS: Final = 120


# ---------------------------------------------------------------- types


@dataclass(frozen=True)
class FlowPair:
    """The failing flow and its trace in each snapshot.

    Attributes:
        flow: The flow as Batfish gave it.
        old: Its trace in the old snapshot.
        new: Its trace in the new snapshot.
    """

    flow: BatfishFlow
    old: Trace
    new: Trace


@dataclass(frozen=True)
class LineFinding:
    """The responsible line, or why there is none, and the edits of the proposed fix.

    Attributes:
        responsible: The responsible line, or ``None``.
        not_found_reason: Why no line was found, or ``None``.
        fix_action: The proposed fix's action, or ``None`` when no fix is proposed.
        fix_lines: The config lines the fix works on, as shown in the result.
        edits: The line edits that apply the fix to a copy of the new snapshot.
    """

    responsible: ResponsibleLine | None
    not_found_reason: str | None = None
    fix_action: FixAction | None = None
    fix_lines: tuple[str, ...] = ()
    edits: tuple[LineEdit, ...] = ()


class FilterLookup(Protocol):
    """Asks ``testFilters`` for one ACL and one flow on one snapshot (the M2 edge)."""

    def __call__(
        self, snapshot: str, node: str, filter_name: str, flow: BatfishFlow, start: str | None, /
    ) -> FilterMatch | None:
        """Return the parsed row (``parse_test_filters``), or ``None`` for no row."""


Judge = Callable[[Path], Sequence[RuleVerdict]]
"""Runs Batfish, the gate and the ``changetwin`` verdicts on a snapshot folder (the old snapshot
stays the reference) and returns the verdict of every rule."""


# ---------------------------------------------------------------- flows and paths (pure)


def _fail(message: str) -> RootCauseError:
    """Build the error with a message safe to log and show."""
    return RootCauseError(reason_text(message))


def start_location(flow: BatfishFlow) -> str:
    """Return the Batfish start location of a flow, ``@enter(node[interface])`` or ``node``.

    Args:
        flow: The flow.

    Returns:
        The start location.
    """
    if flow.ingress_interface is None:
        return flow.ingress_node
    return f"@enter({flow.ingress_node}[{flow.ingress_interface}])"


def schema_flow(flow: BatfishFlow) -> Flow:
    """Convert a Batfish flow to the result format's :class:`~changetwin.schema.Flow`.

    Args:
        flow: The flow as Batfish gave it.

    Returns:
        The validated flow.

    Raises:
        RootCauseError: If an address, protocol, port or location does not fit the format.
    """
    try:
        return Flow.model_validate(
            {
                "src_ip": flow.src_ip,
                "dst_ip": flow.dst_ip,
                "protocol": flow.ip_protocol,
                "dst_port": flow.dst_port,
                "start_location": start_location(flow),
            }
        )
    except ValidationError as exc:
        raise _fail(f"the flow from Batfish does not fit the result format: {exc}") from exc


def _success(trace: Trace) -> bool:
    """Whether a trace's disposition is in Batfish's SUCCESS set."""
    return trace.disposition in SUCCESS_DISPOSITIONS


def _turned_bad(expect: Expect, old: Trace, new: Trace) -> bool:
    """Whether a flow's outcome changed the way that breaks the rule."""
    if expect == Expect.DENY:
        return _success(new) and not _success(old)
    return _success(old) and not _success(new)


def _trace_key(trace: Trace) -> tuple[str, tuple[str, ...]]:
    """Fixed order of the traces of one flow: disposition, then the nodes visited."""
    return (trace.disposition, trace.nodes)


def _pairs(
    expect: Expect, flow: BatfishFlow, old: Iterable[Trace], new: Iterable[Trace]
) -> list[FlowPair]:
    """Every (old trace, new trace) of one flow whose outcome turned bad."""
    return [
        FlowPair(flow, before, after)
        for before in old
        for after in new
        if _turned_bad(expect, before, after)
    ]


def _candidates(
    expect: Expect,
    old: RuleReachability,
    new: RuleReachability,
    differential: RuleDifferential | None,
) -> list[FlowPair]:
    """Collect every failing (flow, old trace, new trace) from the rule's facts."""
    found: list[FlowPair] = []
    if differential is not None:
        for changed in differential.flows:
            found.extend(
                _pairs(expect, changed.flow, changed.reference_traces, changed.snapshot_traces)
            )
    old_traces: dict[BatfishFlow, list[Trace]] = {}
    for before in (*old.success, *old.failure):
        old_traces.setdefault(before.flow, []).extend(before.traces)
    for after in (*new.success, *new.failure):
        found.extend(_pairs(expect, after.flow, old_traces.get(after.flow, ()), after.traces))
    return found


def failing_flow(
    expect: Expect,
    old: RuleReachability,
    new: RuleReachability,
    differential: RuleDifferential | None,
) -> FlowPair:
    """Choose the failing flow of a FAIL rule and its old and new traces (ADR 0006).

    A DENY rule fails when traffic now gets through: the flow's new trace is in Batfish's SUCCESS
    set and its old trace is not. An ALLOW rule fails the other way round. Of every such flow,
    the first in the fixed order (source, destination, protocol, port, start; then the traces by
    disposition and nodes) is kept, so the answer does not depend on Batfish's row order.

    Args:
        expect: The rule's ``expect``.
        old: The rule's ``reachability`` facts in the old snapshot.
        new: The rule's ``reachability`` facts in the new snapshot.
        differential: The rule's ``differentialReachability`` rows (new against old), or
            ``None``.

    Returns:
        The failing flow and its two traces.

    Raises:
        RootCauseError: If no flow has a trace in both snapshots whose outcome turned bad, or a
            flow does not fit the result format.
    """
    candidates = _candidates(expect, old, new, differential)
    if not candidates:
        msg = (
            f"rule {new.rule}: no flow has a trace in both snapshots that explains the FAIL "
            "(differentialReachability and reachability give none)"
        )
        raise _fail(msg)
    return min(
        candidates,
        key=lambda pair: (
            schema_flow(pair.flow).sort_key(),
            _trace_key(pair.old),
            _trace_key(pair.new),
        ),
    )


def hop_action(hop: Hop) -> str:
    """Return the step action that decides a hop, e.g. ``FORWARDED``, ``DENIED`` or ``LOOP``.

    It is the last step action other than ``RECEIVED`` and ``TRANSMITTED`` (experiment 8 prints
    ``RECEIVED PERMITTED FORWARDED TRANSMITTED`` for a forwarding hop), or the last action when
    the hop has only those.

    Args:
        hop: The hop.

    Returns:
        The action.

    Raises:
        RootCauseError: If the hop has no step.
    """
    if not hop.steps:
        raise _fail(f"hop {hop.node[:_SHOWN_CHARS]!r} has no step")
    deciding = [step.action for step in hop.steps if step.action not in _PASSING_STEPS]
    return deciding[-1] if deciding else hop.steps[-1].action


def hop_filter(hop: Hop) -> str | None:
    """Return the ACL that acted on a hop: a denying one first, else the last one, else ``None``.

    Args:
        hop: The hop.

    Returns:
        The ACL name, or ``None`` if no ``Filter`` step ran.
    """
    filters = [step for step in hop.steps if step.type == _FILTER_STEP and step.filter]
    denied = [step for step in filters if step.action == _DENIED]
    chosen = denied or filters
    return chosen[-1].filter if chosen else None


def trace_path(trace: Trace) -> tuple[TraceHop, ...]:
    """Convert a trace to the result format's path: one hop per device (ADRs 0006, 0009).

    Args:
        trace: The trace.

    Returns:
        The hops, in path order.

    Raises:
        RootCauseError: If the trace has no hop or more than the format's 64, a hop has no step,
            or a device, interface, action or ACL name does not fit the format.
    """
    if not 1 <= len(trace.hops) <= MAX_PATH_HOPS:
        msg = f"a trace with {len(trace.hops)} hops does not fit the result format (1 to 64)"
        raise _fail(msg)
    hops: list[TraceHop] = []
    for hop in trace.hops:
        try:
            hops.append(
                TraceHop.model_validate(
                    {
                        "device": hop.node,
                        "in_interface": hop.in_interface,
                        "out_interface": hop.out_interface,
                        "action": hop_action(hop),
                        "filter": hop_filter(hop),
                    }
                )
            )
        except ValidationError as exc:
            raise _fail(f"a trace hop does not fit the result format: {exc}") from exc
    return tuple(hops)


def _disposition(value: str) -> Disposition:
    """Return a Batfish disposition as the format's enum, or raise RootCauseError."""
    try:
        return Disposition(value)
    except ValueError as exc:
        raise _fail(f"unknown Batfish disposition {value[:_SHOWN_CHARS]!r}") from exc


# ---------------------------------------------------------------- config lines (pure)


def _key(text: str) -> str:
    """Compare config lines and Batfish line text with surrounding and repeated spaces ignored."""
    return " ".join(text.split())


def _shown(text: str) -> str:
    """Return a config line as stored in a result: no outer spaces, plain text, at most 1000."""
    return display_text(text.strip(), _MAX_LINE_CHARS)


def _quoted(text: str) -> str:
    """Return a short plain version of untrusted text for a reason."""
    return repr(" ".join(text.split())[:_SHOWN_CHARS])


@dataclass(frozen=True)
class _Hit:
    """A line found in one config, with the block that holds it."""

    line: ConfigLine
    block: Block


def _file_of(configs: Mapping[str, ParsedConfig], node: str) -> str | None:
    """Return the snapshot file of a device, ``configs/<node>.cfg`` or ``.txt``, or ``None``."""
    files = sorted(name for name in configs if device_of_file(name) == node)
    return files[0] if len(files) == 1 else None


def _acl_lines(config: ParsedConfig | None, acl: str) -> list[_Hit]:
    """Every entry line (the header left out) of the blocks that define an ACL."""
    if config is None:
        return []
    return [_Hit(line, block) for block in config.acl_blocks(acl) for line in block.lines[1:]]


def _find_text(hits: Sequence[_Hit], text: str) -> list[_Hit]:
    """The hits whose line equals a Batfish line text (spaces ignored)."""
    wanted = _key(text)
    return [hit for hit in hits if _key(hit.line.text) == wanted]


def _sequence(text: str) -> str | None:
    """Return an ACL entry's sequence number, or ``None``."""
    first = text.split(maxsplit=1)
    return first[0] if first and _SEQUENCE.fullmatch(first[0]) else None


def _insert_point(
    old_hit: _Hit, old_scope: Sequence[_Hit], new_scope: Sequence[_Hit], fallback: int | None
) -> int | None:
    """Where to put a removed line back in the new file: before its first surviving successor.

    Args:
        old_hit: The removed line in the old file.
        old_scope: The old lines in order (the ACL block, or the whole file).
        new_scope: The new lines in the same scope.
        fallback: The line to insert before when no successor survived, or ``None``.

    Returns:
        A 1-based line of the new file to insert before, or ``None``.
    """
    after = [hit for hit in old_scope if hit.line.number > old_hit.line.number]
    for hit in after:
        same = _find_text(new_scope, hit.line.text)
        if len(same) == 1:
            return same[0].line.number
    return fallback


def _responsible(
    kind: ResponsibleKind,
    change: LineChange,
    where: tuple[str, str],
    hits: tuple[_Hit | None, _Hit | None],
    shown: _Hit,
) -> ResponsibleLine:
    """Build the responsible line from its old and new hit, or raise RootCauseError."""
    device, file = where
    old_hit, new_hit = hits
    try:
        return ResponsibleLine(
            kind=kind,
            change=change,
            device=device,
            file=file,
            block=display_text(shown.block.name, 300),
            old_line=None if old_hit is None else old_hit.line.number,
            new_line=None if new_hit is None else new_hit.line.number,
            text=_shown(shown.line.text),
        )
    except ValidationError as exc:
        raise _fail(f"the responsible line does not fit the result format: {exc}") from exc


@dataclass(frozen=True)
class _UsedLines:
    """The lines Batfish used in each snapshot, and how they relate.

    Attributes:
        old: The line used in the old snapshot, or ``None``.
        new: The line used in the new snapshot, or ``None``.
        old_kept: The old line is still in the new file.
        new_existed: The new line was already in the old file.
        same_slot: The two lines are one entry changed in place (same ACL sequence number, or
            same route prefix).
    """

    old: _Hit | None
    new: _Hit | None
    old_kept: bool
    new_existed: bool
    same_slot: bool


def _classify(
    kind: ResponsibleKind,
    where: tuple[str, str],
    used: _UsedLines,
    insert_before: Callable[[_Hit], int | None],
) -> LineFinding | None:
    """Pick the responsible line from the lines Batfish used in each snapshot.

    Args:
        kind: ACL line or route.
        where: The device and its config file (the same name in both snapshots).
        used: The lines used in each snapshot.
        insert_before: Where a removed line goes back in the new file.

    Returns:
        The finding, or ``None`` when neither line changed.
    """
    file = where[1]
    added = used.new if used.new is not None and not used.new_existed else None
    removed = used.old if used.old is not None and not used.old_kept else None
    same_slot = used.same_slot
    restore = FixAction.RESTORE_ROUTE if kind == ResponsibleKind.ROUTE else FixAction.RESTORE_LINE
    if added is not None and removed is not None and same_slot:
        line = _responsible(kind, LineChange.CHANGED, where, (removed, added), added)
        edit = LineEdit(
            file,
            added.line.number,
            EditAction.REPLACE,
            removed.line.text,
            expected=added.line.text,
        )
        return LineFinding(line, None, restore, (_shown(removed.line.text),), (edit,))
    if added is not None:
        line = _responsible(kind, LineChange.ADDED, where, (None, added), added)
        edit = LineEdit(file, added.line.number, EditAction.REMOVE, expected=added.line.text)
        return LineFinding(line, None, FixAction.REMOVE_LINE, (_shown(added.line.text),), (edit,))
    if removed is not None:
        old_hit = removed
        line = _responsible(kind, LineChange.REMOVED, where, (old_hit, None), old_hit)
        point = insert_before(old_hit)
        if point is None:
            LOGGER.info("no place found to restore %s line %d", file, old_hit.line.number)
            return LineFinding(line)
        edit = LineEdit(file, point, EditAction.INSERT_BEFORE, old_hit.line.text)
        return LineFinding(line, None, restore, (_shown(old_hit.line.text),), (edit,))
    return None


# ---------------------------------------------------------------- responsible ACL line (pure)


def _blocked_trace(expect: Expect, pair: FlowPair) -> Trace:
    """The trace in which the rule's traffic did not get through."""
    return pair.old if expect == Expect.DENY else pair.new


def _denying_hop(trace: Trace) -> tuple[Hop, str, str | None] | None:
    """The hop that denied the flow, its ACL and the interface the ACL was applied on."""
    for hop in reversed(trace.hops):
        for step in reversed(hop.steps):
            if step.type == _FILTER_STEP and step.action == _DENIED and step.filter:
                return hop, step.filter, step.interface
    return None


def _match_hit(
    match: FilterMatch | None, configs: Mapping[str, ParsedConfig], file: str, acl: str
) -> tuple[_Hit | None, str | None]:
    """Map a ``testFilters`` line to its line in a file; return the hit or why it failed."""
    if match is None or match.line_content is None:
        return None, None
    if match.filename is not None and match.filename != file:
        return None, f"testFilters names file {_quoted(match.filename)}, not {file}"
    hits = _find_text(_acl_lines(configs.get(file), acl), match.line_content)
    if len(hits) != 1:
        where = "is not" if not hits else "is more than once"
        return None, f"the line {_quoted(match.line_content)} {where} in ACL {acl} of {file}"
    return hits[0], None


def find_acl_line(
    expect: Expect,
    pair: FlowPair,
    configs: tuple[Mapping[str, ParsedConfig], Mapping[str, ParsedConfig]],
    lookup: FilterLookup,
) -> LineFinding:
    """Find the ACL line responsible for a FAIL decided by an ACL (ADR 0006).

    The blocked trace (old for a DENY rule, new for an ALLOW rule) names the denying node and
    ACL. ``testFilters`` gives the line that ACL matches for the failing flow in each snapshot
    (experiment 8); each is mapped to its file line by its text, inside that ACL's block. An
    added line, or one changed in place (same sequence number), is responsible; otherwise a
    removed one is.

    Args:
        expect: The rule's ``expect``.
        pair: The failing flow and its traces.
        configs: The parsed old and new configs, keyed ``configs/<file>``.
        lookup: Asks ``testFilters`` (the M2 edge).

    Returns:
        The finding: the line and its fix, or a ``not_found_reason``.

    Raises:
        RootCauseError: If a value does not fit the result format.
    """
    old_configs, new_configs = configs
    denying = _denying_hop(_blocked_trace(expect, pair))
    if denying is None:
        return LineFinding(None, "the blocked trace names no ACL that denied the flow")
    hop, acl, interface = denying
    acl_name = display_text(acl, _SHOWN_CHARS)
    file = _file_of(new_configs, hop.node) or _file_of(old_configs, hop.node)
    if file is None:
        return LineFinding(None, f"no single config file of device {_quoted(hop.node)}")
    start = None if interface is None else f"@enter({hop.node}[{interface}])"
    matches = [lookup(name, hop.node, acl, pair.flow, start) for name in ("old", "new")]
    old_hit, old_problem = _match_hit(matches[0], old_configs, file, acl)
    new_hit, new_problem = _match_hit(matches[1], new_configs, file, acl)
    old_scope = _acl_lines(old_configs.get(file), acl)
    new_scope = _acl_lines(new_configs.get(file), acl)
    used = _UsedLines(
        old=old_hit,
        new=new_hit,
        old_kept=old_hit is not None and bool(_find_text(new_scope, old_hit.line.text)),
        new_existed=new_hit is not None and bool(_find_text(old_scope, new_hit.line.text)),
        same_slot=(
            old_hit is not None
            and new_hit is not None
            and _sequence(old_hit.line.text) is not None
            and _sequence(old_hit.line.text) == _sequence(new_hit.line.text)
        ),
    )
    fallback = new_scope[-1].line.number + 1 if new_scope else None
    finding = _classify(
        ResponsibleKind.ACL_LINE,
        (hop.node, file),
        used,
        lambda hit: _insert_point(hit, old_scope, new_scope, fallback),
    )
    if finding is not None:
        return finding
    problems = [p for p in (old_problem, new_problem) if p is not None]
    if problems:
        return LineFinding(None, f"ACL {acl_name} on {hop.node}: " + "; ".join(problems))
    shown = [
        f"{name}: {_quoted(m.line_content) if m and m.line_content else 'no line'}"
        for name, m in zip(("old", "new"), matches, strict=True)
    ]
    return LineFinding(
        None,
        f"ACL {acl_name} on {hop.node} matches lines that did not change ({', '.join(shown)}); "
        "the change that decides the flow is elsewhere",
    )


# ---------------------------------------------------------------- responsible route (pure)


def _routes(hop: Hop) -> tuple[Route, ...]:
    """The routes of a hop's ``Routing`` steps."""
    return tuple(route for step in hop.steps if step.type == _ROUTING_STEP for route in step.routes)


def _divergence(pair: FlowPair) -> tuple[str, tuple[Route, ...], tuple[Route, ...]] | None:
    """The first hop where the old and new traces used different routes on the same node."""
    for before, after in zip(pair.old.hops, pair.new.hops, strict=False):
        if before.node != after.node:
            return None
        old_routes, new_routes = _routes(before), _routes(after)
        if old_routes != new_routes:
            return before.node, old_routes, new_routes
    return None


def _next_hop_token(route: Route) -> str | None:
    """The ``ip route`` next-hop word for a Batfish next hop, or ``None`` if not one word."""
    kind, _, value = route.next_hop.partition(" ")
    if kind == "discard" and not value:
        return _NULL_INTERFACE
    if kind in {"ip", "interface"} and value and " " not in value:
        return value.lower()
    return None


def _route_hits(config: ParsedConfig | None, route: Route | None) -> list[_Hit]:
    """The static ``ip route`` lines of a config that define a Batfish route."""
    if config is None or route is None or route.protocol != _STATIC:
        return []
    token = _next_hop_token(route)
    try:
        network = ipaddress.ip_network(route.network, strict=False)
    except ValueError:
        return []
    hits: list[_Hit] = []
    for block in config.blocks:
        for line in block.lines:
            match = _IP_ROUTE.fullmatch(_key(line.text)[:_MAX_LINE_CHARS])
            if match is None or match[3].lower() != token:
                continue
            try:
                prefix = ipaddress.ip_network(f"{match[1]}/{match[2]}", strict=False)
            except ValueError:
                continue
            if prefix == network:
                hits.append(_Hit(line, block))
    return hits


def _all_hits(config: ParsedConfig | None) -> list[_Hit]:
    """Every line of a config that belongs to a block, in file order."""
    if config is None:
        return []
    return [_Hit(line, block) for block in config.blocks for line in block.lines]


def _route_text(route: Route) -> str:
    """A route for a reason: ``static 10.1.200.0/24 via ip 10.1.255.6``."""
    return f"{route.protocol} {route.network} via {route.next_hop}"[:_SHOWN_CHARS]


def find_route_line(
    pair: FlowPair, configs: tuple[Mapping[str, ParsedConfig], Mapping[str, ParsedConfig]]
) -> LineFinding:
    """Find the route line responsible for a FAIL not decided by an ACL (ADR 0006).

    At the first hop where the old and new traces used different routes (experiment 8), each
    snapshot's route is mapped to its static ``ip route`` line on that device. An added line, or
    one changed in place (same prefix), is responsible; otherwise a removed one is. A learned
    route (OSPF, connected) has no single line, so it gives a ``not_found_reason``.

    Args:
        pair: The failing flow and its traces.
        configs: The parsed old and new configs, keyed ``configs/<file>``.

    Returns:
        The finding: the line and its fix, or a ``not_found_reason``.

    Raises:
        RootCauseError: If a value does not fit the result format.
    """
    old_configs, new_configs = configs
    diverged = _divergence(pair)
    if diverged is None:
        return LineFinding(None, "the old and new paths use the same routes on every shared hop")
    node, old_routes, new_routes = diverged
    if len(old_routes) > 1 or len(new_routes) > 1:
        return LineFinding(None, f"{node} uses several routes for the flow; no single line")
    old_route = old_routes[0] if old_routes else None
    new_route = new_routes[0] if new_routes else None
    file = _file_of(new_configs, node) or _file_of(old_configs, node)
    if file is None:
        return LineFinding(None, f"no single config file of device {_quoted(node)}")
    old_config, new_config = old_configs.get(file), new_configs.get(file)
    old_found = _route_hits(old_config, old_route)
    new_found = _route_hits(new_config, new_route)
    old_hit = old_found[0] if len(old_found) == 1 else None
    new_hit = new_found[0] if len(new_found) == 1 else None
    old_scope, new_scope = _all_hits(old_config), _all_hits(new_config)
    used = _UsedLines(
        old=old_hit,
        new=new_hit,
        old_kept=old_hit is not None and bool(_find_text(new_scope, old_hit.line.text)),
        new_existed=new_hit is not None and bool(_find_text(old_scope, new_hit.line.text)),
        same_slot=(
            old_route is not None
            and new_route is not None
            and old_route.network == new_route.network
        ),
    )
    finding = _classify(
        ResponsibleKind.ROUTE,
        (node, file),
        used,
        lambda hit: _insert_point(hit, old_scope, new_scope, None),
    )
    if finding is not None:
        return finding
    shown = ", ".join(
        f"{name}: {_route_text(route) if route else 'no route'}"
        for name, route in (("old", old_route), ("new", new_route))
    )
    return LineFinding(
        None,
        f"the route used at {node} changed ({shown}) but no single static ip route line "
        "was added, removed or changed for it",
    )


# ---------------------------------------------------------------- fix verification (edge)


def fix_status(
    rule: RuleId,
    patched: Sequence[RuleVerdict],
    new: Mapping[RuleId, Verdict],
) -> tuple[FixStatus, str]:
    """Decide whether a fix is verified from the verdicts on the patched copy (ADR 0006).

    Args:
        rule: The FAIL rule the fix is for.
        patched: The ``changetwin`` verdicts on the patched copy.
        new: Every rule's ``changetwin`` verdict on the new snapshot.

    Returns:
        ``verified`` with a note, or ``not_verified`` with the reason.
    """
    by_rule = {verdict.rule: verdict for verdict in patched}
    missing = [str(r) for r in new if r not in by_rule]
    if rule not in by_rule or missing:
        names = ", ".join(sorted({*missing, *([str(rule)] if rule not in by_rule else [])}))
        return FixStatus.NOT_VERIFIED, f"the patched copy gave no verdict for {names}"
    target = by_rule[rule]
    if target.verdict != Verdict.PASS:
        detail = f": {target.reason}" if target.verdict == Verdict.UNKNOWN else ""
        return FixStatus.NOT_VERIFIED, reason_text(
            f"on the patched copy {rule} is {target.verdict}, not PASS{detail}"
        )
    broken = sorted(
        str(r)
        for r, before in new.items()
        if before == Verdict.PASS and by_rule[r].verdict == Verdict.FAIL
    )
    if broken:
        return FixStatus.NOT_VERIFIED, (
            f"the fix breaks {', '.join(broken)}: "
            "PASS on the new snapshot, FAIL on the patched copy"
        )
    return FixStatus.VERIFIED, (
        f"on the patched copy {rule} passes with C1 to C3 passed and no rule that passed "
        "turns to FAIL"
    )


def log_abandoned_outcome(
    case_id: str, rule: RuleId, future: Future[Sequence[RuleVerdict]]
) -> None:
    """Log how an abandoned fix check ended; its result is never used (issue #94).

    :class:`FixVerifier` attaches this as a done-callback when the time limit passes, so the end
    of the worker thread is never silent. It runs in the worker thread (or at once, if the work
    already ended) and only logs.

    Args:
        case_id: The case the fix check was for.
        rule: The FAIL rule the fix was for.
        future: The abandoned judge's future.
    """
    if future.cancelled():
        LOGGER.debug("case %s rule %s: the abandoned fix check never started", case_id, rule)
        return
    error = future.exception()
    if error is not None:
        LOGGER.warning(
            "case %s rule %s: the abandoned fix check ended with an error (result discarded): %s",
            case_id,
            rule,
            error,
        )
        return
    LOGGER.debug("case %s rule %s: the abandoned fix check ended (result discarded)", case_id, rule)


@dataclass(frozen=True)
class FixVerifier:
    """Checks a proposed fix on a patched copy of the new snapshot, within a time limit.

    The copy is made in a fresh temporary folder inside ``work_dir`` and deleted afterwards; the
    new snapshot folder is only read (``changetwin.ios_blocks.patched_copy``). The judge runs in a
    worker thread; when the time limit passes, the fix is ``not_verified`` ("timed out"), a
    WARNING names the case and rule, and the worker is abandoned: pybatfish cannot cancel a
    running question (``docs/batfish_notes.md`` experiment 9), so it is left to finish on its own,
    and :func:`log_abandoned_outcome` logs how it ended. Its result is discarded.

    What an abandoned worker can still do: the pipeline's judge only reads files and talks to
    Batfish. It may finish a Batfish request already sent (in its own uniquely named network,
    which ``BatfishClient.collect`` deletes when it ends), and an upload already under way may
    still use the temporary zip that pybatfish writes to the system temporary folder and removes
    after a successful upload (``docs/batfish_notes.md``, issue #94). It can no longer read the
    patched copy, which is deleted before :meth:`verify` returns, so a later step fails (and is
    logged). It never writes the case folder, the evidence or ``result.json``: results are built
    and written only by the calling thread.

    Attributes:
        new_dir: The new snapshot folder (with ``configs/``).
        work_dir: An existing folder for the temporary copy, outside ``new_dir``.
        judge: Runs Batfish, the gate and the ``changetwin`` verdicts on a folder.
        new_verdicts: Every rule's ``changetwin`` verdict on the new snapshot.
        time_limit: Seconds to wait for the judge.
        case_id: The case id, for the log.
    """

    new_dir: Path
    work_dir: Path
    judge: Judge
    new_verdicts: Mapping[RuleId, Verdict]
    time_limit: float = DEFAULT_VERIFY_SECONDS
    case_id: str = "-"

    def verify(self, rule: RuleId, edits: Sequence[LineEdit]) -> tuple[FixStatus, str]:
        """Apply the fix to a copy, judge it, and say whether it is verified.

        Args:
            rule: The FAIL rule the fix is for.
            edits: The fix's line edits.

        Returns:
            The status and its reason.
        """
        try:
            with make_patched_copy(self.new_dir, edits, self.work_dir) as copy:
                executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fix-verify")
                try:
                    future = executor.submit(self.judge, copy)
                    try:
                        patched = future.result(timeout=self.time_limit)
                    except FutureTimeoutError:
                        LOGGER.warning(
                            "case %s rule %s: fix verification timed out after %s s; "
                            "the worker thread is abandoned and its result will be discarded",
                            self.case_id,
                            rule,
                            self.time_limit,
                        )
                        future.add_done_callback(
                            lambda done: log_abandoned_outcome(self.case_id, rule, done)
                        )
                        raise
                finally:
                    executor.shutdown(wait=False, cancel_futures=True)
        except FutureTimeoutError:
            return FixStatus.NOT_VERIFIED, f"timed out after {self.time_limit:g} s"
        except ChangeTwinError as exc:
            LOGGER.warning("case %s rule %s: fix verification failed: %s", self.case_id, rule, exc)
            return FixStatus.NOT_VERIFIED, reason_text(
                f"the patched copy could not be checked: {exc}"
            )
        return fix_status(rule, patched, self.new_verdicts)


# ---------------------------------------------------------------- root cause (pure orchestration)


def build_root_cause(
    verdict: RuleVerdict,
    pair: FlowPair,
    configs: tuple[Mapping[str, ParsedConfig], Mapping[str, ParsedConfig]],
    lookup: FilterLookup,
    verifier: FixVerifier | None,
) -> RootCause:
    """Build the root cause of one ``changetwin`` FAIL (ADRs 0006, 0009, 0012).

    Args:
        verdict: The rule's ``changetwin`` verdict; it must be FAIL with C1 to C3 passed.
        pair: The failing flow and its traces (:func:`failing_flow`).
        configs: The parsed old and new configs, keyed ``configs/<file>``.
        lookup: Asks ``testFilters`` (the M2 edge).
        verifier: Checks the fix on a patched copy, or ``None`` to leave it ``not_verified``.

    Returns:
        The validated root cause.

    Raises:
        RootCauseError: If the verdict is not a ``changetwin`` FAIL whose gate passed, or a value
            does not fit the result format.
    """
    passed = all(status == CheckStatus.PASS for status in verdict.checks.statuses())
    if verdict.workflow != Workflow.CHANGETWIN or verdict.verdict != Verdict.FAIL or not passed:
        msg = (
            f"rule {verdict.rule}: a root cause is built only for a changetwin FAIL whose gate "
            f"passed (got {verdict.workflow} {verdict.verdict})"
        )
        raise _fail(msg)
    expect = verdict.traffic.expect
    blocked = _blocked_trace(expect, pair)
    if blocked.disposition in ACL_DISPOSITIONS:
        finding = find_acl_line(expect, pair, configs, lookup)
    else:
        finding = find_route_line(pair, configs)
    fix = None
    if finding.responsible is not None and finding.fix_action is not None:
        if verifier is None:
            status, note = FixStatus.NOT_VERIFIED, "verification was not run"
        else:
            status, note = verifier.verify(verdict.rule, finding.edits)
        line = finding.responsible
        fix = FixSuggestion(
            action=finding.fix_action,
            device=line.device,
            file=line.file,
            block=line.block,
            lines=finding.fix_lines,
            status=status,
            status_reason=reason_text(note),
        )
    not_found = None if finding.not_found_reason is None else reason_text(finding.not_found_reason)
    return RootCause(
        flow=schema_flow(pair.flow),
        old_path=trace_path(pair.old),
        new_path=trace_path(pair.new),
        old_disposition=_disposition(pair.old.disposition),
        new_disposition=_disposition(pair.new.disposition),
        responsible=finding.responsible,
        not_found_reason=not_found,
        fix=fix,
    )


# ---------------------------------------------------------------- unintended impact (pure)


def _dispositions(traces: Sequence[Trace]) -> tuple[Disposition, ...]:
    """Every disposition of some traces, as the format's enum, sorted, each once."""
    return tuple(sorted({_disposition(trace.disposition) for trace in traces}))


def _zone_of(inventory: Inventory, address: ipaddress.IPv4Address) -> str | None:
    """The zone whose subnet holds an address, or ``None``."""
    zones = [str(zone.name) for zone in inventory.zones if address in zone.cidr]
    return zones[0] if len(zones) == 1 else None


def _covers(rules: RulesFile, src_zone: str | None, flow: Flow) -> RuleId | None:
    """The first rule (R1 to R6) whose traffic the flow is, or ``None``."""
    for rule in rules.rules:
        if str(rule.src) != src_zone:
            continue
        if not any(
            flow.dst_ip == ip if isinstance(ip, ipaddress.IPv4Address) else flow.dst_ip in ip
            for ip in rule.dst_ips
        ):
            continue
        ports = {(flow.protocol, flow.dst_port)}
        if not rule.apps or any(ports & APP_PORTS[str(app)] for app in rule.apps):
            return rule.id
    return None


def _impact_flow(
    row: DifferentialFlow, src_zone: str, inventory: Inventory, rules: RulesFile
) -> ImpactFlow | None:
    """One changed flow of the impact query, or ``None`` when its success did not change."""
    old_ok = any(_success(trace) for trace in row.reference_traces)
    new_ok = any(_success(trace) for trace in row.snapshot_traces)
    if old_ok == new_ok:
        LOGGER.debug("impact row with unchanged success skipped: %s", row.flow)
        return None
    flow = schema_flow(row.flow)
    try:
        return ImpactFlow(
            flow=flow,
            src_zone=src_zone,
            dst_zone=_zone_of(inventory, flow.dst_ip),
            direction=ImpactDirection.NEWLY_ALLOWED if new_ok else ImpactDirection.NEWLY_BLOCKED,
            old_dispositions=_dispositions(row.reference_traces),
            new_dispositions=_dispositions(row.snapshot_traces),
            covered_by=_covers(rules, src_zone, flow),
        )
    except ValidationError as exc:
        raise _fail(f"an impact flow does not fit the result format: {exc}") from exc


def impact_report(
    answers: Sequence[RuleDifferential],
    inventory: Inventory,
    rules: RulesFile,
    gate_failure: str | None,
) -> Impact:
    """Build the unintended-impact section from the zone-bounded query (ADR 0007).

    Each answer is one source zone's ``differentialReachability`` (``zone_packets``, experiment 9).
    A row whose success did not change on either side is not an impact flow and is left out
    (logged). Identical flows are listed once. Flows are sorted (source zone, destination zone,
    flow), the first 50 are listed and every flow is counted in its group.

    Args:
        answers: One entry per source zone, named by the zone.
        inventory: The new snapshot's inventory.
        rules: The case's rules, for ``covered_by``.
        gate_failure: A reason when the gate failed for any rule (the list may miss flows), else
            ``None``.

    Returns:
        The validated section: ``incomplete_input`` when the gate failed, else ``capped`` or
        ``complete``.

    Raises:
        RootCauseError: If an answer names a zone not in the inventory, or a value does not fit.
    """
    zones = {str(zone.name) for zone in inventory.zones}
    unique: dict[object, ImpactFlow] = {}
    for answer in answers:
        if answer.name not in zones:
            raise _fail(f"impact answer {answer.name[:_SHOWN_CHARS]!r} is not a zone")
        for row in answer.flows:
            item = _impact_flow(row, answer.name, inventory, rules)
            if item is not None:
                unique.setdefault(item.sort_key(), item)
    flows = sorted(unique.values(), key=ImpactFlow.sort_key)
    counts: dict[tuple[str, str, str], int] = {}
    for item in flows:
        counts[item.group_key()] = counts.get(item.group_key(), 0) + 1
    if gate_failure is not None:
        status, reason = ImpactStatus.INCOMPLETE_INPUT, reason_text(gate_failure)
    elif len(flows) > MAX_IMPACT_FLOWS:
        status, reason = ImpactStatus.CAPPED, None
    else:
        status, reason = ImpactStatus.COMPLETE, None
    groups = tuple(
        ImpactGroup(
            src_zone=src or None,
            dst_zone=dst or None,
            direction=ImpactDirection(way),
            count=count,
        )
        for (src, dst, way), count in sorted(counts.items())
    )
    return Impact(
        status=status,
        status_reason=reason,
        flows_found=len(flows),
        flows=tuple(flows[:MAX_IMPACT_FLOWS]),
        groups=groups,
    )


def impact_unavailable(status: ImpactStatus, reason: str) -> Impact:
    """Build an impact section that lists nothing: the query timed out or failed (ADR 0007).

    Args:
        status: ``timed_out`` or ``error``.
        reason: Why, in plain words.

    Returns:
        The validated section with no flow.

    Raises:
        RootCauseError: If the status is not ``timed_out`` or ``error``.
    """
    if status not in {ImpactStatus.TIMED_OUT, ImpactStatus.ERROR}:
        raise _fail(f"an impact section without flows needs timed_out or error, not {status}")
    return Impact(
        status=status, status_reason=reason_text(reason), flows_found=0, flows=(), groups=()
    )
