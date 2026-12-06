"""Tests for ``ml/baseline.py``: rule_priority x affected_flows, cut-offs fitted on training rows.

The rows here are synthetic: either from :mod:`ml.synthetic` (classes from random weights) or
hand-made rows in abstract ``SYN-*`` topologies whose classes are arbitrary fixtures chosen to make
the cut-off search checkable by hand. None of them is a severity label for any case, and none says
how a case should be labelled (CLAUDE.md, "Human-only work").
"""

from __future__ import annotations

import ast
from collections.abc import Sequence
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin.errors import TrainingError
from changetwin.features import FEATURE_NAMES, build_all_features
from changetwin.schema import Priority, ResultBody
from ml import baseline, train
from ml.baseline import (
    ABOVE_LARGEST,
    SCORE_FEATURES,
    BaselineCutoffs,
    baseline_score,
    candidate_cutoffs,
    fit_baseline,
)
from ml.metrics import macro_f1
from ml.rows import LEVELS, FeatureRow
from ml.synthetic import generate_rows

H, M, L = Priority.HIGH, Priority.MEDIUM, Priority.LOW
ROOT = Path(__file__).parents[2]
RANK = {L: 0, M: 1, H: 2}


def row(topology: str, priority: float, flows: float, level: Priority) -> FeatureRow:
    """A synthetic row: only rule_priority and affected_flows vary; the class is a fixture."""
    return FeatureRow(topology, (priority, 1, flows, 2, 0, 4, 5 / 6, 1), level)


# ---------------------------------------------------------------- the score


def test_score_uses_exactly_the_two_spec_features() -> None:
    assert SCORE_FEATURES == ("rule_priority", "affected_flows")
    assert set(SCORE_FEATURES) <= set(FEATURE_NAMES)


@pytest.mark.parametrize(
    ("priority", "flows", "expected"),
    [(1, 0, 0.0), (1, 1, 1.0), (2, 5, 10.0), (3, 7, 21.0), (3, 0, 0.0)],
)
def test_score_fixed_examples(priority: int, flows: int, expected: float) -> None:
    assert baseline_score(row("SYN-A", priority, flows, L)) == expected
    assert baseline_score((priority, 0, flows, 0, 0, 0, 1.0, 0)) == expected


def test_score_ignores_the_other_six_features() -> None:
    a = (2, 0, 5, 1, 0, 1, 1.0, 0)
    b = (2, 1, 5, 9, 1, 8, 1 / 6, 5)
    assert baseline_score(a) == baseline_score(b) == 10.0  # noqa: PLR2004


@pytest.mark.parametrize(
    "bad",
    [
        (1, 0, 5),
        (1, 0, 5, 0, 0, 0, 1.0, 0, 9),
        (True, 0, 5, 0, 0, 0, 1.0, 0),
        (1, 0, float("nan"), 0, 0, 0, 1.0, 0),
        (1, 0, float("inf"), 0, 0, 0, 1.0, 0),
        ("1", 0, 5, 0, 0, 0, 1.0, 0),
    ],
)
def test_score_refuses_malformed_values(bad: Sequence[float]) -> None:
    with pytest.raises(TrainingError):
        baseline_score(bad)


# ---------------------------------------------------------------- the cut-offs


@pytest.mark.parametrize(
    ("score", "expected"),
    [(0.0, L), (3.99, L), (4.0, M), (9.99, M), (10.0, H), (1e6, H)],
)
def test_classify_boundaries(score: float, expected: Priority) -> None:
    # The boundaries are inclusive: a score equal to a cut-off goes to the higher class.
    assert BaselineCutoffs(low=4.0, high=10.0).classify(score) is expected


def test_equal_cutoffs_leave_medium_empty() -> None:
    cutoffs = BaselineCutoffs(low=5.0, high=5.0)
    assert [cutoffs.classify(s) for s in (4.0, 5.0, 6.0)] == [L, H, H]


def test_predict_on_rows_and_plain_vectors() -> None:
    cutoffs = BaselineCutoffs(low=4.0, high=10.0)
    rows = [row("SYN-A", 1, 3, L), row("SYN-A", 2, 2, L), row("SYN-A", 2, 5, L)]
    assert cutoffs.predict(rows) == [L, M, H]
    assert cutoffs.predict([r.features for r in rows]) == [L, M, H]


@pytest.mark.parametrize(
    ("low", "high"),
    [(5.0, 4.0), (float("nan"), 1.0), (0.0, float("inf")), (True, 2.0), ("1", 2.0)],
)
def test_cutoffs_refuse_bad_values(low: float, high: float) -> None:
    with pytest.raises(TrainingError):
        BaselineCutoffs(low=low, high=high)


def test_candidate_cutoffs_order_and_extra_value() -> None:
    pairs = [(c.low, c.high) for c in candidate_cutoffs([4.0, 1.0, 4.0])]
    top = 4.0 + ABOVE_LARGEST
    assert pairs == [(1.0, 1.0), (1.0, 4.0), (1.0, top), (4.0, 4.0), (4.0, top), (top, top)]


def test_candidate_cutoffs_refuse_no_scores() -> None:
    with pytest.raises(TrainingError):
        candidate_cutoffs([])


# ---------------------------------------------------------------- fitting on training rows only


