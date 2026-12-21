"""Shared M4 metrics: macro-F1 for the severity ranker, and verdict metrics for the evaluation.

**Macro-F1** over the three severity classes is shared by the baseline and the training code.

Moved out of ``ml/train.py`` in Phase 2 task 6 so ``ml/baseline.py`` can fit its cut-offs with
the same metric without importing ``ml/train.py`` (which imports the baseline). ``ml.train``
re-exports :func:`macro_f1`, so ``train.macro_f1`` keeps working.

Decision written down before any real label exists: macro-F1 always averages all three classes.
A class with no true and no predicted row scores 0 (scikit-learn ``labels=[High, Medium, Low]``,
``zero_division=0``), so a fold cannot look better by missing a class.

**Verdict metrics** (Phase 3 task 4, used by :mod:`ml.run_eval`) score one workflow's answers
against confirmed expected verdicts, with the definitions of ADR 0008 and ADR 0012:

- accuracy: answer equals expected, over every scored decision;
- false PASS: expected FAIL or UNKNOWN, answered PASS; its rate is over the decisions expected FAIL
  or UNKNOWN (the ones a PASS can wrongly clear);
- unnecessary UNKNOWN: expected PASS or FAIL, answered UNKNOWN; its rate is over the decisions
  expected PASS or FAIL (the ones that had a definite answer).

A rate whose denominator is 0 is ``None`` ("not defined"), never 0, so an empty table cannot look
perfect.

Example:
    >>> from changetwin.schema import Priority
    >>> macro_f1([Priority.HIGH, Priority.LOW], [Priority.HIGH, Priority.LOW])
    0.6666666666666666
    >>> from changetwin.schema import Verdict
    >>> table = VerdictCounts.from_pairs([(Verdict.UNKNOWN, Verdict.PASS)])
    >>> false_pass_count(table), false_pass_rate(table), accuracy(table)
    (1, 1.0, 0.0)
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from changetwin.errors import TrainingError
from changetwin.schema import Priority, Verdict
from ml.rows import LEVELS

__all__ = [
    "VERDICT_ORDER",
    "VerdictCounts",
    "accuracy",
    "false_pass_count",
    "false_pass_rate",
    "macro_f1",
    "unnecessary_unknown_count",
    "unnecessary_unknown_rate",
]

VERDICT_ORDER: Final[tuple[Verdict, ...]] = (Verdict.PASS, Verdict.FAIL, Verdict.UNKNOWN)
"""Row and column order of every confusion table: PASS, FAIL, UNKNOWN."""

_UNSAFE_IF_PASSED: Final = frozenset({Verdict.FAIL, Verdict.UNKNOWN})
"""Expected verdicts that a PASS answer wrongly clears (ADR 0008, false PASS)."""

_DEFINITE: Final = frozenset({Verdict.PASS, Verdict.FAIL})
"""Expected verdicts that have a definite answer, so UNKNOWN is unnecessary (ADR 0012)."""

_ALL_CELLS: Final = frozenset((e, a) for e in VERDICT_ORDER for a in VERDICT_ORDER)
"""The nine cells of a verdict confusion table."""


def _f1(true_positive: int, false_positive: int, false_negative: int) -> float:
    """F1 of one class, with 0 for every undefined ratio (``zero_division=0``)."""
    predicted = true_positive + false_positive
    actual = true_positive + false_negative
    precision = true_positive / predicted if predicted else 0.0
    recall = true_positive / actual if actual else 0.0
    total = precision + recall
    return 2 * precision * recall / total if total else 0.0


def macro_f1(
    y_true: Sequence[Priority],
    y_pred: Sequence[Priority],
    labels: Sequence[Priority] = LEVELS,
) -> float:
    """Return macro-F1: the plain mean of the per-class F1 scores over ``labels``.

    Args:
        y_true: The true classes.
        y_pred: The predicted classes, in the same order.
        labels: The classes that count; by default all three, even if a class is absent.

    Returns:
        A value from 0 to 1.

    Raises:
        TrainingError: If the two lists differ in length, are empty, or ``labels`` is empty.
    """
    if len(y_true) != len(y_pred):
        msg = f"macro_f1: {len(y_true)} true values but {len(y_pred)} predictions"
        raise TrainingError(msg)
    if not y_true or not labels:
        msg = "macro_f1: nothing to score"
        raise TrainingError(msg)
    pairs = Counter(zip(y_true, y_pred, strict=True))
    true_counts = Counter(y_true)
    pred_counts = Counter(y_pred)
    scores = [
        _f1(
            pairs[(label, label)],
            pred_counts[label] - pairs[(label, label)],
            true_counts[label] - pairs[(label, label)],
        )
        for label in labels
    ]
    return sum(scores) / len(scores)


@dataclass(frozen=True, slots=True)
class VerdictCounts:
    """A 3 x 3 confusion table: rows are expected verdicts, columns are answered verdicts.

    Build it with :meth:`from_pairs`. Every one of the nine cells is present (0 if empty), so a
    workflow that never answers UNKNOWN still has an UNKNOWN column.

    Attributes:
        cells: ``(expected, answered)`` -> count, read-only.
    """

    cells: Mapping[tuple[Verdict, Verdict], int]

    def __post_init__(self) -> None:
        """Check that the nine cells are all present and hold counts, then freeze them.

        Raises:
            TrainingError: If a cell is missing or extra, or a count is not a whole number >= 0.
        """
        if set(self.cells) != _ALL_CELLS:
            msg = "a verdict table needs exactly the nine (expected, answered) cells"
            raise TrainingError(msg)
        for key, value in self.cells.items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                msg = f"verdict table cell {key} must be a whole number >= 0"
                raise TrainingError(msg)
        object.__setattr__(self, "cells", MappingProxyType(dict(self.cells)))

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[Verdict, Verdict]]) -> VerdictCounts:
        """Count ``(expected, answered)`` pairs.

        Args:
            pairs: One pair per scored decision.

        Returns:
            The table; an empty input gives nine zero cells.

        Raises:
            TrainingError: If a value is not PASS, FAIL or UNKNOWN.
        """
        counts = dict.fromkeys(_ALL_CELLS, 0)
        for expected, answered in pairs:
            try:
                key = (Verdict(expected), Verdict(answered))
            except ValueError as exc:
                msg = f"verdict pair ({expected!r}, {answered!r}) is not PASS, FAIL or UNKNOWN"
                raise TrainingError(msg) from exc
            counts[key] += 1
        return cls(counts)

    def count(self, expected: Verdict, answered: Verdict) -> int:
        """Return one cell.

        Args:
            expected: The row.
            answered: The column.

        Returns:
            How many decisions had this expected and this answered verdict.
        """
        return self.cells[(expected, answered)]

    @property
    def total(self) -> int:
        """Every scored decision."""
        return sum(self.cells.values())

    @property
    def correct(self) -> int:
        """Decisions whose answer equals the expected verdict (the diagonal)."""
        return sum(self.count(verdict, verdict) for verdict in VERDICT_ORDER)

    def expected_in(self, verdicts: frozenset[Verdict]) -> int:
        """Return how many decisions had one of ``verdicts`` as their expected verdict.

        Args:
            verdicts: Expected verdicts to count.

        Returns:
            The sum of those rows.
        """
        return sum(n for (expected, _), n in self.cells.items() if expected in verdicts)


def _rate(numerator: int, denominator: int) -> float | None:
    """Return ``numerator / denominator``, or ``None`` when the denominator is 0."""
    return numerator / denominator if denominator else None


def accuracy(table: VerdictCounts) -> float | None:
    """Return the share of decisions answered as expected.

    Args:
        table: The confusion table of one workflow.

    Returns:
        A value from 0 to 1, or ``None`` if the table is empty.
    """
    return _rate(table.correct, table.total)


def false_pass_count(table: VerdictCounts) -> int:
    """Return how many decisions were expected FAIL or UNKNOWN but answered PASS (ADR 0008).

    Args:
        table: The confusion table of one workflow.

    Returns:
        The false PASS count.
    """
    return sum(table.count(expected, Verdict.PASS) for expected in _UNSAFE_IF_PASSED)


def false_pass_rate(table: VerdictCounts) -> float | None:
    """Return the false PASS count over the decisions expected FAIL or UNKNOWN.

    Args:
        table: The confusion table of one workflow.

    Returns:
        A value from 0 to 1, or ``None`` if no decision was expected FAIL or UNKNOWN.
    """
    return _rate(false_pass_count(table), table.expected_in(_UNSAFE_IF_PASSED))


def unnecessary_unknown_count(table: VerdictCounts) -> int:
    """Return how many decisions were expected PASS or FAIL but answered UNKNOWN (ADR 0012).

    Args:
        table: The confusion table of one workflow.

    Returns:
        The unnecessary UNKNOWN count.
    """
    return sum(table.count(expected, Verdict.UNKNOWN) for expected in _DEFINITE)


def unnecessary_unknown_rate(table: VerdictCounts) -> float | None:
    """Return the unnecessary UNKNOWN count over the decisions expected PASS or FAIL.

    Args:
        table: The confusion table of one workflow.

    Returns:
        A value from 0 to 1, or ``None`` if no decision was expected PASS or FAIL.
    """
    return _rate(unnecessary_unknown_count(table), table.expected_in(_DEFINITE))
