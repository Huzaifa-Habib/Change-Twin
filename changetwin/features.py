"""The eight ranking features of a confirmed FAIL (module M4, ``ml/features.md``).

A feature vector describes **one failing rule entry** of a ``changetwin`` result. It is built only
from data that exists at run time: the result itself (``rules[*]`` and the top-level
``change_type``). Nothing from a label sheet, a case category, an expected verdict, a case id or a
description is ever a feature. PASS and UNKNOWN entries get no vector, and other workflows get none.

The eight features and their order are fixed by PROJECT_SPEC section 8 (:data:`FEATURE_NAMES`;
``ml/rows.py`` uses the same tuple, so training columns and run-time vectors cannot drift):

==================  ==========================================================  ==============
Feature             Source in ``result.json``                                   Range
==================  ==========================================================  ==============
rule_priority       ``rules[i].rule_priority``                                  1 to 3
protected_hit       ``rules[i].protected`` (this entry's own flag)              0 or 1
affected_flows      ``rules[i].batfish.diff_flows``                             0 or more
affected_subnets    ``rules[i].batfish.diff_zones``                             0 or more
change_acl          ``change_type``: ACL -> 1, ROUTE -> 0, MIXED -> 1           0 or 1
trace_length        ``rules[i].batfish.trace_hops``                             0 or more
coverage_ratio      rules whose verdict is not UNKNOWN, divided by 6            1/6 to 1
unknown_rules       rules whose verdict is UNKNOWN                              0 to 5
==================  ==========================================================  ==============

Missing values are never imputed (``ml/features.md``): a field that is absent or of the wrong type
stops feature building with :class:`~changetwin.errors.FeatureRowError`. A validated
:class:`~changetwin.schema.ResultBody` already guarantees every field, so these checks only fire on
an object that bypassed validation. Values the spec allows but flags for the error analysis
(``affected_flows`` or ``trace_length`` of 0 on a FAIL) are kept and listed by :func:`anomalies`.

For dataset results, :func:`build_dataset_features` first runs
:func:`~changetwin.schema.check_result_against_rules` and
:func:`~changetwin.schema.check_result_against_case`, so the copied fields cannot have drifted
from ``rules.yaml`` and ``case.yaml``; a result that fails either check gets no vector.

This module imports only the standard library and ``changetwin`` itself: never ``ml/``,
scikit-learn, ``api/``, ``web/`` or pybatfish (an architecture test checks this).

Whether a label belongs to a case or to each FAIL entry is an open question for the labellers
(``ml/rubric.md`` section 8). This module answers neither way: it builds the vector of the entry
it is asked for, and :func:`build_all_features` gives one vector per FAIL entry.

Example:
    >>> from pathlib import Path
    >>> from changetwin.schema import load_result
    >>> result = load_result(Path("docs/schemas/examples/result.json"))
    >>> failing_rules(result)  # the example is an UNKNOWN case, so nothing is ranked
    ()
    >>> change_acl("MIXED")
    1
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from changetwin.errors import FeatureRowError
from changetwin.schema import (
    RULE_IDS,
    CaseSpec,
    ResultBody,
    RuleId,
    RuleResult,
    RulesFile,
    Verdict,
    Workflow,
    check_result_against_case,
    check_result_against_rules,
)

__all__ = [
    "FEATURE_NAMES",
    "RULE_COUNT",
    "FeatureVector",
    "anomalies",
    "build_all_features",
    "build_dataset_features",
    "build_features",
    "change_acl",
    "coverage_ratio",
    "failing_rules",
    "unknown_rules",
]

FEATURE_NAMES: Final[tuple[str, ...]] = (
    "rule_priority",
    "protected_hit",
    "affected_flows",
    "affected_subnets",
    "change_acl",
    "trace_length",
    "coverage_ratio",
    "unknown_rules",
)
"""The eight features of PROJECT_SPEC section 8, in the column order used for training."""

RULE_COUNT: Final = len(RULE_IDS)
"""Rules per result (R1 to R6); the denominator of ``coverage_ratio``."""

MIN_RULE_PRIORITY: Final = 1
MAX_RULE_PRIORITY: Final = 3

_CHANGE_ACL: Final[tuple[tuple[str, int], ...]] = (("ACL", 1), ("ROUTE", 0), ("MIXED", 1))
"""``change_type`` value -> ``change_acl`` (``ml/features.md`` feature 5). A tuple, not a dict, so
it cannot be changed at run time. ``MIXED`` maps to 1 because a mixed change did touch an ACL."""


@dataclass(frozen=True, slots=True)
class FeatureVector:
    """The eight feature values of one failing rule entry, plus where they came from.

    ``case_id`` and ``rule`` identify the entry for logs and the error analysis; they are never
    features (:meth:`values` leaves them out).

    Attributes:
        case_id: The result's case id.
        rule: The failing rule entry the vector describes.
        rule_priority: The rule's priority, 1 to 3.
        protected_hit: 1 if this rule is protected, else 0.
        affected_flows: Flows changed between old and new (``diff_flows``).
        affected_subnets: Zones those flows touch (``diff_zones``).
        change_acl: 1 if the change touched an ACL (ACL or MIXED), 0 for ROUTE.
        trace_length: Largest new-snapshot trace length in hops (``trace_hops``).
        coverage_ratio: Share of the six rules whose verdict is not UNKNOWN.
        unknown_rules: Number of rules whose verdict is UNKNOWN.
    """

    case_id: str
    rule: RuleId
    rule_priority: int
    protected_hit: int
    affected_flows: int
    affected_subnets: int
    change_acl: int
    trace_length: int
    coverage_ratio: float
    unknown_rules: int

    def __post_init__(self) -> None:
        """Check every value against the range ``ml/features.md`` gives it.

        Raises:
            FeatureRowError: If a value is of the wrong type or out of range.
        """
        where = f"{self.case_id} {self.rule}"
        bounds: tuple[tuple[str, int, int | None], ...] = (
            ("rule_priority", MIN_RULE_PRIORITY, MAX_RULE_PRIORITY),
            ("protected_hit", 0, 1),
            ("affected_flows", 0, None),
            ("affected_subnets", 0, None),
            ("change_acl", 0, 1),
            ("trace_length", 0, None),
            ("unknown_rules", 0, RULE_COUNT - 1),
        )
        for name, low, high in bounds:
            _check_int(getattr(self, name), name, where, low, high)
        ratio: object = self.coverage_ratio
        if not isinstance(ratio, float) or not math.isfinite(ratio):
            msg = f"{where}: coverage_ratio must be a finite float"
            raise FeatureRowError(msg)
        if not math.isclose(ratio, (RULE_COUNT - self.unknown_rules) / RULE_COUNT):
            msg = f"{where}: coverage_ratio {ratio} disagrees with unknown_rules"
            raise FeatureRowError(msg)

    def values(self) -> tuple[float, ...]:
        """Return the eight values as floats, in :data:`FEATURE_NAMES` order.

        Returns:
            The row a model or the baseline reads.
        """
        return tuple(float(getattr(self, name)) for name in FEATURE_NAMES)

    def as_dict(self) -> dict[str, float]:
        """Return the eight values by name, in :data:`FEATURE_NAMES` order.

        Returns:
            A new dictionary from feature name to value.
        """
        return dict(zip(FEATURE_NAMES, self.values(), strict=True))


def _check_int(value: object, name: str, where: str, low: int, high: int | None) -> int:
    """Return ``value`` if it is an int (not a bool) in ``[low, high]``, else raise.

    Args:
        value: The value to check.
        name: The feature or field name, for the message.
        where: Case id and rule, for the message.
        low: Smallest allowed value.
        high: Largest allowed value, or ``None`` for no upper limit.

    Returns:
        The value, unchanged.

    Raises:
        FeatureRowError: If the value is missing, not an int, or out of range.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{where}: {name} is missing or not a whole number; no default is used"
        raise FeatureRowError(msg)
    if value < low or (high is not None and value > high):
        wanted = f"{low} or more" if high is None else f"{low} to {high}"
        msg = f"{where}: {name} is {value}, expected {wanted}"
        raise FeatureRowError(msg)
    return value


