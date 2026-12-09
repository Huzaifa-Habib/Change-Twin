"""Unit, property, security and regression tests for :mod:`changetwin.acl_lint` (Phase 2 task 11).

No Batfish is needed. The comparison with Batfish ``filterLineReachability`` is in
``tests/integration/test_acl_lint_batfish.py``.
"""

from __future__ import annotations

import ast
import copy
import inspect
import logging
import time
import typing
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import acl_lint
from changetwin.acl_lint import (
    MAX_LINE_CHARS,
    MESSAGES,
    LintReport,
    NotUnderstood,
    UnreachableLine,
    confirm_with_batfish,
    lint_change,
    parse_unreachable_rows,
    watched_acls,
)
from changetwin.errors import ChangeTwinError, LintError
from changetwin.inventory import load_network
from changetwin.ios_blocks import ParsedConfig, parse_config, read_snapshot
from changetwin.schema import LintCode, LintFinding

ROOT = Path(__file__).parents[2]
MODULE_FILE = Path(acl_lint.__file__)
EDGE = "configs/edge.cfg"
GUEST = "ip access-list extended GUEST_IN"
FIXTURES = ROOT / "tests" / "integration" / "fixtures" / "experiments"
ADDED_LINE = 3
"""The line number of the line the one-line tests add (header 1, remark 2)."""
CAP = 2
"""The finding cap used by the truncation test."""
SECONDS_LIMIT = 2.0
"""Generous wall-clock bound for one adversarial line (linear work takes milliseconds)."""


def acl(header: str, *lines: str, indent: bool = True) -> str:
    """Return config text: an ACL block (indented lines unless numbered) and a closing ``!``."""
    prefix = " " if indent else ""
    return header + "\n" + "".join(prefix + line + "\n" for line in lines) + "!\n"


def snap(text: str, file: str = EDGE) -> dict[str, ParsedConfig]:
    """Return a one-file snapshot."""
    return {file: parse_config(text, file)}


def run(
    old: str, new: str, watched: dict[str, frozenset[str]] | None = None, file: str = EDGE
) -> LintReport:
    """Lint one file's change."""
    return lint_change(snap(old, file), snap(new, file), watched)


def codes(report: LintReport) -> list[tuple[str, int]]:
    """Return ``(code, line)`` of every finding."""
    return [(f.code.value, f.line) for f in report.findings]


GUEST_OLD = acl(
    GUEST,
    "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
    "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
    "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
)


# ---------------------------------------------------------------- one fixture per code


def test_permit_ip_any_any_positive() -> None:
    new = acl(
        GUEST, "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255", "15 permit ip any any"
    )
    old = acl(GUEST, "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255")
    report = run(old, new)
    assert codes(report) == [("PERMIT_IP_ANY_ANY", 3)]
    finding = report.findings[0]
    assert finding.text == "15 permit ip any any"
    assert finding.message == MESSAGES[LintCode.PERMIT_IP_ANY_ANY]
    assert finding.batfish_confirmed is None
    assert report.is_complete()


@pytest.mark.parametrize(
    "line",
    [
        "permit ip 0.0.0.0 255.255.255.255 0.0.0.0 255.255.255.255",
        "permit ip any 0.0.0.0 255.255.255.255",
        "PERMIT IP ANY ANY",
    ],
)
def test_permit_ip_any_any_spelled_out_forms(line: str) -> None:
    report = run(
        acl(GUEST, "deny ip host 10.1.10.5 any"), acl(GUEST, "deny ip host 10.1.10.5 any", line)
    )
    assert ("PERMIT_IP_ANY_ANY", 3) in codes(report)


def test_permit_any_in_standard_acl_is_flagged() -> None:
    header = "ip access-list standard MGMT"
    report = run(
        acl(header, "permit host 10.1.99.5"), acl(header, "permit host 10.1.99.5", "permit any")
    )
    assert ("PERMIT_IP_ANY_ANY", 3) in codes(report)


@pytest.mark.parametrize(
    "line",
    [
        "permit tcp any any",  # one protocol only
        "permit ip any host 10.1.200.10",
        "deny ip any any",
        "permit tcp any any established",
    ],
)
def test_permit_ip_any_any_negative(line: str) -> None:
    report = run(acl(GUEST, "remark x"), acl(GUEST, "remark x", line))
    assert "PERMIT_IP_ANY_ANY" not in [c for c, _ in codes(report)]


def test_permit_ip_any_any_unchanged_line_is_not_flagged() -> None:
    old = acl(GUEST, "permit ip any any")
    new = acl(GUEST, "permit ip any any", "remark changed")
    assert run(old, new).findings == ()


