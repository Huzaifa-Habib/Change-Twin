"""Experiment for ADR 0009 (issue #29): which base value makes per-tree path contributions add up.

ADR 0009 explains each ranking with per-tree path contributions (the "Saabas" method): follow the
row's path in every tree, and credit each split's change in class share to the split's feature.
The forest's probability is then ``base + sum(contributions)``. This script checks, on clearly
synthetic rows from :mod:`ml.synthetic`, which ``base`` makes that sum exact:

- **Mean of the trees' root-node class shares.** Each tree's path telescopes from its root share to
  its leaf share, so averaging over trees gives exactly ``predict_proba``.
- **Training-set class share.** With ``bootstrap=True`` (the scikit-learn default, which
  ``ml/train.py`` keeps) each tree's root sees a bootstrap resample, so its share differs from the
  training-set share and the sum is off. With ``bootstrap=False`` both bases coincide (control).

Nothing is written to disk. The synthetic classes come from random weights (:mod:`ml.synthetic`)
and are not severity labels. Owner of ``ml/``: Jahanzaib (M4); this file is self-contained and
only reads ``ml.synthetic`` and ``ml.train``.

Example:
    ``uv run python -m ml.experiments.base_value``
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import RandomForestClassifier

from ml.rows import FeatureRow
from ml.synthetic import generate_rows
from ml.train import MODEL_PARAMS

LOGGER: Final = logging.getLogger(__name__)

DEFAULT_SEED: Final = 2026
DEFAULT_ROWS_PER_TOPOLOGY: Final = 30
TOLERANCE: Final = 1e-9
"""The ADR 0009 acceptance tolerance for ``base + sum(contributions) == predict_proba``."""
LEAF: Final = -1
"""scikit-learn's marker in ``children_left`` for a leaf node."""

FloatArray = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class Outcome:
    """The result of one experiment run.

    Attributes:
        bootstrap: Whether the forest used bootstrap resampling.
        rows: Number of synthetic rows explained.
        classes: Class names in the column order of ``predict_proba``.
        training_share: Share of each class in the training rows.
        root_mean_share: Mean over trees of each tree's root-node class share.
        max_error_root_mean: Largest ``|base + sum(contributions) - predict_proba|`` over every row
            and class, with ``base`` = ``root_mean_share``.
        max_error_training: The same, with ``base`` = ``training_share``.
        rows_within_tolerance_training: Rows whose every class is within :data:`TOLERANCE` when
            ``base`` = ``training_share``.
    """

    bootstrap: bool
    rows: int
    classes: tuple[str, ...]
    training_share: tuple[float, ...]
    root_mean_share: tuple[float, ...]
    max_error_root_mean: float
    max_error_training: float
    rows_within_tolerance_training: int


@dataclass(frozen=True, slots=True)
class TreeArrays:
    """The public arrays of one fitted tree, read once (each ``tree_`` attribute access copies).

    Attributes:
        children_left: Left child of each node, or :data:`LEAF`.
        children_right: Right child of each node, or :data:`LEAF`.
        feature: Split feature index of each node.
        threshold: Split threshold of each node (go left when ``value <= threshold``).
        shares: Class share of each node, shape ``(node_count, n_classes)``.
    """

    children_left: tuple[int, ...]
    children_right: tuple[int, ...]
    feature: tuple[int, ...]
    threshold: tuple[float, ...]
    shares: FloatArray


def node_shares(tree: Any) -> FloatArray:
    """Return each node's class share (each row of ``tree_.value`` divided by its sum).

    Args:
        tree: A fitted ``sklearn.tree._tree.Tree`` (``estimator.tree_``).

    Returns:
        An array of shape ``(node_count, n_classes)`` whose rows sum to 1.
    """
    values = np.asarray(tree.value, dtype=np.float64)[:, 0, :]
    shares: FloatArray = values / values.sum(axis=1, keepdims=True)
    return shares


def tree_arrays(tree: Any) -> TreeArrays:
    """Read the arrays of a fitted tree that a path walk needs.

    Args:
        tree: A fitted ``sklearn.tree._tree.Tree`` (``estimator.tree_``).

    Returns:
        The tree's :class:`TreeArrays`.
    """
    return TreeArrays(
        children_left=tuple(int(node) for node in tree.children_left),
        children_right=tuple(int(node) for node in tree.children_right),
        feature=tuple(int(index) for index in tree.feature),
        threshold=tuple(float(value) for value in tree.threshold),
        shares=node_shares(tree),
    )