def _flag(value: object, name: str, where: str) -> int:
    """Return 1 for ``True`` and 0 for ``False``, refusing anything else.

    Args:
        value: The value to check.
        name: The field name, for the message.
        where: Case id and rule, for the message.

    Returns:
        1 or 0.

    Raises:
        FeatureRowError: If the value is missing or not a bool.
    """
    if not isinstance(value, bool):
        msg = f"{where}: {name} is missing or not true/false; no default is used"
        raise FeatureRowError(msg)
    return int(value)


def change_acl(change_type: str) -> int:
    """Map a result's ``change_type`` to the ``change_acl`` feature.

    The argument is read as a string, so both :class:`~changetwin.schema.ChangeType` members and
    plain strings work.

    Args:
        change_type: ``ACL``, ``ROUTE`` or ``MIXED``.

    Returns:
        1 for ``ACL`` and ``MIXED``, 0 for ``ROUTE``.

    Raises:
        FeatureRowError: For any other value (missing values are never defaulted).
    """
    if isinstance(change_type, str):
        for name, value in _CHANGE_ACL:
            if change_type == name:
                return value
    msg = f"change_type {change_type!r} is not ACL, ROUTE or MIXED; no default is used"
    raise FeatureRowError(msg)


def _verdicts(result: ResultBody) -> tuple[Verdict, ...]:
    """Return the six verdicts, refusing a result that does not hold exactly six rule entries.

    Args:
        result: The result.

    Returns:
        The verdicts of R1 to R6.

    Raises:
        FeatureRowError: If the result does not hold R1 to R6 in order.
    """
    rules = tuple(result.rules)
    if tuple(entry.rule for entry in rules) != RULE_IDS:
        msg = f"{result.case_id}: a result must hold exactly the six rules R1 to R6 in order"
        raise FeatureRowError(msg)
    return tuple(entry.verdict for entry in rules)