def test_deny_removed_above_permit_positive() -> None:
    new = acl(
        GUEST,
        "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
        "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
    )
    report = run(GUEST_OLD, new)
    assert codes(report) == [("DENY_REMOVED_ABOVE_PERMIT", 2)]
    finding = report.findings[0]
    assert finding.text == "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"
    assert "line 3 of the old file" in finding.message


def test_deny_removed_below_every_permit_is_not_flagged() -> None:
    old = acl(GUEST, "10 permit tcp any any eq www", "20 deny ip any any")
    new = acl(GUEST, "10 permit tcp any any eq www")
    assert run(old, new).findings == ()


def test_deny_changed_to_logging_deny_is_not_flagged() -> None:
    new = acl(
        GUEST,
        "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255 log",
        "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
        "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
    )
    assert "DENY_REMOVED_ABOVE_PERMIT" not in [c for c, _ in codes(run(GUEST_OLD, new))]


def test_deny_removed_with_whole_acl_removed() -> None:
    report = run(GUEST_OLD, "hostname edge\n")
    assert codes(report) == [("DENY_REMOVED_ABOVE_PERMIT", 2)]


def test_shadowed_line_positive_matches_experiment_10() -> None:
    new = acl(
        GUEST,
        "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
        "15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443",
        "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
        "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
    )
    report = run(GUEST_OLD, new)
    assert codes(report) == [("SHADOWED_LINE", 3)]
    assert "line 2 above it" in report.findings[0].message


def test_shadowed_line_negative_when_not_fully_covered() -> None:
    new = acl(
        GUEST,
        "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
        "15 permit tcp 10.1.11.0 0.0.0.255 host 10.1.200.10 eq 443",
    )
    old = acl(GUEST, "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255")
    assert run(old, new).findings == ()


def test_shadowing_line_positive_matches_experiment_10() -> None:
    new = acl(
        GUEST,
        "5 deny ip 10.1.10.0 0.0.0.255 any",
        "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
        "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
        "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
    )
    report = run(GUEST_OLD, new)
    assert codes(report) == [("SHADOWING_LINE", 2)]
    assert "3 later line(s), first at line 3" in report.findings[0].message


def test_shadowing_line_negative_for_narrower_added_line() -> None:
    new = acl(
        GUEST,
        "5 deny tcp 10.1.10.0 0.0.0.255 any eq 22",
        "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
        "20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
        "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
    )
    assert run(GUEST_OLD, new).findings == ()


def test_deny_without_log_positive_and_negative() -> None:
    old = acl(GUEST, "10 permit tcp any any eq www")
    new = acl(GUEST, "5 deny ip host 10.1.10.66 any", "10 permit tcp any any eq www")
    watched = {"edge": frozenset({"GUEST_IN"})}
    assert codes(run(old, new, watched)) == [("DENY_WITHOUT_LOG", 2)]
    assert run(old, new, {"edge": frozenset({"OTHER"})}).findings == ()
    assert run(old, new).findings == ()
    logged = acl(GUEST, "5 deny ip host 10.1.10.66 any log", "10 permit tcp any any eq www")
    assert run(old, logged, watched).findings == ()
    log_input = acl(
        GUEST, "5 deny ip host 10.1.10.66 any log-input", "10 permit tcp any any eq www"
    )
    assert run(old, log_input, watched).findings == ()


def test_deny_without_log_on_numbered_acl() -> None:
    old = "access-list 101 permit tcp any any eq www\n"
    new = "access-list 101 deny ip host 10.1.10.66 any\naccess-list 101 permit tcp any any eq www\n"
    report = run(old, new, {"edge": frozenset({"101"})})
    assert codes(report) == [("DENY_WITHOUT_LOG", 1)]


# ---------------------------------------------------------------- watched ACLs from the inventory


def test_watched_acls_on_t1_are_the_guest_and_printer_acls() -> None:
    network = load_network(ROOT / "networks" / "T1", base=ROOT / "networks")
    snapshot = read_snapshot(ROOT / "networks" / "T1")
    assert watched_acls(network.inventory, network.rules, snapshot) == {
        "edge": frozenset({"GUEST_IN", "PRINTER_IN"})
    }


@pytest.mark.parametrize("topology", ["T2", "T3"])
def test_watched_acls_on_t2_t3_name_only_defined_acls(topology: str) -> None:
    network = load_network(ROOT / "networks" / topology, base=ROOT / "networks")
    snapshot = read_snapshot(ROOT / "networks" / topology)
    watched = watched_acls(network.inventory, network.rules, snapshot)
    assert watched
    for device, names in watched.items():
        config = next(c for f, c in snapshot.items() if Path(f).stem == device)
        assert all(config.acl_blocks(name) for name in names)