def path_contributions(arrays: TreeArrays, row: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Follow ``row`` from the root to a leaf and credit each split to its feature.

    Args:
        arrays: The tree, from :func:`tree_arrays`.
        row: One feature row, shape ``(n_features,)``.

    Returns:
        ``(root_share, contributions)``: the root node's class share, shape ``(n_classes,)``, and
        the per-feature change in class share, shape ``(n_features, n_classes)``. By construction
        ``root_share + contributions.sum(axis=0)`` is the leaf's class share.
    """
    shares = arrays.shares
    contributions = np.zeros((row.shape[0], shares.shape[1]), dtype=np.float64)
    node = 0
    while arrays.children_left[node] != LEAF:
        feature = arrays.feature[node]
        if row[feature] <= arrays.threshold[node]:
            child = arrays.children_left[node]
        else:
            child = arrays.children_right[node]
        contributions[feature] += shares[child] - shares[node]
        node = child
    return shares[0].copy(), contributions


def forest_contributions(
    model: RandomForestClassifier, matrix: FloatArray
) -> tuple[FloatArray, FloatArray]:
    """Average the path contributions over every tree of the forest.

    Args:
        model: A fitted forest.
        matrix: Feature rows, shape ``(n_rows, n_features)``.

    Returns:
        ``(root_mean_share, contributions)``: the mean root share, shape ``(n_classes,)``, and the
        mean contributions, shape ``(n_rows, n_features, n_classes)``.
    """
    trees = [tree_arrays(estimator.tree_) for estimator in model.estimators_]
    n_classes = len(model.classes_)
    root_sum = np.zeros(n_classes, dtype=np.float64)
    total = np.zeros((matrix.shape[0], matrix.shape[1], n_classes), dtype=np.float64)
    for arrays in trees:
        root_sum += arrays.shares[0]
        for index, row in enumerate(matrix):
            _, contributions = path_contributions(arrays, row)
            total[index] += contributions
    return root_sum / len(trees), total / len(trees)


def training_share(labels: Sequence[str], classes: Sequence[str]) -> FloatArray:
    """Return each class's share of the training labels, in ``classes`` order.

    Args:
        labels: The training labels.
        classes: The class order (``model.classes_``).

    Returns:
        An array of shape ``(len(classes),)`` that sums to 1.
    """
    counts = np.array([sum(1 for label in labels if label == name) for name in classes])
    share: FloatArray = counts / counts.sum()
    return share


def run(rows: Sequence[FeatureRow], *, bootstrap: bool = True) -> Outcome:
    """Fit the spec's forest on ``rows`` and compare both base values on the same rows.

    Args:
        rows: Synthetic rows (from :func:`ml.synthetic.generate_rows`).
        bootstrap: Passed to ``RandomForestClassifier``; ``True`` is the default that
            ``ml/train.py`` uses.

    Returns:
        The measured :class:`Outcome`.
    """
    matrix = np.array([row.features for row in rows], dtype=np.float64)
    labels = [row.label.value for row in rows]
    model = RandomForestClassifier(**MODEL_PARAMS, bootstrap=bootstrap)
    model.fit(matrix, labels)
    classes = tuple(str(name) for name in model.classes_)
    probabilities = np.asarray(model.predict_proba(matrix), dtype=np.float64)
    root_mean, contributions = forest_contributions(model, matrix)
    summed = contributions.sum(axis=1)
    base_training = training_share(labels, classes)
    error_root = np.abs(root_mean + summed - probabilities)
    error_training = np.abs(base_training + summed - probabilities)
    return Outcome(
        bootstrap=bootstrap,
        rows=len(rows),
        classes=classes,
        training_share=tuple(float(value) for value in base_training),
        root_mean_share=tuple(float(value) for value in root_mean),
        max_error_root_mean=float(error_root.max()),
        max_error_training=float(error_training.max()),
        rows_within_tolerance_training=int((error_training.max(axis=1) <= TOLERANCE).sum()),
    )


def describe(outcome: Outcome) -> list[str]:
    """Format an outcome as plain report lines.

    Args:
        outcome: A measured outcome.

    Returns:
        Lines for the log and the pull request body.
    """

    def shares(values: tuple[float, ...]) -> str:
        return ", ".join(
            f"{name} {value:.6f}" for name, value in zip(outcome.classes, values, strict=True)
        )

    return [
        f"bootstrap={outcome.bootstrap}, rows={outcome.rows}",
        f"  training-set share:     {shares(outcome.training_share)}",
        f"  mean of root shares:    {shares(outcome.root_mean_share)}",
        f"  max |error|, base = mean of root shares: {outcome.max_error_root_mean:.3e}",
        f"  max |error|, base = training-set share:  {outcome.max_error_training:.3e}",
        f"  rows within {TOLERANCE:g} with training-set share: "
        f"{outcome.rows_within_tolerance_training} of {outcome.rows}",
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Command line: ``python -m ml.experiments.base_value [--seed N] [--rows-per-topology N]``.

    Args:
        argv: Arguments without the program name (default: ``sys.argv[1:]``).

    Returns:
        0 when the root-share base is exact for every row (within :data:`TOLERANCE`), else 1.
    """
    parser = argparse.ArgumentParser(
        prog="python -m ml.experiments.base_value",
        description="ADR 0009 base-value experiment on synthetic rows (issue #29).",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--rows-per-topology", type=int, default=DEFAULT_ROWS_PER_TOPOLOGY)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    rows = generate_rows(seed=args.seed, rows_per_topology=args.rows_per_topology)
    LOGGER.info("SYNTHETIC rows (seed %d); classes are random, not labels", args.seed)
    exact = True
    for bootstrap in (True, False):
        outcome = run(rows, bootstrap=bootstrap)
        for line in describe(outcome):
            LOGGER.info("%s", line)
        exact = exact and outcome.max_error_root_mean <= TOLERANCE
    return 0 if exact else 1


if __name__ == "__main__":
    raise SystemExit(main())
