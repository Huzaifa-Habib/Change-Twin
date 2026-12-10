"""Verdicts (module M3): the Batfish verdict, the three workflows and the rollback check.

The module turns the Batfish facts (M2, :class:`~changetwin.batfish_client.CaseFacts`) and the
coverage gate's result (M3, :class:`~changetwin.gate.GateResult`) into one verdict per rule, PASS,
FAIL or UNKNOWN, with a reason in plain words (PROJECT_SPEC section 6). It is pure: it never talks
to Batfish and never reads a file.

**"ok"** means the rule's traffic got through: any destination for a DENY rule, every destination
for an ALLOW rule. ``reachability`` returns example flows, not one row per destination (Phase 1
experiment 4, ``docs/batfish_notes.md``), so a DENY rule's traffic is ok when the ``SUCCESS`` run
returned at least one row, and an ALLOW rule's traffic is ok when the ``FAILURE`` run returned no
row. A rule for which **neither** run returned a row was not analysed at all; that is not read as
"ok" or "not ok" but raises :class:`~changetwin.errors.BatfishAnswerError` (fail closed).

**Batfish verdict.** DENY rule: FAIL if ``new_ok and not old_ok``, otherwise PASS. ALLOW rule:
FAIL if ``old_ok and not new_ok``, otherwise PASS.

**Workflows** (PROJECT_SPEC section 6, ADR 0008), each runs on the same facts:

- ``batfish_only`` (B1): the Batfish verdict as it is. It never answers UNKNOWN.
- ``any_warning`` (B2): UNKNOWN if any ``parseWarning``, ``initIssues`` or
  ``undefinedReferences`` entry exists in either snapshot, or any file in either snapshot is not
  ``PASSED``; otherwise the Batfish verdict.
- ``changetwin``: the coverage gate C1 to C4; UNKNOWN with the gate's reason when a check
  failed, otherwise the Batfish verdict.

The baseline workflows run no gate: their checks are all ``skipped`` and their warning and coverage
fields are empty, as the result format requires.

**Rollback check** (ADR 0013 item 4, ``changetwin`` only): the reverse change, new to old, through
the same gate. The gate's result does not depend on which snapshot is "before" (``gate.py``), so
the rollback verdict of a rule is UNKNOWN, with the forward reason, exactly when the forward gate
failed; otherwise it is the Batfish verdict with ``old_ok`` and ``new_ok`` swapped. The summary is
``restores_all`` (every rule PASS), ``breaks_rules`` (any FAIL) or ``unknown`` (any UNKNOWN and no
FAIL). The rollback never changes a forward verdict.

**Fail closed.** A changetwin PASS or FAIL needs a gate result for the same rule whose three checks
are ``pass``, with no reason and full dependency coverage; a failed gate needs at least one
``fail`` and a reason. Anything else raises :class:`~changetwin.errors.GateError`, so no verdict
is given. Batfish file names and statuses shown in a reason are escaped
(:func:`changetwin.gate.display_text`) and cut; every reason is at most 500 characters of plain
text.

Example:
    >>> from pathlib import Path
    >>> from changetwin.batfish_client import load_evidence_facts
    >>> from changetwin.schema import Workflow, load_rules
    >>> rules = load_rules(Path("cases/demo/case1/rules.yaml"))
    >>> facts = load_evidence_facts(Path("evidence/demo/case1"))
    >>> [v.verdict.value for v in decide(Workflow.BATFISH_ONLY, rules, facts)][:2]
    ['PASS', 'PASS']
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from changetwin.batfish_client import CaseFacts, RuleReachability, SnapshotFacts
from changetwin.errors import BatfishAnswerError, GateError
from changetwin.gate import MAX_REASON_CHARS, SNAPSHOT_ORDER, GateResult, display_text
from changetwin.schema import (
    RULE_IDS,
    Checks,
    CheckStatus,
    ConfigWarning,
    DependencyCoverage,
    Expect,
    Link,
    Rollback,
    RollbackRule,
    RollbackStatus,
    Rule,
    RuleId,
    RulesFile,
    Snapshot,
    Verdict,
    Workflow,
)

__all__ = [
    "PARSED_STATUS",
    "SKIPPED_CHECKS",
    "RuleVerdict",
    "SnapshotNoise",
    "TrafficFacts",
    "batfish_verdict",
    "decide",
    "rollback_check",
    "rollback_rule",
    "rollback_status",
    "snapshot_noise",
    "traffic_facts",
    "traffic_ok",
    "verdict_any_warning",
    "verdict_batfish_only",
    "verdict_changetwin",
]

LOGGER = logging.getLogger(__name__)

PARSED_STATUS: Final = "PASSED"
"""The only ``fileParseStatus`` the ``any_warning`` workflow accepts."""

SKIPPED_CHECKS: Final = Checks(
    C1=CheckStatus.SKIPPED, C2=CheckStatus.SKIPPED, C3=CheckStatus.SKIPPED
)
"""The checks of a baseline workflow, which runs no gate."""

MAX_REASON_ITEMS: Final = 5
"""Most files named in an ``any_warning`` reason; the rest are counted."""

MAX_SHOWN_CHARS: Final = 80
"""Longest Batfish file name or status shown in a reason."""

_PASSED_CHECKS: Final = (CheckStatus.PASS,) * 3
_TAB: Final = "\t"
_TAB_ESCAPE: Final = "\\x09"


# ---------------------------------------------------------------- facts


@dataclass(frozen=True)
class TrafficFacts:
    """Whether one rule's traffic got through in each snapshot.

    Attributes:
        rule: The rule id.
        expect: The rule's ``expect``.
        old_ok: The traffic got through in the old snapshot (see :func:`traffic_ok`).
        new_ok: The same for the new snapshot.
    """

    rule: RuleId
    expect: Expect
    old_ok: bool
    new_ok: bool

    @property
    def verdict(self) -> Verdict:
        """The forward Batfish verdict (old to new)."""
        return batfish_verdict(self.expect, self.old_ok, self.new_ok)

    @property
    def rollback_verdict(self) -> Verdict:
        """The Batfish verdict of the reverse change (new to old): old_ok and new_ok swap."""
        return batfish_verdict(self.expect, self.new_ok, self.old_ok)


@dataclass(frozen=True)
class SnapshotNoise:
    """What the ``any_warning`` workflow looks at in one snapshot.

    Attributes:
        snapshot: ``old`` or ``new``.
        warnings: The number of ``parseWarning``, ``initIssues`` and ``undefinedReferences`` rows.
        files_not_passed: Each file whose status is not ``PASSED``, as ``"<file> <status>"``,
            escaped and cut for display, in ``fileParseStatus`` order.
    """

    snapshot: Snapshot
    warnings: int
    files_not_passed: tuple[str, ...]

    @property
    def clean(self) -> bool:
        """Whether the snapshot has no warning and every file is ``PASSED``."""
        return self.warnings == 0 and not self.files_not_passed


@dataclass(frozen=True)
class RuleVerdict:
    """The answer of one workflow for one rule, ready for ``result.json`` (``rules[*]`` fields).

    The rule's copies (name, priority, protected), the Batfish dispositions and counts, the
    ranking priority and the root cause are added by the pipeline.

    Attributes:
        rule: The rule id.
        workflow: The workflow that gave the answer.
        verdict: PASS, FAIL or UNKNOWN.
        reason: One line of plain text, at most 500 characters.
        checks: The gate's checks (``changetwin``) or all ``skipped`` (baselines).
        traffic: The ``old_ok`` and ``new_ok`` facts the verdict was read from.
        missing_devices: From the gate; empty in the baselines.
        missing_links: From the gate; empty in the baselines.
        related_warnings: From the gate; empty in the baselines.
        unrelated_warnings: From the gate; empty in the baselines.
        dependency_coverage: From the gate (``changetwin``); ``None`` in the baselines.
    """

    rule: RuleId
    workflow: Workflow
    verdict: Verdict
    reason: str
    checks: Checks
    traffic: TrafficFacts
    missing_devices: tuple[str, ...] = ()
    missing_links: tuple[Link, ...] = ()
    related_warnings: tuple[ConfigWarning, ...] = ()
    unrelated_warnings: tuple[ConfigWarning, ...] = ()
    dependency_coverage: DependencyCoverage | None = None


def traffic_ok(expect: Expect, reach: RuleReachability, snapshot: Snapshot) -> bool:
    """Tell whether a rule's traffic got through in one snapshot (PROJECT_SPEC section 6).

    "ok" means any destination for DENY and every destination for ALLOW. ``reachability``
    returns example flows (Phase 1 experiment 4), so DENY is ok when the ``SUCCESS`` run returned
    at least one row, and ALLOW is ok when the ``FAILURE`` run returned no row.

    Args:
        expect: The rule's ``expect``.
        reach: The rule's ``reachability`` rows in this snapshot.
        snapshot: Which snapshot they are (named in the error).

    Returns:
        Whether the traffic got through.

    Raises:
        BatfishAnswerError: If neither run returned a row, so Batfish analysed no traffic for the
            rule and "ok" cannot be read (an empty ``FAILURE`` run would otherwise look like
            "every destination reached").
    """
    if not reach.success and not reach.failure:
        msg = (
            f"rule {reach.rule}: reachability returned no row for SUCCESS or FAILURE in the "
            f"{snapshot} snapshot, so no traffic was analysed"
        )
        raise BatfishAnswerError(msg)
    if expect == Expect.DENY:
        return bool(reach.success)
    return not reach.failure


def batfish_verdict(expect: Expect, old_ok: bool, new_ok: bool) -> Verdict:
    """Return the Batfish verdict of PROJECT_SPEC section 6.

    Args:
        expect: The rule's ``expect``.
        old_ok: The traffic got through before the change.
        new_ok: The traffic got through after the change.

    Returns:
        DENY: FAIL if ``new_ok and not old_ok``. ALLOW: FAIL if ``old_ok and not new_ok``.
        PASS otherwise. Never UNKNOWN.
    """
    if expect == Expect.DENY:
        return Verdict.FAIL if new_ok and not old_ok else Verdict.PASS
    return Verdict.FAIL if old_ok and not new_ok else Verdict.PASS


def _reach(snapshot: SnapshotFacts, name: Snapshot, rule: RuleId) -> RuleReachability:
    """Return a rule's reachability rows in one snapshot, or raise BatfishAnswerError."""
    try:
        return snapshot.rule(rule.value)
    except KeyError as exc:
        msg = f"rule {rule}: no reachability facts in the {name} snapshot"
        raise BatfishAnswerError(msg) from exc


