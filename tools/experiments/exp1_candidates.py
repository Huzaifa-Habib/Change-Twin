"""Experiment 1: real IOS commands that Batfish flags (the "candidate hunt").

Each candidate is one real Cisco IOS line, with a Cisco command reference that documents it. The
fixture ``tests/integration/fixtures/experiments/hunt/`` holds **one device file per candidate**:
a copy of T1's ``edge.cfg`` with the candidate inserted in its natural place (inside ``GUEST_IN``,
inside interface Gi0/1, inside ``router ospf``, or at global level) and the hostname changed to the
candidate id. One file per candidate means an unrecognised line can never disturb the parsing of
another candidate.

For every file the script asks Batfish for ``fileParseStatus`` and ``parseWarning`` and then
classifies the candidate (:func:`classify`). For candidates inside ``GUEST_IN`` it also asks
``testFilters`` what Batfish does with an R1 packet (guest 10.1.10.10 to payroll 10.1.200.10,
tcp/443), which shows whether the flagged permit is kept or dropped. For candidates inside the
guest interface it asks ``interfaceProperties`` whether the interface is still active and still
has ``GUEST_IN`` inbound.

Never typos: every candidate in :data:`CANDIDATES` with ``purpose != "control"`` cites a Cisco
command reference. Controls are real lines included to show what Batfish accepts silently; they
are not candidates.

Example:
    uv run --group integration python -m tools.experiments.exp1_candidates
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from tools.experiments.common import (
    GUEST_IN_FIRST_LINE,
    Edit,
    FixtureSpec,
    fixture_dir,
    format_table,
    line_number_of,
    load_snapshot,
    read_t1_configs,
    records,
    render_fixture,
    run_main,
)

__all__ = [
    "CANDIDATES",
    "Candidate",
    "Classification",
    "Reference",
    "classify",
    "fixture_specs",
    "main",
    "probe_lines",
    "summarise",
]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp1")

FIXTURE_NAME = "hunt"
SNAPSHOT_NAME = "exp1-hunt"
GUEST_IF_ANCHOR = " ip access-group GUEST_IN in"
END_ANCHOR = "end"

Context = Literal["acl", "interface", "ospf", "ospf_interface", "global"]
Purpose = Literal["acl_permit", "path_interface", "routing", "global", "control"]
Classification = Literal["UNRECOGNIZED", "WARNING_ONLY", "WARNING_ELSEWHERE", "NOT_FLAGGED"]


@dataclass(frozen=True)
class Reference:
    """A Cisco command reference page that documents a command.

    Attributes:
        title: The page title as Cisco publishes it.
        url: The page URL.
    """

    title: str
    url: str


SEC_M_TO_R = Reference(
    "Cisco IOS Security Command Reference: Commands M to R - pac key through port-misuse",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/m1/sec-m1-cr-book/sec-cr-p1.html",
)
SEC_A_TO_C = Reference(
    "Cisco IOS Security Command Reference: Commands A to C - aaa max-sessions through algorithm",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/a1/sec-a1-cr-book/sec-cr-a2.html",
)
SEC_D_TO_L_I1 = Reference(
    "Cisco IOS Security Command Reference: Commands D to L - "
    "icmp idle-timeout through ip http ezvpn",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/d1/sec-d1-cr-book/sec-cr-i1.html",
)
SEC_D_TO_L_I2 = Reference(
    "Cisco IOS Security Command Reference: Commands D to L - ip inspect through ip security strip",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/d1/sec-d1-cr-book/sec-cr-i2.html",
)
IP_ROUTING_PI = Reference(
    "Cisco IOS IP Routing: Protocol-Independent Command Reference - "
    "IP Routing Protocol-Independent Commands: A through R",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_pi/command/iri-cr-book/iri-cr-a1.html",
)
OSPF_A = Reference(
    "Cisco IOS IP Routing: OSPF Command Reference - "
    "OSPF Commands: A through ip ospf demand-circuit",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_ospf/command/iro-cr-book/m_ospf-a1.html",
)
OSPF_I = Reference(
    "Cisco IOS IP Routing: OSPF Command Reference - "
    "OSPF Commands: ip ospf fast-reroute per-prefix through R",
    "https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_ospf/command/iro-cr-book/m_ospf-i1.html",
)

PERMIT = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
"""The demo permit (guest to payroll, https) without its leading space."""

PERMIT_IP = "5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10"
"""The generic-protocol form of the permit. Cisco documents ``option`` only in this form of
``permit (IP)``, not in its ``tcp`` form, so the ``option`` candidates use it."""


@dataclass(frozen=True)
class Candidate:
    """One real IOS line to test.

    Attributes:
        cid: A short id, also the hostname of its fixture file.
        context: Where the line goes (see the module docstring).
        line: The line itself, without indentation (the context adds one space where needed).
        purpose: ``acl_permit`` (can carry the demo permit, inside ``GUEST_IN``),
            ``path_interface`` (inside an interface on the rule path), ``routing`` (routing
            block), ``global`` (a global line outside any dependency block), or ``control``.
        reference: The Cisco page documenting it (``None`` only for controls and for flagged
            lines whose reference we could not confirm).
        keyword: The keyword or command name the reference documents.
        prelude: Global lines placed before ``end`` (for example a ``time-range`` definition).
    """

    cid: str
    context: Context
    line: str
    purpose: Purpose
    reference: Reference | None
    keyword: str
    prelude: tuple[str, ...] = ()


def _acl(
    cid: str,
    extra: str,
    keyword: str,
    *,
    prelude: tuple[str, ...] = (),
    reference: Reference = SEC_M_TO_R,
) -> Candidate:
    """Build an ACL candidate: the demo permit with ``extra`` appended."""
    return Candidate(cid, "acl", f"{PERMIT} {extra}", "acl_permit", reference, keyword, prelude)


def _acl_ip(cid: str, extra: str, keyword: str) -> Candidate:
    """Build an ACL candidate on the generic ``permit ip`` form, with ``extra`` appended."""
    return Candidate(cid, "acl", f"{PERMIT_IP} {extra}", "acl_permit", SEC_M_TO_R, keyword)


def _control(cid: str, context: Context, line: str) -> Candidate:
    """Build a control line (not a candidate; no reference needed)."""
    return Candidate(cid, context, line, "control", None, "control")


TIME_RANGE_DEF = ("time-range WORKHOURS", " periodic weekdays 8:00 to 18:00", "!")

CANDIDATES: tuple[Candidate, ...] = (
    # --- extra clauses on the demo permit inside GUEST_IN (permit / permit (IP) syntax)
    _acl("a01", "log GUESTTAG", "log user-defined-cookie"),
    _acl("a02", "log-input GUESTTAG", "log-input [word]", reference=SEC_A_TO_C),
    _acl("a03", "time-range WORKHOURS", "time-range"),
    _acl("a04", "time-range WORKHOURS", "time-range", prelude=TIME_RANGE_DEF),
    _acl("a05", "match-any +syn +ack", "match-any"),
    _acl("a06", "match-all +syn -ack", "match-all"),
    _acl_ip("a07", "option record-route", "option"),
    _acl_ip("a08", "option any-options", "option"),
    _acl("a09", "precedence 5", "precedence"),
    _acl("a10", "tos max-reliability", "tos"),
    _acl("a11", "ttl range 1 255", "ttl"),
    _acl("a12", "ttl eq 64", "ttl"),
    _acl("a13", "log-input", "log-input", reference=SEC_A_TO_C),
    _acl("a14", "fragments", "fragments"),
    # --- interface lines on the guest interface (edge Gi0/1, on the R1 and R2 path)
    Candidate(
        "i01", "interface", "ip inspect GUEST_FW in", "path_interface", SEC_D_TO_L_I2, "ip inspect"
    ),
    Candidate(
        "i02",
        "interface",
        "ip admission GUEST_AUTH",
        "path_interface",
        SEC_D_TO_L_I1,
        "ip admission",
    ),
    Candidate(
        "i03",
        "interface",
        "ip policy route-map GUEST_PBR",
        "path_interface",
        IP_ROUTING_PI,
        "ip policy route-map",
    ),
    # --- OSPF interface lines (for T2 and T3, which run OSPF)
    Candidate(
        "o01",
        "ospf_interface",
        "ip ospf flood-reduction",
        "routing",
        OSPF_I,
        "ip ospf flood-reduction",
    ),
    Candidate(
        "o02",
        "ospf_interface",
        "ip ospf ttl-security hops 1",
        "routing",
        OSPF_I,
        "ip ospf ttl-security",
    ),
    Candidate(
        "o03",
        "ospf_interface",
        "ip ospf database-filter all out",
        "routing",
        OSPF_A,
        "ip ospf database-filter all out",
    ),
    Candidate(
        "o04",
        "ospf_interface",
        "ip ospf prefix-suppression",
        "routing",
        OSPF_I,
        "ip ospf prefix-suppression",
    ),
    Candidate(
        "o05",
        "ospf_interface",
        "ip ospf resync-timeout 40",
        "routing",
        OSPF_I,
        "ip ospf resync-timeout",
    ),
    Candidate("o06", "ospf_interface", "ip ospf lls disable", "routing", OSPF_I, "ip ospf lls"),
    # --- router ospf lines
    Candidate("o07", "ospf", "prefix-suppression", "routing", OSPF_I, "prefix-suppression"),
    Candidate("o08", "ospf", "ttl-security all-interfaces hops 1", "routing", None, "ttl-security"),
    Candidate("o09", "ospf", "maximum-paths 4", "routing", None, "maximum-paths"),
    # --- global lines
    Candidate(
        "g01",
        "global",
        "ip route static bfd GigabitEthernet0/0 10.1.255.2",
        "routing",
        IP_ROUTING_PI,
        "ip route static bfd",
    ),
    Candidate("g02", "global", "ip route profile", "routing", IP_ROUTING_PI, "ip route profile"),
    Candidate(
        "g03", "global", "access-list compiled", "global", SEC_A_TO_C, "access-list compiled"
    ),
    # --- controls: real lines included to see what Batfish accepts without any warning
    _control("c01", "acl", f"{PERMIT} reflect GUESTREFLECT"),
    _control("c02", "acl", "5 evaluate GUESTREFLECT"),
    _control("c03", "acl", f"{PERMIT} dscp af11"),
    _control("c04", "acl", f"{PERMIT} established"),
    _control("c05", "acl", f"{PERMIT} log"),
    _control("c06", "interface", "ip verify unicast source reachable-via rx"),
    _control("c07", "interface", "standby 1 ip 10.1.10.254"),
    _control("c08", "ospf_interface", "ip ospf bfd"),
    _control("c09", "global", "ip route 10.1.200.0 255.255.255.0 10.1.255.2 track 1"),
    _control("c10", "ospf", "nsf"),
)
"""Every line tested. Candidates first, then controls."""

OSPF_BLOCK = ("router ospf 1", " network 10.1.255.0 0.0.0.3 area 0")


def _edits(candidate: Candidate) -> tuple[Edit, ...]:
    """Return the edits that put one candidate into a copy of ``edge.cfg``.

    Args:
        candidate: The candidate.

    Returns:
        The edits, in order.
    """
    indented = f" {candidate.line}"
    edits: list[Edit] = []
    if candidate.context == "acl":
        edits.append(Edit("edge.cfg", "insert_before", GUEST_IN_FIRST_LINE, (indented,)))
    elif candidate.context in ("interface", "ospf_interface"):
        edits.append(Edit("edge.cfg", "insert_after", GUEST_IF_ANCHOR, (indented,)))
    tail: list[str] = list(candidate.prelude)
    if candidate.context == "ospf":
        tail += [*OSPF_BLOCK, indented, "!"]
    elif candidate.context == "ospf_interface":
        tail += [*OSPF_BLOCK, "!"]
    elif candidate.context == "global":
        tail += [candidate.line, "!"]
    if tail:
        edits.append(Edit("edge.cfg", "insert_before", END_ANCHOR, tuple(tail)))
    return tuple(edits)


def fixture_specs() -> list[FixtureSpec]:
    """Return one fixture spec per candidate, all in the ``hunt`` folder.

    Returns:
        The specs, named ``hunt/<cid>``.
    """
    return [
        FixtureSpec(
            f"{FIXTURE_NAME}/{c.cid}",
            f"edge.cfg with {c.line!r} ({c.context})",
            _edits(c),
            hostname=c.cid,
        )
        for c in CANDIDATES
    ]


def probe_lines(base: Mapping[str, str]) -> dict[str, int]:
    """Return the 1-based line number of each candidate's line in its rendered file (pure).

    Args:
        base: The T1 config texts.

    Returns:
        Candidate id to line number.
    """
    result: dict[str, int] = {}
    for candidate, spec in zip(CANDIDATES, fixture_specs(), strict=True):
        text = render_fixture(spec, base)[f"{candidate.cid}.cfg"]
        result[candidate.cid] = line_number_of(text, candidate.line)
    return result


def classify(status: str, warning_lines: Sequence[int], probe_line: int) -> Classification:
    """Classify one candidate from its file status and the lines Batfish warned about (pure).

    Args:
        status: The file's ``fileParseStatus`` status.
        warning_lines: The ``parseWarning.Line`` values for the file.
        probe_line: The 1-based line of the candidate in the file.

    Returns:
        ``UNRECOGNIZED`` if the file is ``PARTIALLY_UNRECOGNIZED`` and a warning is on the
        candidate line; ``WARNING_ONLY`` if a warning is on the line but the file still
        ``PASSED``; ``WARNING_ELSEWHERE`` if there are warnings but none on the line;
        ``NOT_FLAGGED`` if there is no warning.
    """
    if probe_line in warning_lines:
        return "UNRECOGNIZED" if status == "PARTIALLY_UNRECOGNIZED" else "WARNING_ONLY"
    if warning_lines:
        return "WARNING_ELSEWHERE"
    return "NOT_FLAGGED"


@dataclass(frozen=True)
class Outcome:
    """What Batfish said about one candidate.

    Attributes:
        candidate: The candidate.
        probe_line: Its 1-based line.
        status: The file's parse status.
        warnings: ``(Line, Text, Comment)`` of each parse warning in the file, as returned.
        classification: From :func:`classify`.
        detail: Extra evidence (the ``testFilters`` or ``interfaceProperties`` answer), or ``""``.
    """

    candidate: Candidate
    probe_line: int
    status: str
    warnings: tuple[tuple[int, str, str], ...]
    classification: Classification
    detail: str


def summarise(outcomes: Sequence[Outcome]) -> dict[str, list[str]]:
    """Group the flagged non-control candidates by classification (pure).

    Args:
        outcomes: One outcome per candidate.

    Returns:
        Classification to the list of candidate ids, controls excluded.
    """
    groups: dict[str, list[str]] = {}
    for outcome in outcomes:
        if outcome.candidate.purpose == "control":
            continue
        groups.setdefault(outcome.classification, []).append(outcome.candidate.cid)
    return groups


def _filter_detail(session: Any, node: str) -> str:
    """Ask ``testFilters`` what GUEST_IN on ``node`` does with an R1 packet.

    Args:
        session: A pybatfish session with the hunt snapshot loaded.
        node: The candidate's hostname.

    Returns:
        ``Action | Line_Content`` as Batfish returned them.
    """
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps="10.1.10.10", dstIps="10.1.200.10", ipProtocols=["tcp"], dstPorts="443"
    )
    rows = records(
        session.q.testFilters(headers=headers, nodes=node, filters="GUEST_IN").answer().frame()
    )
    return "; ".join(f"testFilters R1: {row['Action']} | {row['Line_Content']}" for row in rows)


def _interface_detail(session: Any, node: str) -> str:
    """Ask ``interfaceProperties`` about the guest interface on ``node``.

    Args:
        session: A pybatfish session with the hunt snapshot loaded.
        node: The candidate's hostname.

    Returns:
        ``Active`` and ``Incoming_Filter_Name`` of Gi0/1 as Batfish returned them.
    """
    rows = records(
        session.q.interfaceProperties(
            nodes=node,
            interfaces="GigabitEthernet0/1",
            properties="Active,Incoming_Filter_Name",
        )
        .answer()
        .frame()
    )
    return "; ".join(
        f"Gi0/1 Active={row['Active']} Incoming_Filter_Name={row['Incoming_Filter_Name']}"
        for row in rows
    )


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 1 and log every result.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused beyond the common ones).

    Returns:
        0.
    """
    del args
    snapshot = load_snapshot(session, fixture_dir(FIXTURE_NAME), SNAPSHOT_NAME)
    status = {
        str(row["File_Name"]): str(row["Status"])
        for row in records(session.q.fileParseStatus().answer().frame())
    }
    warnings = records(session.q.parseWarning().answer().frame())
    lines = probe_lines(read_t1_configs())
    outcomes: list[Outcome] = []
    for candidate in CANDIDATES:
        file = f"configs/{candidate.cid}.cfg"
        mine = tuple(
            (int(str(w["Line"])), str(w["Text"]), str(w["Comment"]))
            for w in warnings
            if w["Filename"] == file
        )
        detail = ""
        if candidate.context == "acl":
            detail = _filter_detail(session, candidate.cid)
        elif candidate.context in ("interface", "ospf_interface"):
            detail = _interface_detail(session, candidate.cid)
        outcomes.append(
            Outcome(
                candidate,
                lines[candidate.cid],
                status[file],
                mine,
                classify(status[file], [w[0] for w in mine], lines[candidate.cid]),
                detail,
            )
        )
    table = [
        {
            "Id": o.candidate.cid,
            "Context": o.candidate.context,
            "Line": o.probe_line,
            "Status": o.status,
            "Class": o.classification,
            "Candidate": o.candidate.line,
        }
        for o in outcomes
    ]
    LOGGER.info("snapshot %s:\n%s", snapshot, format_table(table))
    for o in outcomes:
        for line, text, comment in o.warnings:
            LOGGER.info(
                "%s parseWarning Line=%d Text=%r Comment=%r", o.candidate.cid, line, text, comment
            )
        if o.detail:
            LOGGER.info("%s %s", o.candidate.cid, o.detail)
    LOGGER.info("summary (controls excluded): %s", summarise(outcomes))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 1 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
