"""Macro-F1 over the three severity classes, shared by the baseline and the training code.

Moved out of ``ml/train.py`` in Phase 2 task 6 so ``ml/baseline.py`` can fit its cut-offs with
the same metric without importing ``ml/train.py`` (which imports the baseline). ``ml.train``
re-exports :func:`macro_f1`, so ``train.macro_f1`` keeps working.

Decision written down before any real label exists: macro-F1 always averages all three classes.
A class with no true and no predicted row scores 0 (scikit-learn ``labels=[High, Medium, Low]``,
``zero_division=0``), so a fold cannot look better by missing a class.

Example:
    >>> from changetwin.schema import Priority
    >>> macro_f1([Priority.HIGH, Priority.LOW], [Priority.HIGH, Priority.LOW])
    0.6666666666666666
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from changetwin.errors import TrainingError
from changetwin.schema import Priority
from ml.rows import LEVELS

__all__ = ["macro_f1"]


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