def traffic_facts(rule: Rule, facts: CaseFacts) -> TrafficFacts:
    """Read ``old_ok`` and ``new_ok`` of one rule from both snapshots.

    Args:
        rule: The validated rule.
        facts: The Batfish facts of the case.

    Returns:
        The rule's traffic facts.

    Raises:
        BatfishAnswerError: If a snapshot has no reachability rows for the rule, or Batfish
            analysed no traffic for it (:func:`traffic_ok`).
    """
    old, new = (
        traffic_ok(rule.expect, _reach(facts.snapshot(name.value), name, rule.id), name)
        for name in SNAPSHOT_ORDER
    )
    return TrafficFacts(rule=rule.id, expect=rule.expect, old_ok=old, new_ok=new)


def snapshot_noise(facts: SnapshotFacts, snapshot: Snapshot) -> SnapshotNoise:
    """Count what the ``any_warning`` workflow looks at in one snapshot.

    Args:
        facts: The snapshot's Batfish facts.
        snapshot: Which snapshot they are.

    Returns:
        The number of warning rows and the files that are not ``PASSED``.
    """
    warnings = len(facts.parse_warnings) + len(facts.init_issues)
    warnings += len(facts.undefined_references)
    files = tuple(
        f"{_shown(row.file)} {_shown(row.status)}"
        for row in facts.files
        if row.status != PARSED_STATUS
    )
    return SnapshotNoise(snapshot=snapshot, warnings=warnings, files_not_passed=files)