def test_watched_acls_skip_missing_configs_and_bad_file_names() -> None:
    network = load_network(ROOT / "networks" / "T1", base=ROOT / "networks")
    snapshot = {"configs/Bad Name.cfg": parse_config("hostname x\n")}
    assert watched_acls(network.inventory, network.rules, snapshot) == {}


def test_watched_acls_with_a_device_destination_use_the_source_zone() -> None:
    network = load_network(ROOT / "networks" / "T1", base=ROOT / "networks")
    rules = network.rules.model_copy(
        update={
            "rules": tuple(
                rule.model_copy(update={"dst": None, "dst_devices": ("dc",)})
                if rule.id.value == "R1"
                else rule
                for rule in network.rules.rules
            )
        }
    )
    snapshot = read_snapshot(ROOT / "networks" / "T1")
    # R1 now names only "guest"; with R5 (printer, staff) edge still has both ACLs watched.
    assert watched_acls(network.inventory, rules, snapshot) == {
        "edge": frozenset({"GUEST_IN", "PRINTER_IN"})
    }


# ---------------------------------------------------------------- the line reader


@pytest.mark.parametrize(
    ("covering", "covered"),
    [
        ("deny ip any any", "permit tcp host 1.2.3.4 any eq 80"),
        ("deny tcp any any", "permit tcp any any eq 80 443"),
        ("deny tcp any any range 1 1000", "permit tcp any any eq 80"),
        ("deny tcp any any gt 1000", "permit tcp any any range 2000 3000"),
        ("deny tcp any any lt 1000", "permit tcp any any eq ftp"),
        ("deny tcp any any neq 22", "permit tcp any any eq telnet"),
        ("deny udp any any eq domain ntp", "permit udp any any eq 53"),
        ("deny udp any eq bootpc any", "permit udp host 10.0.0.1 eq 68 any"),
        ("deny tcp any any", "permit tcp any any established"),
        ("deny 47 any any", "permit gre any any"),
        ("deny icmp any any", "permit icmp host 1.1.1.1 any log"),
        ("deny ip 10.0.0.0 0.255.0.255 any", "permit ip 10.7.0.9 0.0.0.255 any"),
    ],
)
def test_extended_cover_relations(covering: str, covered: str) -> None:
    report = run(acl(GUEST, covering), acl(GUEST, covering, covered))
    assert ("SHADOWED_LINE", 3) in codes(report)
    assert report.is_complete()


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("deny tcp any any eq 80", "permit udp any any eq 80"),
        ("deny tcp any any established", "permit tcp any any"),
        ("deny tcp any any range 1 79", "permit tcp any any eq 80"),
        ("deny tcp any any neq 80", "permit tcp any any eq www"),
        ("deny ip 10.0.0.0 0.255.0.255 any", "permit ip 10.7.0.9 0.0.255.255 any"),
        ("deny ip host 10.0.0.1 any", "permit ip 10.0.0.0 0.0.0.1 any"),
        ("deny udp any any", "permit ip any any"),
    ],
)
def test_extended_non_cover_relations(first: str, second: str) -> None:
    report = run(acl(GUEST, first), acl(GUEST, first, second))
    assert "SHADOWED_LINE" not in [c for c, _ in codes(report)]
    assert report.is_complete()


@pytest.mark.parametrize(
    "line",
    [
        "permit 10.1.20.5",
        "permit 10.1.20.0 0.0.0.255 log",
        "permit 10.1.20.5 log",
        "permit host 10.1.20.5",
        "10 deny any log",
    ],
)
def test_standard_named_lines_are_understood(line: str) -> None:
    header = "ip access-list standard MGMT"
    report = run(acl(header, "remark a"), acl(header, "remark a", line))
    assert report.is_complete(), report.not_understood


def test_standard_cover_relations() -> None:
    header = "ip access-list standard MGMT"
    new = acl(header, "deny 10.1.20.0 0.0.0.255", "permit 10.1.20.5", "permit host 10.1.21.1")
    report = run(acl(header, "deny 10.1.20.0 0.0.0.255"), new)
    assert codes(report) == [("SHADOWED_LINE", 3)]


@pytest.mark.parametrize("number", ["10", "1300"])
def test_numbered_standard_acl(number: str) -> None:
    old = f"access-list {number} permit 10.1.20.0 0.0.0.255\n"
    new = old + f"access-list {number} permit host 10.1.20.7\naccess-list {number} remark note\n"
    report = run(old, new)
    assert codes(report) == [("SHADOWED_LINE", 2)]
    assert report.is_complete()