def unknown_rules(result: ResultBody) -> int:
    """Count the rules whose verdict is UNKNOWN (feature 8).

    Args:
        result: The result.

    Returns:
        A number from 0 to 6 (0 to 5 for a result that has a FAIL).

    Raises:
        FeatureRowError: If the result does not hold exactly six rule entries.
    """
    return sum(verdict == Verdict.UNKNOWN for verdict in _verdicts(result))


def coverage_ratio(result: ResultBody) -> float:
    """Return the share of rules whose verdict is not UNKNOWN (feature 7).

    Args:
        result: The result.

    Returns:
        ``(6 - unknown_rules) / 6``, from 0 to 1 in steps of 1/6.

    Raises:
        FeatureRowError: If the result does not hold exactly six rule entries.
    """
    return (RULE_COUNT - unknown_rules(result)) / RULE_COUNT


def failing_rules(result: ResultBody) -> tuple[RuleId, ...]:
    """Return the rules that have a confirmed FAIL, i.e. the entries that get a vector.

    Only the ``changetwin`` workflow ranks failures; any other workflow gives an empty tuple.

    Args:
        result: The result.

    Returns:
        The failing rule ids, in R1 to R6 order (possibly empty).
    """
    if result.workflow != Workflow.CHANGETWIN:
        return ()
    return tuple(entry.rule for entry in result.rules if entry.verdict == Verdict.FAIL)


def _entry(result: ResultBody, rule: RuleId | str) -> RuleResult:
    """Return the rule entry for ``rule``, refusing anything that is not a ranked FAIL.

    Args:
        result: The result.
        rule: The rule id.

    Returns:
        The rule entry.

    Raises:
        FeatureRowError: If the workflow is not ``changetwin``, the rule is unknown, or its verdict
            is not FAIL.
    """
    if result.workflow != Workflow.CHANGETWIN:
        msg = f"{result.case_id}: only changetwin results are ranked, this one is {result.workflow}"
        raise FeatureRowError(msg)
    for entry in result.rules:
        if entry.rule == rule:
            if entry.verdict != Verdict.FAIL:
                msg = (
                    f"{result.case_id} {entry.rule}: verdict is {entry.verdict}; "
                    "only a confirmed FAIL gets features"
                )
                raise FeatureRowError(msg)
            return entry
    msg = f"{result.case_id}: no rule entry {rule!r}"
    raise FeatureRowError(msg)