def _shown(text: str) -> str:
    """Escape untrusted Batfish text for a reason, which (unlike warning text) holds no tab."""
    return display_text(text, MAX_SHOWN_CHARS).replace(_TAB, _TAB_ESCAPE)


# ---------------------------------------------------------------- reasons (pure)


def _cut(text: str) -> str:
    """Cut a reason to :data:`MAX_REASON_CHARS`, ending in ``...`` when cut."""
    if len(text) <= MAX_REASON_CHARS:
        return text
    return text[: MAX_REASON_CHARS - 3] + "..."


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def _explain(expect: Expect, before_ok: bool, after_ok: bool, names: tuple[str, str]) -> str:
    """Say in words what the Batfish verdict found, for a change from ``before`` to ``after``."""
    before, after = names
    seen = (
        f"{expect} rule, traffic got through: {before} {_yes(before_ok)}, {after} {_yes(after_ok)}"
    )
    if expect == Expect.DENY:
        if after_ok and not before_ok:
            what = f"traffic that must be denied gets through in {after}"
        elif after_ok:
            what = f"traffic that must be denied already got through in {before}"
        else:
            what = "the traffic stays denied"
    elif before_ok and not after_ok:
        what = f"traffic that must be allowed no longer reaches every destination in {after}"
    elif not after_ok:
        what = f"traffic that must be allowed already failed in {before}"
    else:
        what = "the traffic still reaches every destination"
    return f"{what} ({seen})"