@pytest.mark.parametrize("number", ["101", "2000"])
def test_numbered_extended_acl(number: str) -> None:
    old = f"access-list {number} permit tcp any any eq www\n"
    new = f"access-list {number} deny ip any any\n" + old
    report = run(old, new)
    assert codes(report) == [("SHADOWING_LINE", 1)]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("permit tcp any any eq 443 log GUESTTAG", "a word after the match"),
        ("permit icmp any any echo", "a word after the match"),
        ("permit ip any any fragments", "a word after the match"),
        ("permit tcp any any time-range WORK", "a word after the match"),
        ("permit ip any any log log", "a word after the match"),
        ("permit udp any any established", "a word after the match"),
        ("permit tcp any any established established", "a word after the match"),
        ("permit ip object-group A any", "dotted IPv4 address"),
        ("permit ip 10.1.1.300 0.0.0.255 any", "dotted IPv4 address"),
        ("permit ip 010.1.1.1 0.0.0.0 any", "dotted IPv4 address"),
        ("permit ip host", "line ends where a host address"),
        ("permit ip 10.1.1.0", "line ends where a wildcard"),
        ("permit tcp any any eq https", "a port is not"),
        ("permit tcp any any eq 70000", "a port is not"),
        ("permit tcp any any lt 0", "matches no port"),
        ("permit tcp any any gt 65535", "matches no port"),
        ("permit tcp any any range 90 80", "matches no port"),
        ("permit tcp any any range 80", "the end of a port range"),
        ("permit bogus any any", "the protocol"),
        ("permit 256 any any", "the protocol"),
        ("permit", "a protocol"),
        ("evaluate REFLECT", "only permit, deny and remark"),
        ("dynamic TEST permit ip any any", "only permit, deny and remark"),
        ("0 permit ip any any", "sequence number is out of range"),
        ("99999999999 permit ip any any", "only permit, deny and remark"),
        ("10", "sequence number and nothing else"),
        ("permit ip any any é", "printable ASCII"),
        ("permit ip any any \x01", "printable ASCII"),
        ("permit ip any any" + " " * MAX_LINE_CHARS, "longer than"),
    ],
)
def test_lines_not_understood_are_listed_not_guessed(line: str, reason: str) -> None:
    report = run(acl(GUEST, "remark a"), acl(GUEST, "remark a", line))
    assert not report.is_complete()
    items = [n for n in report.not_understood if n.line == ADDED_LINE]
    assert len(items) == 1, report.not_understood
    assert reason in items[0].reason
    assert items[0].block == GUEST
    assert items[0].text == line.strip()
    assert report.incomplete_blocks() == {(EDGE, GUEST)}


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (
            "access-list 200 permit 0x0800 0x0000\n",
            "access-list 200 permit 0x0806 0x0000\n",
            "ACL header form",
        ),
        (
            "access-list 10 permit any\n",
            "access-list 10 permit any\n access-list 10 deny any\n",
            "numbered ACL line form",
        ),
        (
            "hostname e\n",
            acl("ip access-list extended NAME extra", "permit ip any any"),
            "words after the ACL name",
        ),
    ],
)
def test_blocks_not_understood(old: str, new: str, reason: str) -> None:
    report = run(old, new)
    assert not report.is_complete()
    assert any(reason in n.reason for n in report.not_understood), report.not_understood


def test_ip_access_list_of_other_type_is_not_an_acl_block() -> None:
    # ios_blocks gives such a header kind OTHER, so the lint never sees it.
    old = acl("ip access-list role-based X", "permit ip")
    new = acl("ip access-list role-based X", "permit ip", "deny ip")
    assert run(old, new) == LintReport()


def test_acl_type_refuses_other_header_forms() -> None:
    assert acl_lint._acl_type("ip access-list resequence X") is None
    assert acl_lint._acl_type("access-list abc") is None
    assert acl_lint._acl_type("hostname x") is None


def test_comment_lines_inside_acl_are_ignored() -> None:
    old = acl(GUEST, "10 deny ip any host 10.1.200.10")
    new = acl(GUEST, "10 deny ip any host 10.1.200.10", "!", "20 permit tcp any any eq www")
    assert run(old, new).is_complete()


# ---------------------------------------------------------------- order, limits, file names