def build_features(result: ResultBody, rule: RuleId | str) -> FeatureVector:
    """Build the eight features of one failing rule entry of a ``changetwin`` result.

    Use this at run time (an upload has no ``case.yaml``). For dataset results use
    :func:`build_dataset_features`, which also checks the result against its files.

    Args:
        result: A validated ``changetwin`` result.
        rule: The failing rule entry to describe (``R1`` to ``R6``).

    Returns:
        The feature vector.

    Raises:
        FeatureRowError: If the entry is not a ranked FAIL or a value is missing or out of range.
    """
    entry = _entry(result, rule)
    where = f"{result.case_id} {entry.rule}"
    batfish = entry.batfish
    unknown = unknown_rules(result)
    return FeatureVector(
        case_id=result.case_id,
        rule=entry.rule,
        rule_priority=_check_int(
            entry.rule_priority, "rule_priority", where, MIN_RULE_PRIORITY, MAX_RULE_PRIORITY
        ),
        protected_hit=_flag(entry.protected, "protected", where),
        affected_flows=_check_int(batfish.diff_flows, "affected_flows", where, 0, None),
        affected_subnets=_check_int(batfish.diff_zones, "affected_subnets", where, 0, None),
        change_acl=change_acl(result.change_type),
        trace_length=_check_int(batfish.trace_hops, "trace_length", where, 0, None),
        coverage_ratio=(RULE_COUNT - unknown) / RULE_COUNT,
        unknown_rules=unknown,
    )


def build_all_features(result: ResultBody) -> tuple[FeatureVector, ...]:
    """Build one feature vector per failing rule entry (see :func:`failing_rules`).

    Args:
        result: A validated result of any workflow.

    Returns:
        The vectors in R1 to R6 order; empty when nothing is ranked.

    Raises:
        FeatureRowError: If a value is missing or out of range.
    """
    return tuple(build_features(result, rule) for rule in failing_rules(result))


def build_dataset_features(
    result: ResultBody, case: CaseSpec, rules: RulesFile, rule: RuleId | str
) -> FeatureVector:
    """Check a dataset result against its ``rules.yaml`` and ``case.yaml``, then build features.

    The case is used **only** for the consistency check: its category, expected verdict, target
    rule and description never become features.

    Args:
        result: A validated ``changetwin`` result of a dataset case.
        case: The case the result was produced for.
        rules: The rules file of the case's network.
        rule: The failing rule entry to describe.

    Returns:
        The feature vector.

    Raises:
        SchemaError: If the result's rule copies, case id or change type differ from the files.
        FeatureRowError: If the entry is not a ranked FAIL or a value is missing or out of range.
    """
    check_result_against_rules(result, rules)
    check_result_against_case(result, case)
    return build_features(result, rule)


def anomalies(vector: FeatureVector) -> tuple[str, ...]:
    """List the values ``ml/features.md`` allows but asks to report in the error analysis.

    These do not stop feature building: a FAIL with 0 changed flows or no new-snapshot trace is
    still ranked, and the case is listed for the error analysis (open question in
    ``ml/features.md``, feature 3).

    Args:
        vector: A feature vector.

    Returns:
        Plain-text notes, empty if nothing is unusual.
    """
    notes = []
    if vector.affected_flows == 0:
        notes.append(f"{vector.case_id} {vector.rule}: affected_flows is 0 on a FAIL")
    if vector.trace_length == 0:
        notes.append(f"{vector.case_id} {vector.rule}: trace_length is 0 on a FAIL")
    return tuple(notes)