def _forward(traffic: TrafficFacts) -> str:
    return _explain(traffic.expect, traffic.old_ok, traffic.new_ok, ("old", "new"))


def _items(names: Sequence[str]) -> str:
    """Name at most :data:`MAX_REASON_ITEMS` items and count the rest."""
    shown = ", ".join(names[:MAX_REASON_ITEMS])
    rest = len(names) - MAX_REASON_ITEMS
    return f"{shown} and {rest} more" if rest > 0 else shown


def _noise_reason(noise: Iterable[SnapshotNoise]) -> str | None:
    """Return the ``any_warning`` UNKNOWN reason, or ``None`` when every snapshot is clean."""
    parts: list[str] = []
    for item in noise:
        if item.warnings:
            parts.append(f"{item.warnings} warning row(s) ({item.snapshot})")
        if item.files_not_passed:
            parts.append(f"file not PASSED ({item.snapshot}): {_items(item.files_not_passed)}")
    return f"any_warning: {'; '.join(parts)}" if parts else None


# ---------------------------------------------------------------- the three workflows


def verdict_batfish_only(traffic: TrafficFacts) -> RuleVerdict:
    """Workflow ``batfish_only`` (B1): accept the Batfish verdict as it is.

    Args:
        traffic: The rule's traffic facts.

    Returns:
        PASS or FAIL, never UNKNOWN; all checks ``skipped``.
    """
    return RuleVerdict(
        rule=traffic.rule,
        workflow=Workflow.BATFISH_ONLY,
        verdict=traffic.verdict,
        reason=_cut(f"Batfish verdict, no coverage gate: {_forward(traffic)}"),
        checks=SKIPPED_CHECKS,
        traffic=traffic,
    )


def _check_noise(noise: Sequence[SnapshotNoise]) -> None:
    """Raise GateError unless ``noise`` is exactly one old and one new snapshot."""
    names = sorted(item.snapshot for item in noise)
    if names != sorted(SNAPSHOT_ORDER):
        msg = "the any_warning workflow needs exactly one old and one new snapshot"
        raise GateError(msg)


