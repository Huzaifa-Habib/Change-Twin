"""Synthetic feature rows for the Phase 1 training dry run. They are not data and not labels.

The rows exist only in memory, only to exercise ``ml/train.py`` (folds, baseline, Random Forest,
macro-F1, model hash) before any real case exists. Rules this module keeps:

- Topology names are ``SYN-A``, ``SYN-B`` and ``SYN-C``, never ``T1`` to ``T3``.
- Nothing is written to disk, and nothing is ever placed with the dataset cases.
- The synthetic classes come from **random weights** drawn from the seeded generator, binned into
  thirds. They encode no human judgement and no reading of ``ml/rubric.md``, so they must never be
  used as an example of how to label a case.

Example:
    >>> rows = generate_rows(seed=7, rows_per_topology=5)
    >>> sorted({row.topology for row in rows})
    ['SYN-A', 'SYN-B', 'SYN-C']
"""

from __future__ import annotations

from typing import Final

import numpy as np

from changetwin.errors import TrainingError
from changetwin.schema import Priority
from ml.rows import FEATURE_NAMES, FeatureRow

SYNTHETIC_TOPOLOGIES: Final[tuple[str, ...]] = ("SYN-A", "SYN-B", "SYN-C")
"""Abstract topology names, so a synthetic row can never be mistaken for a lab network."""

RULE_COUNT: Final = 6
"""Rules per result (R1 to R6), used for ``coverage_ratio``."""

MIN_ROWS_PER_TOPOLOGY: Final = 3
"""Fewer rows than this cannot hold all three classes in a fold."""

NOISE_SCALE: Final = 0.5
"""Spread of the random noise added to the synthetic score."""


def _features(rng: np.random.Generator, flow_scale: float) -> tuple[float, ...]:
    """Draw one row of the eight features; ``coverage_ratio`` agrees with ``unknown_rules``.

    Args:
        rng: The seeded generator.
        flow_scale: Mean number of changed flows for this topology.

    Returns:
        The eight values in :data:`ml.rows.FEATURE_NAMES` order.
    """
    unknown = int(rng.choice([0, 0, 0, 1, 2]))
    return (
        float(rng.integers(1, 4)),  # rule_priority
        float(rng.integers(0, 2)),  # protected_hit
        float(rng.poisson(flow_scale)),  # affected_flows
        float(rng.integers(1, 5)),  # affected_subnets
        float(rng.integers(0, 2)),  # change_acl
        float(rng.integers(1, 6)),  # trace_length
        (RULE_COUNT - unknown) / RULE_COUNT,  # coverage_ratio
        float(unknown),  # unknown_rules
    )


def generate_rows(seed: int, rows_per_topology: int = 30) -> tuple[FeatureRow, ...]:
    """Generate clearly synthetic feature rows from a seeded generator.

    The same seed always gives the same rows. Each topology gets its own mean number of changed
    flows, so the held-out topology differs a little from the training ones, as real networks do.

    Args:
        seed: Seed for :func:`numpy.random.default_rng`.
        rows_per_topology: Rows per synthetic topology (at least 3).

    Returns:
        ``3 * rows_per_topology`` rows, grouped by topology in :data:`SYNTHETIC_TOPOLOGIES` order.

    Raises:
        TrainingError: If ``rows_per_topology`` is below :data:`MIN_ROWS_PER_TOPOLOGY`.
    """
    if rows_per_topology < MIN_ROWS_PER_TOPOLOGY:
        msg = f"rows_per_topology must be at least {MIN_ROWS_PER_TOPOLOGY}"
        raise TrainingError(msg)
    rng = np.random.default_rng(seed)
    weights = rng.normal(size=len(FEATURE_NAMES))
    flow_scales = rng.uniform(3.0, 15.0, size=len(SYNTHETIC_TOPOLOGIES))
    drawn = [
        (topology, _features(rng, float(scale)))
        for topology, scale in zip(SYNTHETIC_TOPOLOGIES, flow_scales, strict=True)
        for _ in range(rows_per_topology)
    ]
    matrix = np.array([features for _, features in drawn])
    spread = matrix.std(axis=0)
    standardised = (matrix - matrix.mean(axis=0)) / np.where(spread > 0, spread, 1.0)
    scores = standardised @ weights + rng.normal(scale=NOISE_SCALE, size=len(drawn))
    lower, upper = np.quantile(scores, [1 / 3, 2 / 3])
    rows = []
    for (topology, features), score in zip(drawn, scores, strict=True):
        if score >= upper:
            level = Priority.HIGH
        elif score >= lower:
            level = Priority.MEDIUM
        else:
            level = Priority.LOW
        rows.append(FeatureRow(topology, features, level))
    return tuple(rows)
