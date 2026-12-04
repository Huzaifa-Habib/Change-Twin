"""Unit tests for ``ml/experiments/base_value.py`` (ADR 0009, issue #29). Synthetic rows only."""

from __future__ import annotations

import logging

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sklearn.tree import DecisionTreeClassifier

from ml.experiments import base_value
from ml.synthetic import generate_rows

SMALL_ROWS = 4
CLEARLY_OFF = 1e-3
"""An error this large is far outside any floating-point rounding."""


def test_path_contributions_telescope_to_the_leaf_share() -> None:
    rows = generate_rows(seed=3, rows_per_topology=10)
    matrix = np.array([row.features for row in rows], dtype=np.float64)
    tree = DecisionTreeClassifier(max_depth=4, random_state=0).fit(
        matrix, [row.label.value for row in rows]
    )
    expected = tree.predict_proba(matrix)
    arrays = base_value.tree_arrays(tree.tree_)
    for index, row in enumerate(matrix):
        root, contributions = base_value.path_contributions(arrays, row)
        assert root + contributions.sum(axis=0) == pytest.approx(expected[index], abs=1e-12)


def test_path_contributions_credit_only_features_on_the_path() -> None:
    matrix = np.array([[0.0, 5.0], [1.0, 5.0], [0.0, 5.0], [1.0, 5.0]])
    tree = DecisionTreeClassifier(random_state=0).fit(matrix, ["A", "B", "A", "B"])
    root, contributions = base_value.path_contributions(
        base_value.tree_arrays(tree.tree_), matrix[0]
    )
    assert root == pytest.approx([0.5, 0.5])
    assert contributions[1] == pytest.approx([0.0, 0.0])
    assert contributions[0] == pytest.approx([0.5, -0.5])


def test_node_shares_rows_sum_to_one() -> None:
    rows = generate_rows(seed=5, rows_per_topology=SMALL_ROWS)
    matrix = np.array([row.features for row in rows], dtype=np.float64)
    tree = DecisionTreeClassifier(max_depth=3, random_state=0).fit(
        matrix, [row.label.value for row in rows]
    )
    shares = base_value.node_shares(tree.tree_)
    assert shares.sum(axis=1) == pytest.approx(np.ones(shares.shape[0]))


def test_training_share_counts_in_class_order() -> None:
    share = base_value.training_share(["High", "Low", "Low", "Medium"], ("High", "Low", "Medium"))
    assert share == pytest.approx([0.25, 0.5, 0.25])


def test_bootstrap_forest_needs_the_root_share_base() -> None:
    outcome = base_value.run(generate_rows(seed=2026, rows_per_topology=30), bootstrap=True)
    assert outcome.max_error_root_mean <= base_value.TOLERANCE
    assert outcome.max_error_training > CLEARLY_OFF
    assert outcome.rows_within_tolerance_training == 0
    assert outcome.root_mean_share != pytest.approx(outcome.training_share, abs=1e-6)


def test_without_bootstrap_both_bases_agree() -> None:
    outcome = base_value.run(generate_rows(seed=2026, rows_per_topology=30), bootstrap=False)
    assert outcome.max_error_root_mean <= base_value.TOLERANCE
    assert outcome.max_error_training <= base_value.TOLERANCE
    assert outcome.rows_within_tolerance_training == outcome.rows
    assert outcome.root_mean_share == pytest.approx(outcome.training_share, abs=1e-12)


@settings(max_examples=8, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**32 - 1))
def test_root_share_base_is_exact_for_any_seed(seed: int) -> None:
    outcome = base_value.run(generate_rows(seed=seed, rows_per_topology=SMALL_ROWS))
    assert outcome.max_error_root_mean <= base_value.TOLERANCE


def test_run_is_deterministic() -> None:
    rows = generate_rows(seed=11, rows_per_topology=SMALL_ROWS)
    assert base_value.run(rows) == base_value.run(rows)


def test_describe_names_both_bases() -> None:
    outcome = base_value.run(generate_rows(seed=7, rows_per_topology=SMALL_ROWS))
    lines = base_value.describe(outcome)
    assert lines[0] == f"bootstrap=True, rows={3 * SMALL_ROWS}"
    assert any("training-set share:" in line for line in lines)
    assert any("mean of root shares:" in line for line in lines)


def test_main_reports_and_exits_zero(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=base_value.LOGGER.name):
        code = base_value.main(["--seed", "2026", "--rows-per-topology", str(SMALL_ROWS)])
    assert code == 0
    assert "SYNTHETIC rows (seed 2026)" in caplog.text
    assert "bootstrap=False" in caplog.text


def test_main_exits_one_when_the_sum_is_not_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_value, "TOLERANCE", -1.0)
    assert base_value.main(["--rows-per-topology", str(SMALL_ROWS)]) == 1