@pytest.mark.parametrize(
    "lines",
    [
        ("20 deny ip any any", "10 permit tcp any any eq www"),
        ("10 deny ip any any", "permit tcp any any eq www"),
        ("10 deny ip any any", "10 permit tcp any any eq www"),
    ],
)
def test_unknown_order_skips_shadow_checks(lines: tuple[str, str]) -> None:
    report = run(acl(GUEST, lines[0]), acl(GUEST, *lines))
    assert report.findings == ()
    assert any("order-based checks skipped" in n.reason for n in report.not_understood)


def test_unknown_order_skips_removed_deny_check() -> None:
    old = acl(GUEST, "20 deny ip any host 10.1.200.10", "10 permit tcp any any eq www")
    new = acl(GUEST, "10 permit tcp any any eq www")
    report = run(old, new)
    assert report.findings == ()
    assert any("order-based checks skipped" in n.reason for n in report.not_understood)


def test_unread_old_line_counts_only_when_lines_were_removed() -> None:
    old = acl(GUEST, "10 deny ip any host 10.1.200.10", "20 permit tcp any any eq 443 log TAG")
    added_only = acl(
        GUEST,
        "10 deny ip any host 10.1.200.10",
        "15 deny ip any host 10.1.200.11 log",
        "20 permit tcp any any eq 443 log TAG",
    )
    report = run(old, added_only)
    assert [n.line for n in report.not_understood] == [4]  # the new file's line only
    removed = acl(GUEST, "20 permit tcp any any eq 443 log TAG")
    report = run(old, removed)
    assert sorted(n.line for n in report.not_understood) == [2, 3]


def test_two_blocks_with_one_name_are_one_acl() -> None:
    old = acl(GUEST, "10 deny ip 10.1.10.0 0.0.0.255 any")
    new = old + acl(GUEST, "20 permit tcp 10.1.10.0 0.0.0.255 any eq www")
    assert codes(run(old, new)) == [("SHADOWED_LINE", 5)]


def test_block_over_the_line_limit_is_not_linted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acl_lint, "MAX_ACL_LINES", 3)
    new = acl(GUEST, "permit ip any any", "deny ip any any", "deny tcp any any")
    report = run(acl(GUEST, "deny ip any any"), new)
    assert report.findings == ()
    assert [n.reason for n in report.not_understood] == [
        "ACL block has more than 3 lines; not linted"
    ]
    assert report.not_understood[0].line == 1


def test_work_limit_skips_shadow_checks_but_keeps_other_codes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acl_lint, "MAX_COMPARISONS", 3)
    first = acl(GUEST, "deny ip any any", "permit ip any any")
    second = acl("ip access-list extended B", "deny ip any any", "permit tcp any any")
    old = acl(GUEST, "deny ip any any") + acl("ip access-list extended B", "deny ip any any")
    report = run(old, first + second)
    assert codes(report) == [("PERMIT_IP_ANY_ANY", 3), ("SHADOWED_LINE", 3)]
    assert [n.block for n in report.not_understood] == ["ip access-list extended B"]
    assert "work limit" in report.not_understood[0].reason