def verdict_any_warning(traffic: TrafficFacts, noise: Sequence[SnapshotNoise]) -> RuleVerdict:
    """Workflow ``any_warning`` (B2): UNKNOWN on any warning or any file not ``PASSED``.

    Args:
        traffic: The rule's traffic facts.
        noise: :func:`snapshot_noise` of the old and the new snapshot.

    Returns:
        UNKNOWN if either snapshot has a warning row or a file that is not ``PASSED``, otherwise
        the Batfish verdict; all checks ``skipped``.

    Raises:
        GateError: If ``noise`` is not exactly one old and one new snapshot.
    """
    _check_noise(noise)
    found = _noise_reason(noise)
    if found is not None:
        verdict, reason = Verdict.UNKNOWN, found
    else:
        verdict = traffic.verdict
        reason = f"no warning and every file PASSED: {_forward(traffic)}"
    return RuleVerdict(
        rule=traffic.rule,
        workflow=Workflow.ANY_WARNING,
        verdict=verdict,
        reason=_cut(reason),
        checks=SKIPPED_CHECKS,
        traffic=traffic,
    )


def _check_gate(traffic: TrafficFacts, gate: GateResult) -> None:
    """Raise GateError if a gate result cannot be trusted for this rule (fail closed)."""
    problem: str | None = None
    statuses = gate.checks.statuses()
    if gate.rule != traffic.rule:
        problem = f"the gate result is for rule {gate.rule}"
    elif statuses == _PASSED_CHECKS:
        if gate.reason is not None:
            problem = "the gate passed every check but gave a reason"
        elif gate.coverage.ratio != 1:
            problem = "the gate passed every check but dependency coverage is not complete"
    elif CheckStatus.FAIL not in statuses:
        problem = "the gate did not pass every check but none failed"
    elif gate.reason is None:
        problem = "the gate failed a check but gave no reason"
    if problem is not None:
        msg = f"rule {traffic.rule}: {problem}"
        raise GateError(msg)


def verdict_changetwin(traffic: TrafficFacts, gate: GateResult) -> RuleVerdict:
    """Workflow ``changetwin``: the coverage gate C1 to C4, then the Batfish verdict.

    Args:
        traffic: The rule's traffic facts.
        gate: The gate result of the same rule (:func:`changetwin.gate.evaluate_gate`).

    Returns:
        UNKNOWN with the gate's reason when a check failed; otherwise the Batfish verdict. The
        gate's checks, lists and dependency coverage are kept.

    Raises:
        GateError: If the gate result is for another rule or is not consistent (see the module
            docstring); no verdict is given.
    """
    _check_gate(traffic, gate)
    if gate.reason is not None:
        verdict, reason = Verdict.UNKNOWN, gate.reason
    else:
        verdict, reason = traffic.verdict, f"C1 to C3 passed: {_forward(traffic)}"
    return RuleVerdict(
        rule=traffic.rule,
        workflow=Workflow.CHANGETWIN,
        verdict=verdict,
        reason=_cut(reason),
        checks=gate.checks,
        traffic=traffic,
        missing_devices=gate.missing_devices,
        missing_links=gate.missing_links,
        related_warnings=gate.related_warnings,
        unrelated_warnings=gate.unrelated_warnings,
        dependency_coverage=gate.coverage,
    )


def _gate_of(gates: Mapping[RuleId, GateResult] | None, rule: RuleId) -> GateResult:
    """Return a rule's gate result, or raise GateError."""
    gate = None if gates is None else gates.get(rule)
    if gate is None:
        msg = f"rule {rule}: no gate result for the changetwin workflow"
        raise GateError(msg)
    return gate


