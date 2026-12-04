"""Unit tests for ``ml/train.py``, ``ml/rows.py`` and ``ml/synthetic.py`` (Phase 1 task 7).

Every row here is synthetic or hand-made. No test reads a case or a label sheet.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path

import joblib
import pytest
from hypothesis import given
from hypothesis import strategies as st
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score

from changetwin.errors import (
    ChangeTwinError,
    FeatureRowError,
    LeakageError,
    ModelIntegrityError,
    TrainingError,
)
from changetwin.schema import Priority
from ml import train
from ml.rows import FEATURE_NAMES, LEVELS, FeatureRow
from ml.synthetic import SYNTHETIC_TOPOLOGIES, generate_rows

H, M, L = Priority.HIGH, Priority.MEDIUM, Priority.LOW
SEED = 11
SMALL = 8


def row(
    topology: str, priority: float, flows: float, label: Priority, protected: float = 0
) -> FeatureRow:
    """A hand-made row; only the features the test needs differ from fixed values."""
    return FeatureRow(topology, (priority, protected, flows, 1, 1, 3, 1.0, 0), label)


# ---------------------------------------------------------------- macro-F1


def test_macro_f1_hand_example() -> None:
    # Rows are the truth, columns the prediction (study guide c.7, classes X, Y, Z = H, M, L):
    #   true H: 8 H, 2 M, 0 L    true M: 3 H, 4 M, 3 L    true L: 0 H, 1 M, 4 L
    truth = [H] * 10 + [M] * 10 + [L] * 5
    pred = [H] * 8 + [M] * 2 + [H] * 3 + [M] * 4 + [L] * 3 + [M] * 1 + [L] * 4
    f1_high = 2 * (8 / 11) * (8 / 10) / (8 / 11 + 8 / 10)  # 16/21
    f1_medium = 2 * (4 / 7) * (4 / 10) / (4 / 7 + 4 / 10)  # 8/17
    f1_low = 2 * (4 / 7) * (4 / 5) / (4 / 7 + 4 / 5)  # 2/3
    expected = (f1_high + f1_medium + f1_low) / 3
    assert train.macro_f1(truth, pred) == pytest.approx(expected)
    assert round(train.macro_f1(truth, pred), 3) == 0.633  # noqa: PLR2004


def test_macro_f1_perfect_and_absent_class() -> None:
    assert train.macro_f1([H, M, L], [H, M, L]) == pytest.approx(1.0)
    # Low never occurs and is never predicted: it still counts, with F1 = 0 (zero_division=0).
    assert train.macro_f1([H, M], [H, M]) == pytest.approx(2 / 3)


def test_macro_f1_always_wrong_is_zero() -> None:
    assert train.macro_f1([H, H], [L, L]) == 0.0


@given(
    st.lists(st.tuples(st.sampled_from(LEVELS), st.sampled_from(LEVELS)), min_size=1, max_size=40)
)
def test_macro_f1_matches_scikit_learn(pairs: list[tuple[Priority, Priority]]) -> None:
    truth = [t for t, _ in pairs]
    pred = [p for _, p in pairs]
    expected = f1_score(
        [t.value for t in truth],
        [p.value for p in pred],
        labels=[level.value for level in LEVELS],
        average="macro",
        zero_division=0,
    )
    assert train.macro_f1(truth, pred) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("truth", "pred", "labels"),
    [([H], [H, M], LEVELS), ([], [], LEVELS), ([H], [H], ())],
)
def test_macro_f1_refuses_bad_input(
    truth: list[Priority], pred: list[Priority], labels: Sequence[Priority]
) -> None:
    with pytest.raises(TrainingError):
        train.macro_f1(truth, pred, labels)


# ---------------------------------------------------------------- baseline


def test_baseline_score_is_priority_times_flows() -> None:
    assert train.baseline_score(row("A", 3, 7, H)) == 21.0  # noqa: PLR2004


def test_baseline_cutoffs_boundaries() -> None:
    cutoffs = train.BaselineCutoffs(low=4.0, high=10.0)
    rows = [row("A", 1, 3, L), row("A", 1, 4, L), row("A", 2, 4, L), row("A", 1, 10, L)]
    assert cutoffs.predict(rows) == [L, M, M, H]


def test_fit_baseline_separable_training_rows() -> None:
    rows = [row("A", 1, 1, L), row("A", 1, 2, L), row("A", 2, 5, M), row("A", 3, 9, H)]
    cutoffs = train.fit_baseline(rows)
    assert cutoffs.predict(rows) == [L, L, M, H]
    assert cutoffs == train.BaselineCutoffs(low=10.0, high=27.0)


def test_fit_baseline_refuses_no_rows() -> None:
    with pytest.raises(TrainingError):
        train.fit_baseline([])


def test_baseline_is_fitted_on_training_rows_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # Training scores: Low 1, 2; Medium 10, 12; High 27, 24, so the training fit is (10, 24).
    # Held-out topology "Z" has six High rows with score 11: if Z were used, the upper cut-off
    # would drop to 11.
    rows = [
        row("A", 1, 1, L),
        row("A", 2, 5, M),
        row("A", 3, 9, H),
        row("B", 1, 2, L),
        row("B", 2, 6, M),
        row("B", 3, 8, H),
        *(row("Z", 1, 11, H) for _ in range(6)),
    ]
    seen: list[set[str]] = []
    real_fit = train.fit_baseline

    def spy(train_rows: Sequence[FeatureRow]) -> train.BaselineCutoffs:
        seen.append({r.topology for r in train_rows})
        return real_fit(train_rows)

    monkeypatch.setattr(train, "fit_baseline", spy)
    evaluation = train.evaluate(rows)
    assert seen == [{"B", "Z"}, {"A", "Z"}, {"A", "B"}]
    fold_z = evaluation.folds[2]
    assert fold_z.test_topology == "Z"
    expected = real_fit([r for r in rows if r.topology != "Z"])
    assert (fold_z.baseline_low, fold_z.baseline_high) == (expected.low, expected.high)
    assert expected != real_fit(rows)


# ---------------------------------------------------------------- folds and leakage


def test_folds_hold_out_one_topology_each() -> None:
    rows = generate_rows(SEED, SMALL)
    folds = train.leave_one_topology_out(rows)
    assert [fold.test_topology for fold in folds] == list(SYNTHETIC_TOPOLOGIES)
    for fold in folds:
        assert {r.topology for r in fold.test} == {fold.test_topology}
        assert fold.test_topology not in {r.topology for r in fold.train}
        assert len(fold.train) + len(fold.test) == len(rows)


def test_leakage_guard_rejects_held_out_rows_in_training() -> None:
    a, b = row("A", 1, 1, L), row("B", 1, 1, L)
    with pytest.raises(LeakageError, match="held-out row"):
        train.check_no_leak(train.Fold("B", (a, b), (b,)))
    with pytest.raises(LeakageError, match="another topology"):
        train.check_no_leak(train.Fold("B", (a,), (a, b)))


def test_leakage_guard_rejects_a_shared_row() -> None:
    shared = row("A", 1, 1, L)
    with pytest.raises(LeakageError, match="held-out row"):
        train.check_no_leak(train.Fold("A", (shared, row("B", 1, 1, L)), (shared,)))


def test_leakage_guard_accepts_a_clean_fold() -> None:
    train.check_no_leak(train.Fold("B", (row("A", 1, 1, L),), (row("B", 1, 1, L),)))


def test_model_never_trains_on_the_held_out_topology(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = generate_rows(SEED, SMALL)
    test_features = {
        topology: {r.features for r in rows if r.topology == topology}
        for topology in SYNTHETIC_TOPOLOGIES
    }
    fitted: list[list[list[float]]] = []

    class SpyForest(RandomForestClassifier):  # type: ignore[misc]
        def fit(self, x: list[list[float]], y: list[str]) -> SpyForest:
            fitted.append(x)
            return super().fit(x, y)  # type: ignore[no-any-return]

    def factory() -> RandomForestClassifier:
        return SpyForest(**train.MODEL_PARAMS)

    train.evaluate(rows, factory)
    assert len(fitted) == len(SYNTHETIC_TOPOLOGIES)
    for topology, x in zip(SYNTHETIC_TOPOLOGIES, fitted, strict=True):
        train_features = {tuple(values) for values in x}
        own = {r.features for r in rows if r.topology == topology}
        others = {r.features for r in rows if r.topology != topology}
        assert len(x) == sum(1 for r in rows if r.topology != topology)
        assert train_features == others
        assert not (own - others) & train_features
        assert test_features[topology] == own


def test_folds_need_two_topologies() -> None:
    with pytest.raises(TrainingError):
        train.leave_one_topology_out([row("A", 1, 1, L)])


# ---------------------------------------------------------------- model and determinism


def test_make_model_uses_the_spec_settings() -> None:
    params = train.make_model().get_params()
    assert (params["n_estimators"], params["max_depth"], params["random_state"]) == (100, 4, 42)


@pytest.fixture(scope="module")
def evaluation() -> train.Evaluation:
    """One leave-one-topology-out evaluation on small synthetic rows, shared by several tests."""
    return train.evaluate(generate_rows(SEED, SMALL))


@pytest.fixture(scope="module")
def trained() -> RandomForestClassifier:
    """One model trained on every small synthetic row, shared by several tests."""
    return train.fit_model(generate_rows(SEED, SMALL))


def test_same_seed_same_metrics(evaluation: train.Evaluation) -> None:
    first = evaluation.to_dict()
    second = train.evaluate(generate_rows(SEED, SMALL)).to_dict()
    assert first == second
    assert len(first["folds"]) == len(SYNTHETIC_TOPOLOGIES)
    for key in ("mean_model_macro_f1", "pooled_baseline_macro_f1", "mean_margin"):
        assert math.isfinite(first[key])


def test_evaluation_margins(evaluation: train.Evaluation) -> None:
    assert evaluation.mean_margin == pytest.approx(
        evaluation.mean_model_macro_f1 - evaluation.mean_baseline_macro_f1
    )
    assert evaluation.pooled_margin == pytest.approx(
        evaluation.pooled_model_macro_f1 - evaluation.pooled_baseline_macro_f1
    )


def test_predict_returns_levels(trained: RandomForestClassifier) -> None:
    assert set(train.predict(trained, generate_rows(SEED, SMALL))) <= set(LEVELS)


# ---------------------------------------------------------------- model hash


@pytest.fixture
def saved_model(tmp_path: Path, trained: RandomForestClassifier) -> tuple[Path, str]:
    """A small trained model saved with its SHA-256 sidecar."""
    path = tmp_path / "m.joblib"
    digest = train.save_model(trained, path)
    return path, digest


def test_save_writes_sidecar_with_the_file_sha256(saved_model: tuple[Path, str]) -> None:
    path, digest = saved_model
    assert digest == train.sha256_file(path)
    assert train.sha256_sidecar(path).read_text(encoding="utf-8") == f"{digest}  m.joblib\n"
    assert train.recorded_sha256(path) == digest
    assert isinstance(train.load_model(path), RandomForestClassifier)


def test_tampered_model_is_refused_before_unpickling(
    saved_model: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _ = saved_model
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))

    def must_not_load(*_args: object, **_kwargs: object) -> object:
        msg = "joblib.load ran on a file whose SHA-256 did not match"
        raise AssertionError(msg)

    monkeypatch.setattr(train.joblib, "load", must_not_load)
    with pytest.raises(ModelIntegrityError, match="does not match"):
        train.load_model(path)


def test_missing_sidecar_is_refused(saved_model: tuple[Path, str]) -> None:
    path, _ = saved_model
    train.sha256_sidecar(path).unlink()
    with pytest.raises(ModelIntegrityError, match="no recorded SHA-256"):
        train.load_model(path)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not-a-digest  m.joblib\n",
        f"{'0' * 64}  other.joblib\n",
        f"{'A' * 64}  m.joblib\n",
        f"{'0' * 64}  m.joblib extra\n",
    ],
)
def test_malformed_sidecar_is_refused(saved_model: tuple[Path, str], content: str) -> None:
    path, _ = saved_model
    train.sha256_sidecar(path).write_text(content, encoding="utf-8")
    with pytest.raises(ModelIntegrityError, match="not a valid SHA-256 record"):
        train.load_model(path)


def test_missing_model_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ModelIntegrityError, match="not a regular model file"):
        train.load_model(tmp_path / "absent.joblib")
    with pytest.raises(ModelIntegrityError, match="not a regular model file"):
        train.load_model(tmp_path)


def test_wrong_object_type_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "x.joblib"
    joblib.dump({"not": "a model"}, path)
    train.sha256_sidecar(path).write_text(f"{train.sha256_file(path)}  x.joblib\n", "utf-8")
    with pytest.raises(ModelIntegrityError, match="RandomForestClassifier"):
        train.load_model(path)


def test_model_integrity_error_is_a_changetwin_error() -> None:
    assert issubclass(ModelIntegrityError, ChangeTwinError)


# ---------------------------------------------------------------- dry run and command line


def test_dry_run_writes_model_hash_and_synthetic_metrics(tmp_path: Path) -> None:
    output = train.dry_run(seed=SEED, rows_per_topology=SMALL, model_dir=tmp_path)
    assert output.model_path == tmp_path / train.DRY_RUN_MODEL_NAME
    assert train.recorded_sha256(output.model_path) == output.model_sha256
    metrics = json.loads(output.metrics_path.read_text(encoding="utf-8"))
    assert metrics["synthetic"] is True
    assert "SYNTHETIC" in metrics["note"]
    assert metrics["model_params"] == train.MODEL_PARAMS
    assert metrics["features"] == list(FEATURE_NAMES)
    assert metrics["mean_model_macro_f1"] == output.evaluation.to_dict()["mean_model_macro_f1"]


def test_dry_run_is_deterministic(tmp_path: Path) -> None:
    first = train.dry_run(SEED, SMALL, tmp_path / "a")
    second = train.dry_run(SEED, SMALL, tmp_path / "b")
    assert first.evaluation == second.evaluation


def test_main_requires_dry_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(train, "MODEL_DIR", tmp_path)
    assert train.main([]) == 2  # noqa: PLR2004
    assert not list(tmp_path.iterdir())


def test_main_dry_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(train, "MODEL_DIR", tmp_path)
    assert train.main(["--dry-run", "--seed", str(SEED), "--rows-per-topology", str(SMALL)]) == 0
    assert (tmp_path / train.DRY_RUN_MODEL_NAME).is_file()
    assert train.sha256_sidecar(tmp_path / train.DRY_RUN_MODEL_NAME).is_file()
    assert (tmp_path / train.DRY_RUN_METRICS_NAME).is_file()


def test_default_model_dir_is_gitignored() -> None:
    ignore = (train.MODEL_DIR.parent / ".gitignore").read_text(encoding="utf-8").split()
    assert "models/" in ignore
    assert "*.joblib" in ignore


# ---------------------------------------------------------------- synthetic rows


def test_synthetic_rows_are_seeded_and_abstract() -> None:
    rows = generate_rows(SEED, SMALL)
    assert rows == generate_rows(SEED, SMALL)
    assert rows != generate_rows(SEED + 1, SMALL)
    assert len(rows) == SMALL * len(SYNTHETIC_TOPOLOGIES)
    assert {r.topology for r in rows} == set(SYNTHETIC_TOPOLOGIES)
    assert all(r.topology.startswith("SYN-") for r in rows)
    assert {r.label for r in rows} == set(LEVELS)


def test_synthetic_rows_are_internally_consistent() -> None:
    for r in generate_rows(SEED, SMALL):
        assert r.feature("rule_priority") in {1, 2, 3}
        assert r.feature("protected_hit") in {0, 1}
        assert r.feature("change_acl") in {0, 1}
        assert r.feature("affected_flows") >= 0
        assert r.feature("coverage_ratio") == pytest.approx((6 - r.feature("unknown_rules")) / 6)


def test_synthetic_rows_need_three_per_topology() -> None:
    with pytest.raises(TrainingError):
        generate_rows(SEED, 2)


# ---------------------------------------------------------------- feature rows


def test_feature_row_stores_floats_and_names() -> None:
    r = FeatureRow("T1", (3, 1, 12, 2, 1, 4, 1.0, 0), H)
    assert r.features == (3.0, 1.0, 12.0, 2.0, 1.0, 4.0, 1.0, 0.0)
    assert r.feature("trace_length") == 4.0  # noqa: PLR2004


def test_feature_row_accepts_label_text() -> None:
    r = FeatureRow("T1", (3, 1, 12, 2, 1, 4, 1.0, 0), "Medium")  # type: ignore[arg-type]
    assert r.label is Priority.MEDIUM


@pytest.mark.parametrize(
    ("topology", "features", "label"),
    [
        ("../T1", (1, 0, 1, 1, 1, 1, 1.0, 0), H),
        ("T1", (1, 0, 1), H),
        ("T1", (True, 0, 1, 1, 1, 1, 1.0, 0), H),
        ("T1", ("1", 0, 1, 1, 1, 1, 1.0, 0), H),
        ("T1", (1, 0, math.nan, 1, 1, 1, 1.0, 0), H),
        ("T1", (1, 0, 1, 1, 1, 1, 1.0, 0), "Critical"),
    ],
)
def test_feature_row_rejects_bad_values(
    topology: str, features: tuple[object, ...], label: object
) -> None:
    with pytest.raises(FeatureRowError):
        FeatureRow(topology, features, label)  # type: ignore[arg-type]


def test_feature_row_rejects_unknown_feature_name() -> None:
    with pytest.raises(FeatureRowError):
        row("A", 1, 1, L).feature("case_id")