def test_fit_on_a_hand_checkable_example() -> None:
    # Scores 1, 2 | 10 | 27 with fixture classes L, L, M, H: (10, 27) separates them exactly.
    rows = [
        row("SYN-A", 1, 1, L),
        row("SYN-A", 1, 2, L),
        row("SYN-A", 2, 5, M),
        row("SYN-A", 3, 9, H),
    ]
    cutoffs = fit_baseline(rows)
    assert cutoffs == BaselineCutoffs(low=10.0, high=27.0)
    assert cutoffs.predict(rows) == [L, L, M, H]


def test_fit_breaks_ties_with_the_smallest_pair() -> None:
    # Both rows score 3. Candidates (3, 3) -> all High and (4, 4) -> all Low tie on macro-F1
    # (2/9 each), (3, 4) -> all Medium scores 0; the first of the tied pairs must win.
    rows = [row("SYN-A", 1, 3, L), row("SYN-A", 3, 1, H)]
    assert fit_baseline(rows) == candidate_cutoffs([3.0, 3.0])[0]


def test_fit_refuses_no_rows() -> None:
    with pytest.raises(TrainingError):
        fit_baseline([])


@given(st.integers(0, 2**32 - 1))
def test_property_fit_is_optimal_over_its_candidates(seed: int) -> None:
    rows = [r for r in generate_rows(seed, 4) if r.topology != "SYN-C"]
    cutoffs = fit_baseline(rows)
    truth = [r.label for r in rows]
    scores = [baseline_score(r) for r in rows]
    best = macro_f1(truth, cutoffs.predict(rows))
    candidates = candidate_cutoffs(scores)
    assert cutoffs in candidates
    assert all(macro_f1(truth, c.predict(rows)) <= best for c in candidates)
    first_best = next(c for c in candidates if macro_f1(truth, c.predict(rows)) == best)
    assert cutoffs == first_best


@given(st.integers(0, 2**32 - 1))
def test_property_fit_is_deterministic_and_order_free(seed: int) -> None:
    rows = list(generate_rows(seed, 4))
    assert fit_baseline(rows) == fit_baseline(list(reversed(rows)))


@given(
    st.floats(0, 1e6, allow_nan=False),
    st.floats(0, 1e6, allow_nan=False),
    st.floats(0, 1e6, allow_nan=False),
    st.floats(0, 1e6, allow_nan=False),
)
def test_property_classify_is_monotonic(a: float, b: float, low: float, high: float) -> None:
    low, high = sorted((low, high))
    cutoffs = BaselineCutoffs(low=low, high=high)
    small, large = sorted((a, b))
    assert RANK[cutoffs.classify(small)] <= RANK[cutoffs.classify(large)]


@given(
    st.integers(1, 3),
    st.integers(0, 10_000_000),
    st.integers(1, 3),
    st.integers(0, 10_000_000),
)
def test_property_score_is_never_negative_and_grows(p: int, f: int, q: int, g: int) -> None:
    a = baseline_score((p, 0, f, 0, 0, 0, 1.0, 0))
    b = baseline_score((max(p, q), 0, max(f, g), 0, 0, 0, 1.0, 0))
    assert 0 <= a <= b


# ---------------------------------------------------------------- module: train uses this baseline


def test_train_reexports_the_same_objects() -> None:
    assert train.baseline_score is baseline.baseline_score
    assert train.BaselineCutoffs is baseline.BaselineCutoffs
    assert train.fit_baseline is baseline.fit_baseline
    assert train.macro_f1 is macro_f1


def test_train_evaluation_reports_the_baseline_fitted_per_fold() -> None:
    rows = generate_rows(2026, 6)
    evaluation = train.evaluate(rows)
    for fold in evaluation.folds:
        training = [r for r in rows if r.topology != fold.test_topology]
        expected = fit_baseline(training)
        assert (fold.baseline_low, fold.baseline_high) == (expected.low, expected.high)
        held_out = [r for r in rows if r.topology == fold.test_topology]
        assert fold.baseline_macro_f1 == pytest.approx(
            macro_f1([r.label for r in held_out], expected.predict(held_out))
        )


def test_baseline_never_reads_cases_or_writes_labels() -> None:
    # The baseline is pure: no file access, and no import of the case loaders.
    source = (ROOT / "ml" / "baseline.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert not {name for name in calls if name in {"open", "Path"} or "write" in name}
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert not imported & {"load_case", "load_result", "load_rules", "CaseSpec"}


# ---------------------------------------------------------------- functional: result to class


def test_functional_hand_made_result_to_baseline_class() -> None:
    import test_features as tf  # noqa: PLC0415  (hand-made result builder, tests/unit)

    result: ResultBody = tf.make_result(
        {tf.RuleId.R1: tf.FAIL, tf.RuleId.R2: tf.FAIL, tf.RuleId.R6: tf.UNKNOWN},
        {tf.RuleId.R1: (4, 2, 3), tf.RuleId.R2: (2, 1, 2)},
        change_type="MIXED",
    )
    vectors = build_all_features(result)
    # R1: priority 3 x 4 flows = 12; R2: priority 1 x 2 flows = 2 (example rules.yaml).
    assert [baseline_score(v.values()) for v in vectors] == [12.0, 2.0]
    cutoffs = BaselineCutoffs(low=2.0, high=12.0)
    assert cutoffs.predict([v.values() for v in vectors]) == [H, M]
    # Ranking never touches the verdicts of the result.
    assert [entry.verdict for entry in result.rules] == [
        tf.FAIL,
        tf.FAIL,
        tf.PASS,
        tf.PASS,
        tf.PASS,
        tf.UNKNOWN,
    ]
    assert all(entry.priority is None for entry in result.rules)


def test_levels_are_the_three_classes() -> None:
    assert set(LEVELS) == {H, M, L}