def decide(
    workflow: Workflow,
    rules: RulesFile,
    facts: CaseFacts,
    gates: Mapping[RuleId, GateResult] | None = None,
) -> tuple[RuleVerdict, ...]:
    """Give every rule's verdict under one workflow, R1 to R6 in order.

    Args:
        workflow: ``batfish_only``, ``any_warning`` or ``changetwin``.
        rules: The validated rules of the case.
        facts: The Batfish facts of both snapshots.
        gates: The gate result of every rule; needed for ``changetwin``, ignored otherwise.

    Returns:
        One :class:`RuleVerdict` per rule, R1 to R6.

    Raises:
        BatfishAnswerError: If a rule has no reachability rows, or none for either action.
        GateError: For ``changetwin``, if a rule has no gate result or an inconsistent one.
    """
    noise = tuple(snapshot_noise(facts.snapshot(name.value), name) for name in SNAPSHOT_ORDER)
    verdicts: list[RuleVerdict] = []
    for rule_id in RULE_IDS:
        traffic = traffic_facts(rules.by_id(rule_id), facts)
        if workflow == Workflow.BATFISH_ONLY:
            verdicts.append(verdict_batfish_only(traffic))
        elif workflow == Workflow.ANY_WARNING:
            verdicts.append(verdict_any_warning(traffic, noise))
        else:
            verdicts.append(verdict_changetwin(traffic, _gate_of(gates, rule_id)))
    LOGGER.debug("%s: %s", workflow, " ".join(f"{v.rule}={v.verdict}" for v in verdicts))
    return tuple(verdicts)


# ---------------------------------------------------------------- rollback (ADR 0013 item 4)


def rollback_rule(traffic: TrafficFacts, gate: GateResult) -> RollbackRule:
    """Give one rule's rollback verdict: the reverse change (new to old) through the same gate.

    Args:
        traffic: The rule's forward traffic facts.
        gate: The rule's gate result (the same for both directions).

    Returns:
        UNKNOWN with the forward reason when the gate failed; otherwise the Batfish verdict with
        ``old_ok`` and ``new_ok`` swapped.

    Raises:
        GateError: As for :func:`verdict_changetwin`.
    """
    _check_gate(traffic, gate)
    if gate.reason is not None:
        return RollbackRule(rule=traffic.rule, verdict=Verdict.UNKNOWN, reason=_cut(gate.reason))
    explained = _explain(traffic.expect, traffic.new_ok, traffic.old_ok, ("new", "old"))
    return RollbackRule(
        rule=traffic.rule,
        verdict=traffic.rollback_verdict,
        reason=_cut(f"rollback (new to old), C1 to C3 passed: {explained}"),
    )


def rollback_status(verdicts: Iterable[Verdict]) -> RollbackStatus:
    """Summarise rollback verdicts.

    Args:
        verdicts: The rollback verdict of every rule.

    Returns:
        ``breaks_rules`` if any is FAIL, else ``unknown`` if any is UNKNOWN, else ``restores_all``.
    """
    seen = set(verdicts)
    if Verdict.FAIL in seen:
        return RollbackStatus.BREAKS_RULES
    if Verdict.UNKNOWN in seen:
        return RollbackStatus.UNKNOWN
    return RollbackStatus.RESTORES_ALL


def rollback_check(
    rules: RulesFile, facts: CaseFacts, gates: Mapping[RuleId, GateResult]
) -> Rollback:
    """Run the rollback check for every rule (``changetwin`` workflow only).

    Args:
        rules: The validated rules of the case.
        facts: The Batfish facts of both snapshots (already queried; nothing new is asked).
        gates: The gate result of every rule.

    Returns:
        The ``rollback`` section of ``result.json``: R1 to R6 and the summary status.

    Raises:
        BatfishAnswerError: As for :func:`decide`.
        GateError: If a rule has no gate result or an inconsistent one.
    """
    entries = tuple(
        rollback_rule(traffic_facts(rules.by_id(rule_id), facts), _gate_of(gates, rule_id))
        for rule_id in RULE_IDS
    )
    return Rollback(status=rollback_status(e.verdict for e in entries), rules=entries)