def test_findings_are_capped_and_marked_truncated(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(acl_lint, "MAX_FINDINGS", CAP)
    caplog.set_level(logging.WARNING, logger="changetwin.acl_lint")
    new = acl(
        GUEST, "deny ip any any", "permit ip any any", "permit tcp any any", "permit udp any any"
    )
    report = run(acl(GUEST, "deny ip any any"), new)
    assert report.truncated
    assert not report.is_complete()
    assert len(report.findings) == CAP
    assert "keeping the first 2" in caplog.text


@pytest.mark.parametrize(
    "file",
    ["edge.cfg", "configs/Edge.cfg", "configs/sub/edge.cfg", "configs/edge.conf", "configs/-x.cfg"],
)
def test_bad_file_names_are_skipped_whole(file: str) -> None:
    report = run(
        acl(GUEST, "deny ip any any"), acl(GUEST, "deny ip any any", "permit ip any any"), file=file
    )
    assert report.findings == ()
    assert report.not_understood == (
        NotUnderstood(file, None, None, "", "file name is not configs/<device>.cfg"),
    )


def test_txt_config_files_are_linted() -> None:
    report = run(
        acl(GUEST, "deny ip any any"),
        acl(GUEST, "deny ip any any", "permit ip any any"),
        file="configs/edge.txt",
    )
    assert {f.file for f in report.findings} == {"configs/edge.txt"}


def test_non_acl_changes_are_ignored() -> None:
    assert run("hostname a\n", "hostname b\n") == LintReport()


def test_finding_that_does_not_fit_the_schema_is_not_understood() -> None:
    long_name = "ip access-list extended " + "N" * 300  # BlockName allows at most 300 characters
    report = run(
        acl(long_name, "deny ip any any"), acl(long_name, "deny ip any any", "permit ip any any")
    )
    assert report.findings == ()
    assert {n.reason for n in report.not_understood} == {"finding does not fit the result format"}


# ---------------------------------------------------------------- Batfish rows and confirmation


ROW_SHADOWED = {
    "Sources": ["edge: GUEST_IN"],
    "Unreachable_Line_Action": "PERMIT",
    "Unreachable_Line": "15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443",
    "Blocking_Lines": ["10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"],
    "Different_Action": True,
    "Reason": "BLOCKING_LINES",
    "Additional_Info": None,
}


def test_parse_unreachable_rows_reads_the_measured_row() -> None:
    (row,) = parse_unreachable_rows([ROW_SHADOWED])
    assert row == UnreachableLine(
        sources=(("edge", "GUEST_IN"),),
        line="15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443",
        blocking=("10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",),
        different_action=True,
    )
    (empty,) = parse_unreachable_rows([{"Unreachable_Line": "x", "Sources": None}])
    assert empty == UnreachableLine((), "x", (), None)


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("text", "is not an object"),
        ({**ROW_SHADOWED, "Unreachable_Line": 5}, "Unreachable_Line is not text"),
        ({**ROW_SHADOWED, "Different_Action": "yes"}, "Different_Action"),
        ({**ROW_SHADOWED, "Sources": "edge: GUEST_IN"}, "expected a list of texts"),
        ({**ROW_SHADOWED, "Blocking_Lines": [1]}, "expected a list of texts"),
        ({**ROW_SHADOWED, "Sources": ["edge GUEST_IN"]}, "is not 'node: acl'"),
        ({**ROW_SHADOWED, "Sources": [": GUEST_IN"]}, "is not 'node: acl'"),
    ],
)
def test_parse_unreachable_rows_refuses_other_shapes(row: object, message: str) -> None:
    with pytest.raises(LintError, match=message):
        parse_unreachable_rows([row])
    assert issubclass(LintError, ChangeTwinError)


def shadow_reports() -> tuple[LintReport, LintReport]:
    """Return the lint of the two experiment 10 snapshots against T1."""
    t1 = read_snapshot(ROOT / "networks" / "T1")
    return (
        lint_change(t1, read_snapshot(FIXTURES / "shadowed_line")),
        lint_change(t1, read_snapshot(FIXTURES / "shadowing_line")),
    )


def test_confirm_with_batfish_marks_matches_true_and_misses_false() -> None:
    shadowed, shadowing = shadow_reports()
    rows = parse_unreachable_rows([ROW_SHADOWED])
    confirmed = confirm_with_batfish(shadowed, rows, ["edge"])
    assert [f.batfish_confirmed for f in confirmed.findings] == [True]
    row_blocking = {**ROW_SHADOWED, "Blocking_Lines": ["5  deny ip 10.1.10.0 0.0.0.255 any"]}
    confirmed = confirm_with_batfish(shadowing, parse_unreachable_rows([row_blocking]), ["edge"])
    assert [f.batfish_confirmed for f in confirmed.findings] == [True]
    assert [
        f.batfish_confirmed for f in confirm_with_batfish(shadowing, [], ["edge"]).findings
    ] == [False]


def test_confirm_with_batfish_leaves_unchecked_findings_none() -> None:
    shadowed, _ = shadow_reports()
    rows = parse_unreachable_rows([ROW_SHADOWED])
    assert confirm_with_batfish(shadowed, rows, ["core"]).findings == shadowed.findings
    other = {**ROW_SHADOWED, "Sources": ["edge: PRINTER_IN"]}
    assert [
        f.batfish_confirmed
        for f in confirm_with_batfish(shadowed, parse_unreachable_rows([other]), ["edge"]).findings
    ] == [False]


def test_confirm_with_batfish_skips_unsequenced_numbered_and_other_codes() -> None:
    unsequenced = run(
        acl(GUEST, "deny ip any any"), acl(GUEST, "deny ip any any", "permit tcp any any")
    )
    numbered = run(
        "access-list 101 deny ip any any\n",
        "access-list 101 deny ip any any\naccess-list 101 permit tcp any any\n",
    )
    other = run(acl(GUEST, "remark a"), acl(GUEST, "remark a", "permit ip any any"))
    for report in (unsequenced, numbered, other):
        assert report.findings
        assert confirm_with_batfish(report, [], ["edge"]).findings == report.findings


# ---------------------------------------------------------------- lint never changes a verdict


