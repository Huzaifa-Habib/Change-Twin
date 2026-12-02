"""The feature row: eight features (``ml/features.md``), a topology and a severity class.

The feature names and their order are fixed by PROJECT_SPEC section 8. A row knows its topology so
that leave-one-topology-out folds can be built; the topology is never a feature.

Example:
    >>> from changetwin.schema import Priority
    >>> row = FeatureRow("SYN-A", (3, 1, 12, 2, 1, 4, 1.0, 0), Priority.HIGH)
    >>> row.feature("affected_flows")
    12.0
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Final

from changetwin.errors import FeatureRowError
from changetwin.schema import Priority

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

LEVELS: Final[tuple[Priority, ...]] = (Priority.HIGH, Priority.MEDIUM, Priority.LOW)
"""The three severity classes. All three always count in macro-F1, even if a fold lacks one."""

TOPOLOGY_PATTERN: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
"""Allowed topology names (the identifier pattern of CLAUDE.md)."""


@dataclass(frozen=True, slots=True)
class FeatureRow:
    """One ranked FAIL: its eight feature values, its topology and its severity class.

    Attributes:
        topology: The network the row comes from (``T1`` to ``T3``, or ``SYN-*`` in a dry run).
        features: The eight values in :data:`FEATURE_NAMES` order, stored as floats.
        label: The severity class the model learns.
    """

    topology: str
    features: tuple[float, ...]
    label: Priority

    def __post_init__(self) -> None:
        """Check the topology name, the feature count and that every value is a finite number.

        Raises:
            FeatureRowError: If any check fails.
        """
        if not TOPOLOGY_PATTERN.fullmatch(self.topology):
            msg = f"feature row: bad topology name {self.topology!r}"
            raise FeatureRowError(msg)
        if len(self.features) != len(FEATURE_NAMES):
            msg = f"feature row: {len(self.features)} features, expected {len(FEATURE_NAMES)}"
            raise FeatureRowError(msg)
        values: list[float] = []
        for name, value in zip(FEATURE_NAMES, self.features, strict=True):
            if isinstance(value, bool) or not isinstance(value, int | float):
                msg = f"feature row: {name} is not a number"
                raise FeatureRowError(msg)
            if not math.isfinite(value):
                msg = f"feature row: {name} is not finite"
                raise FeatureRowError(msg)
            values.append(float(value))
        try:
            label = Priority(self.label)
        except ValueError as exc:
            msg = f"feature row: label {self.label!r} is not High, Medium or Low"
            raise FeatureRowError(msg) from exc
        object.__setattr__(self, "features", tuple(values))
        object.__setattr__(self, "label", label)

    def feature(self, name: str) -> float:
        """Return one feature value by name.

        Args:
            name: A name from :data:`FEATURE_NAMES`.

        Returns:
            The value as a float.

        Raises:
            FeatureRowError: If the name is not one of the eight features.
        """
        if name not in FEATURE_NAMES:
            msg = f"unknown feature {name!r}"
            raise FeatureRowError(msg)
        return self.features[FEATURE_NAMES.index(name)]
