"""The rule-based severity baseline that the Random Forest is compared against (PROJECT_SPEC §8).

The baseline is exactly the one PROJECT_SPEC section 8 fixes, and nothing more:

- **Score** = ``rule_priority`` x ``affected_flows`` (two of the eight features of
  ``ml/features.md``; :func:`baseline_score`).
- **Two cut-offs** turn the score into a class: High if score >= ``high``, Medium if
  score >= ``low``, else Low (:class:`BaselineCutoffs`).
- **The cut-offs are fitted on training rows only** (:func:`fit_baseline`): every pair
  ``low <= high`` taken from the training scores (plus one value above the largest, so a class may
  be empty) is tried, the pair with the best training macro-F1 wins, and ties go to the smallest
  ``(low, high)``. Held-out rows are never passed to the fit; ``ml/train.py`` calls it once per
  leave-one-topology-out fold on that fold's training rows.

What the baseline does **not** do: it does not encode ``ml/rubric.md``. The rubric is guidance for
the two human labellers; turning it into rules would be a tool suggesting labels, which CLAUDE.md
("Human-only work") forbids, and it would make the comparison circular. The baseline also never
creates a label: it only predicts a class for a row, and it learns its cut-offs from labels that
people made. It never changes a verdict.

The baseline reads either a :class:`ml.rows.FeatureRow` or a plain sequence of the eight values in
``FEATURE_NAMES`` order (for example :meth:`changetwin.features.FeatureVector.values`).

Example:
    >>> from changetwin.schema import Priority
    >>> cutoffs = BaselineCutoffs(low=4.0, high=10.0)
    >>> baseline_score((3, 1, 5, 2, 1, 4, 1.0, 0))
    15.0
    >>> cutoffs.classify(15.0) is Priority.HIGH
    True
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from changetwin.errors import TrainingError
from changetwin.features import FEATURE_NAMES
from changetwin.schema import Priority
from ml.metrics import macro_f1
from ml.rows import FeatureRow

__all__ = [
    "SCORE_FEATURES",
    "BaselineCutoffs",
    "baseline_score",
    "candidate_cutoffs",
    "fit_baseline",
]

SCORE_FEATURES: Final[tuple[str, str]] = ("rule_priority", "affected_flows")
"""The two features the baseline multiplies (PROJECT_SPEC section 8)."""

_PRIORITY_INDEX: Final = FEATURE_NAMES.index(SCORE_FEATURES[0])
_FLOWS_INDEX: Final = FEATURE_NAMES.index(SCORE_FEATURES[1])

ABOVE_LARGEST: Final = 1.0
"""Added to the largest training score to make the extra candidate that leaves a class empty."""

Features = FeatureRow | Sequence[float]
"""A feature row, or the eight values in ``FEATURE_NAMES`` order."""


def _values(features: Features) -> tuple[float, ...]:
    """Return the eight values of a row or a plain sequence, checked.

    Args:
        features: A :class:`FeatureRow` or eight numbers.

    Returns:
        The eight values as floats.

    Raises:
        TrainingError: If there are not eight values, or one is not a finite number.
    """
    raw = features.features if isinstance(features, FeatureRow) else tuple(features)
    if len(raw) != len(FEATURE_NAMES):
        msg = f"baseline: {len(raw)} feature values, expected {len(FEATURE_NAMES)}"
        raise TrainingError(msg)
    values = []
    for name, value in zip(FEATURE_NAMES, raw, strict=True):
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            msg = f"baseline: {name} is not a finite number"
            raise TrainingError(msg)
        values.append(float(value))
    return tuple(values)


def baseline_score(features: Features) -> float:
    """Return the baseline score ``rule_priority`` x ``affected_flows``.

    Args:
        features: A feature row, or the eight values in ``FEATURE_NAMES`` order.

    Returns:
        The score (0 or more for valid features).

    Raises:
        TrainingError: If the values are malformed.
    """
    values = _values(features)
    return values[_PRIORITY_INDEX] * values[_FLOWS_INDEX]


@dataclass(frozen=True, slots=True)
class BaselineCutoffs:
    """The two baseline cut-offs: High if score >= ``high``, Medium if score >= ``low``, else Low.

    Attributes:
        low: Lower cut-off.
        high: Upper cut-off, at least ``low``.
    """

    low: float
    high: float

    def __post_init__(self) -> None:
        """Check that both cut-offs are finite numbers and ``low <= high``.

        Raises:
            TrainingError: If a check fails.
        """
        for name in ("low", "high"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                msg = f"baseline cut-off {name} is not a number"
                raise TrainingError(msg)
            if not math.isfinite(value):
                msg = f"baseline cut-off {name} is not finite"
                raise TrainingError(msg)
        if self.low > self.high:
            msg = f"baseline cut-offs: low {self.low} is above high {self.high}"
            raise TrainingError(msg)

    def classify(self, score: float) -> Priority:
        """Classify one score.

        Args:
            score: A baseline score.

        Returns:
            High, Medium or Low.
        """
        if score >= self.high:
            return Priority.HIGH
        if score >= self.low:
            return Priority.MEDIUM
        return Priority.LOW

    def predict(self, rows: Sequence[Features]) -> list[Priority]:
        """Classify rows by their baseline score.

        Args:
            rows: Feature rows, or sequences of the eight values.

        Returns:
            One class per row, in order.

        Raises:
            TrainingError: If a row is malformed.
        """
        return [self.classify(baseline_score(row)) for row in rows]


def candidate_cutoffs(scores: Sequence[float]) -> list[BaselineCutoffs]:
    """Return every cut-off pair the fit tries, in search order.

    Candidates are the distinct scores, sorted, plus one value :data:`ABOVE_LARGEST` above the
    largest; every pair ``low <= high`` of candidates is listed, ``low`` first then ``high``.

    Args:
        scores: Training scores (at least one).

    Returns:
        The pairs, smallest ``(low, high)`` first.

    Raises:
        TrainingError: If there are no scores.
    """
    if not scores:
        msg = "baseline: no training scores"
        raise TrainingError(msg)
    distinct = sorted(set(scores))
    candidates = [*distinct, distinct[-1] + ABOVE_LARGEST]
    return [
        BaselineCutoffs(low, high) for i, low in enumerate(candidates) for high in candidates[i:]
    ]


def fit_baseline(train_rows: Sequence[FeatureRow]) -> BaselineCutoffs:
    """Fit the baseline cut-offs on training rows only.

    The pair with the best training macro-F1 wins; on a tie the first pair in
    :func:`candidate_cutoffs` order (the smallest ``(low, high)``) is kept.

    Args:
        train_rows: The training rows of one fold. Held-out rows must never be passed here.

    Returns:
        The fitted cut-offs.

    Raises:
        TrainingError: If there are no training rows.
    """
    if not train_rows:
        msg = "fit_baseline: no training rows"
        raise TrainingError(msg)
    truth = [row.label for row in train_rows]
    scores = [baseline_score(row) for row in train_rows]
    candidates = candidate_cutoffs(scores)
    best_score = -1.0
    best = candidates[0]
    for cutoffs in candidates:
        score = macro_f1(truth, [cutoffs.classify(value) for value in scores])
        if score > best_score:
            best_score, best = score, cutoffs
    return best