def test_module_imports_only_formats_errors_and_blocks() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    third_party = {name for name in imported if name.split(".")[0] in {"changetwin", "pydantic"}}
    assert third_party == {
        "changetwin.errors",
        "changetwin.ios_blocks",
        "changetwin.schema",
        "pydantic",
    }


def test_module_never_names_a_verdict_or_a_result() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    names |= {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    forbidden = {"Verdict", "RuleResult", "Result", "ResultBody", "verdict", "rules", "gate"}
    # ``rules`` is allowed only as the attribute of a RulesFile read by watched_acls.
    assert names & forbidden <= {"rules"}


def test_public_functions_take_and_return_no_result() -> None:
    hints_seen: set[str] = set()
    for name in ("lint_change", "watched_acls", "parse_unreachable_rows", "confirm_with_batfish"):
        hints = typing.get_type_hints(getattr(acl_lint, name))
        hints_seen.update(str(value) for value in hints.values())
    assert not any("Result" in hint or "Verdict" in hint for hint in hints_seen)
    assert inspect.signature(lint_change).return_annotation in {"LintReport", LintReport}


def test_lint_does_not_change_its_inputs() -> None:
    old = read_snapshot(ROOT / "networks" / "T1")
    new = read_snapshot(FIXTURES / "shadowing_line")
    before = (copy.deepcopy(old), copy.deepcopy(new))
    watched = {"edge": frozenset({"GUEST_IN"})}
    report = lint_change(old, new, watched)
    assert (old, new) == before
    assert watched == {"edge": frozenset({"GUEST_IN"})}
    with pytest.raises(AttributeError):
        report.findings = ()  # type: ignore[misc]


# ---------------------------------------------------------------- security: ReDoS and size


@pytest.mark.parametrize(
    "line",
    [
        "permit tcp any any eq " + "80 " * 300_000,
        "permit " + "a" * 1_000_000,
        " " * 999 + "x",
        "permit ip 1.1.1.1 " + "0." * 400_000,
    ],
)
def test_long_adversarial_lines_are_fast_and_not_understood(line: str) -> None:
    start = time.perf_counter()
    report = run(acl(GUEST, "remark a"), acl(GUEST, "remark a", line))
    assert time.perf_counter() - start < SECONDS_LIMIT
    assert report.findings == ()


def test_many_eq_ports_within_the_line_limit_are_understood() -> None:
    line = "permit tcp any any eq " + " ".join(str(p) for p in range(1, 200))
    report = run(acl(GUEST, "deny tcp any any"), acl(GUEST, "deny tcp any any", line))
    assert codes(report) == [("SHADOWED_LINE", 3)]


def test_no_mutable_module_globals() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        targets = [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, "targets", [])
        for target in targets:
            if isinstance(target, ast.Name) and target.id != "__all__":
                assert target.id.isupper() or target.id.startswith("_"), target.id
                value = node.value
                assert not isinstance(value, ast.List | ast.Dict | ast.Set), target.id


# ---------------------------------------------------------------- regression: labs and demo cases


@pytest.mark.parametrize("topology", ["T1", "T2", "T3"])
def test_lab_networks_against_themselves_give_nothing(topology: str) -> None:
    snapshot = read_snapshot(ROOT / "networks" / topology)
    assert lint_change(snapshot, snapshot) == LintReport()


EXPECTED_DEMO: dict[str, tuple[list[tuple[str, int]], list[tuple[int | None, str]]]] = {
    "case1": ([], []),
    "case2": ([], []),
    "case3": ([], [(37, "a word after the match is not an option understood here")]),
    "case4": ([], []),
    "case5": ([], [(48, "a word after the match is not an option understood here")]),
}


@pytest.mark.parametrize("case", sorted(EXPECTED_DEMO))
def test_demo_cases(case: str) -> None:
    folder = ROOT / "cases" / "demo" / case
    report = lint_change(read_snapshot(folder / "old"), read_snapshot(folder / "new"))
    expected_codes, expected_items = EXPECTED_DEMO[case]
    assert codes(report) == expected_codes
    assert [(n.line, n.reason) for n in report.not_understood] == expected_items


def test_experiment_fixtures_with_t1_watched() -> None:
    network = load_network(ROOT / "networks" / "T1", base=ROOT / "networks")
    t1 = read_snapshot(ROOT / "networks" / "T1")
    got = {}
    for name in ("shadowed_line", "shadowing_line", "deny_www", "permit", "permit_log_cookie"):
        new = read_snapshot(FIXTURES / name)
        report = lint_change(t1, new, watched_acls(network.inventory, network.rules, new))
        got[name] = (codes(report), len(report.not_understood))
    assert got == {
        "shadowed_line": ([("SHADOWED_LINE", 38)], 0),
        "shadowing_line": ([("DENY_WITHOUT_LOG", 37), ("SHADOWING_LINE", 37)], 0),
        "deny_www": ([("DENY_WITHOUT_LOG", 39), ("SHADOWING_LINE", 39)], 0),
        "permit": ([], 0),
        "permit_log_cookie": ([], 1),
    }


# ---------------------------------------------------------------- property tests (Hypothesis)

ADDRESSES = st.sampled_from(
    [
        "any",
        "host 10.1.10.5",
        "10.1.10.0 0.0.0.255",
        "10.0.0.0 0.255.255.255",
        "10.1.0.0 0.0.255.0",
        "10.1.10.300 0.0.0.255",
        "object-group X",
    ]
)
PORTS = st.sampled_from(
    ["", "eq 80", "eq www 443", "range 20 90", "lt 1024", "gt 1023", "neq 22", "eq https", "lt 0"]
)
PROTOCOLS = st.sampled_from(["ip", "tcp", "udp", "icmp", "47", "300", "bogus"])
OPTIONS = st.sampled_from(
    ["", "log", "log-input", "established", "fragments", "log TAG", "log log"]
)


@st.composite
def extended_lines(draw: st.DrawFn) -> str:
    """Draw one extended ACL line, valid or not, with an optional sequence number or a remark."""
    if draw(st.integers(0, 9)) == 0:
        return draw(st.sampled_from(["remark free text", "!", "evaluate X", "10"]))
    protocol = draw(PROTOCOLS)
    ports = protocol in {"tcp", "udp"}
    parts = [
        draw(st.sampled_from(["permit", "deny", "PERMIT"])),
        protocol,
        draw(ADDRESSES),
        draw(PORTS) if ports else "",
        draw(ADDRESSES),
        draw(PORTS) if ports else "",
        draw(OPTIONS),
    ]
    return " ".join(p for p in parts if p)


@st.composite
def acl_pairs(draw: st.DrawFn) -> tuple[str, str]:
    """Draw an old and a new ACL that share some lines; sequence numbers on some draws."""
    pool = draw(st.lists(extended_lines(), min_size=1, max_size=8))
    old = draw(st.lists(st.sampled_from(pool), max_size=8))
    new = draw(st.lists(st.sampled_from(pool), max_size=8))
    numbered = draw(st.booleans())
    if numbered:
        old = [f"{10 * (i + 1)} {line}" for i, line in enumerate(old)]
        new = [f"{10 * (i + 1)} {line}" for i, line in enumerate(new)]
    return acl(GUEST, *old), acl(GUEST, *new)


@given(pair=acl_pairs(), watch=st.booleans())
def test_property_lint_is_total_deterministic_sorted_and_in_range(
    pair: tuple[str, str], watch: bool
) -> None:
    old_text, new_text = pair
    watched = {"edge": frozenset({"GUEST_IN"})} if watch else None
    first = run(old_text, new_text, watched)
    second = run(old_text, new_text, watched)
    assert first == second
    keys = [f.sort_key() for f in first.findings]
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)
    old_lines = len(old_text.splitlines())
    new_lines = len(new_text.splitlines())
    for finding in first.findings:
        LintFinding.model_validate(finding.model_dump())
        limit = old_lines if finding.code is LintCode.DENY_REMOVED_ABOVE_PERMIT else new_lines
        assert 1 <= finding.line <= limit
        assert finding.message.startswith("Advisory: ")
    for item in first.not_understood:
        assert item.line is None or 1 <= item.line <= max(old_lines, new_lines)


@given(pair=acl_pairs())
def test_property_findings_rest_only_on_understood_lines(pair: tuple[str, str]) -> None:
    old_text, new_text = pair
    report = run(old_text, new_text)
    # Order and work-limit items name an understood line only as the place of a skipped check.
    unread = {
        (n.line, n.text)
        for n in report.not_understood
        if n.reason != acl_lint._ORDER_UNKNOWN and not n.reason.startswith("work limit")
    }
    for finding in report.findings:
        assert (finding.line, finding.text) not in unread


@given(text=st.text(max_size=400))
def test_property_arbitrary_text_in_an_acl_never_crashes(text: str) -> None:
    lines = [line for line in text.replace("\r", "").split("\n") if line.strip()]
    report = run(acl(GUEST, "remark a"), acl(GUEST, "remark a", *lines))
    assert isinstance(report, LintReport)
