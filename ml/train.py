"""Leave-one-topology-out training and evaluation of the severity ranker (PROJECT_SPEC section 8).

What it does, for a list of :class:`ml.rows.FeatureRow`:

1. Builds one fold per topology: train on the others, test on that one
   (:func:`leave_one_topology_out`). A guard checks that no held-out row is in the training
   rows (:func:`check_no_leak`).
2. In each fold, fits the rule-based baseline (score = ``rule_priority`` x ``affected_flows``, two
   cut-offs) on the **training rows only**, and trains
   ``RandomForestClassifier(n_estimators=100, max_depth=4, random_state=42)`` on the same rows.
3. Scores both on the held-out rows with macro-F1 over High, Medium and Low (:func:`macro_f1`).
4. Trains a final model on every row, saves it with joblib, and writes its SHA-256 to a sidecar file
   (:func:`save_model`). :func:`load_model` checks that SHA-256 **before** unpickling, and refuses
   on a mismatch, because a joblib file is a pickle and can run code.

Phase 1 has only a dry run: ``python -m ml.train --dry-run`` uses synthetic rows from
:mod:`ml.synthetic`. Real rows and real labels arrive in Phase 4. Model files go to ``ml/models/``,
which is gitignored; no model is committed in Phase 1.

Decisions written down before any real label exists:

- **Macro-F1** always averages all three classes. A class with no true and no predicted row in a
  fold scores 0 (scikit-learn ``labels=[High, Medium, Low]``, ``zero_division=0``). This is the
  conservative choice: a fold cannot look better by missing a class.
- **Baseline cut-offs** are searched over every pair ``low <= high`` taken from the training scores
  (plus one value above the largest, so a class may be empty); the pair with the best training
  macro-F1 wins, and ties go to the smallest ``(low, high)``. Predict High if score >= high,
  Medium if score >= low, else Low.
- **The margin** is reported three ways: per fold, as the mean over folds, and pooled over every
  held-out prediction. Which one is the Objective 4 target is left to the owner and reviewers.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

import joblib
from sklearn.ensemble import RandomForestClassifier

from changetwin.errors import LeakageError, ModelIntegrityError, TrainingError
from changetwin.schema import Priority
from ml.rows import FEATURE_NAMES, LEVELS, FeatureRow
from ml.synthetic import generate_rows

LOGGER: Final = logging.getLogger(__name__)

MODEL_PARAMS: Final[dict[str, int]] = {"n_estimators": 100, "max_depth": 4, "random_state": 42}
"""Random Forest settings fixed by PROJECT_SPEC section 8. Never tuned."""

MODEL_DIR: Final = Path(__file__).parent / "models"
"""Where model files are written (gitignored by ``ml/.gitignore``)."""

DRY_RUN_MODEL_NAME: Final = "dry-run-model.joblib"
DRY_RUN_METRICS_NAME: Final = "dry-run-metrics.json"
DEFAULT_SEED: Final = 2026
DEFAULT_ROWS_PER_TOPOLOGY: Final = 30
MIN_TOPOLOGIES: Final = 2
SHA256_SUFFIX: Final = ".sha256"
SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
SIDECAR_FIELDS: Final = 2
HASH_CHUNK_BYTES: Final = 1 << 16
METRIC_DIGITS: Final = 4

ModelFactory = Callable[[], RandomForestClassifier]
"""Something that returns a new, untrained classifier (a test can pass a spy)."""


# ---------------------------------------------------------------- metrics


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


# ---------------------------------------------------------------- baseline


def baseline_score(row: FeatureRow) -> float:
    """Return the baseline score ``rule_priority`` x ``affected_flows`` (PROJECT_SPEC section 8).

    Args:
        row: A feature row.

    Returns:
        The score.
    """
    return row.feature("rule_priority") * row.feature("affected_flows")


@dataclass(frozen=True, slots=True)
class BaselineCutoffs:
    """The two baseline cut-offs: High if score >= ``high``, Medium if score >= ``low``, else Low.

    Attributes:
        low: Lower cut-off.
        high: Upper cut-off, at least ``low``.
    """

    low: float
    high: float

    def predict(self, rows: Sequence[FeatureRow]) -> list[Priority]:
        """Classify rows by their baseline score.

        Args:
            rows: Rows to classify.

        Returns:
            One class per row.
        """
        result = []
        for row in rows:
            score = baseline_score(row)
            if score >= self.high:
                result.append(Priority.HIGH)
            elif score >= self.low:
                result.append(Priority.MEDIUM)
            else:
                result.append(Priority.LOW)
        return result


def fit_baseline(train_rows: Sequence[FeatureRow]) -> BaselineCutoffs:
    """Fit the baseline cut-offs on training rows only (see the module docstring for the search).

    Args:
        train_rows: The training rows of one fold. Held-out rows must never be passed here.

    Returns:
        The cut-offs with the best training macro-F1.

    Raises:
        TrainingError: If there are no training rows.
    """
    if not train_rows:
        msg = "fit_baseline: no training rows"
        raise TrainingError(msg)
    truth = [row.label for row in train_rows]
    scores = sorted({baseline_score(row) for row in train_rows})
    candidates = [*scores, scores[-1] + 1.0]
    best_score = -1.0
    best = BaselineCutoffs(candidates[0], candidates[0])
    for i, low in enumerate(candidates):
        for high in candidates[i:]:
            cutoffs = BaselineCutoffs(low, high)
            score = macro_f1(truth, cutoffs.predict(train_rows))
            if score > best_score:
                best_score, best = score, cutoffs
    return best


# ---------------------------------------------------------------- folds


@dataclass(frozen=True, slots=True)
class Fold:
    """One leave-one-topology-out fold.

    Attributes:
        test_topology: The held-out topology.
        train: Rows of every other topology.
        test: Rows of the held-out topology.
    """

    test_topology: str
    train: tuple[FeatureRow, ...]
    test: tuple[FeatureRow, ...]


def check_no_leak(fold: Fold) -> None:
    """Refuse a fold whose training rows include the held-out topology or a held-out row.

    Args:
        fold: The fold to check.

    Together the two checks also rule out one row being in both lists: such a row would have to
    belong to the held-out topology and to another one at once.

    Raises:
        LeakageError: If a training row belongs to the held-out topology, or a test row does not.
    """
    if any(row.topology == fold.test_topology for row in fold.train):
        msg = f"fold {fold.test_topology}: a held-out row is in the training rows"
        raise LeakageError(msg)
    if any(row.topology != fold.test_topology for row in fold.test):
        msg = f"fold {fold.test_topology}: a test row comes from another topology"
        raise LeakageError(msg)


def leave_one_topology_out(rows: Sequence[FeatureRow]) -> list[Fold]:
    """Build one fold per topology, in sorted topology order, each checked by :func:`check_no_leak`.

    Args:
        rows: Every row.

    Returns:
        The folds.

    Raises:
        TrainingError: If the rows come from fewer than two topologies.
    """
    topologies = sorted({row.topology for row in rows})
    if len(topologies) < MIN_TOPOLOGIES:
        msg = f"leave-one-topology-out needs at least {MIN_TOPOLOGIES} topologies, got {topologies}"
        raise TrainingError(msg)
    folds = []
    for topology in topologies:
        fold = Fold(
            test_topology=topology,
            train=tuple(row for row in rows if row.topology != topology),
            test=tuple(row for row in rows if row.topology == topology),
        )
        check_no_leak(fold)
        folds.append(fold)
    return folds


# ---------------------------------------------------------------- model


def make_model() -> RandomForestClassifier:
    """Return a new, untrained Random Forest with the settings fixed by the spec.

    Returns:
        ``RandomForestClassifier(n_estimators=100, max_depth=4, random_state=42)``.
    """
    return RandomForestClassifier(**MODEL_PARAMS)


def _matrix(rows: Sequence[FeatureRow]) -> list[list[float]]:
    return [list(row.features) for row in rows]


def fit_model(
    train_rows: Sequence[FeatureRow], factory: ModelFactory = make_model
) -> RandomForestClassifier:
    """Train a classifier on training rows only.

    Args:
        train_rows: The training rows.
        factory: Returns the untrained classifier.

    Returns:
        The trained classifier.
    """
    model = factory()
    model.fit(_matrix(train_rows), [row.label.value for row in train_rows])
    return model


def predict(model: RandomForestClassifier, rows: Sequence[FeatureRow]) -> list[Priority]:
    """Predict a class for each row.

    Args:
        model: A trained classifier.
        rows: Rows to classify.

    Returns:
        One class per row.
    """
    return [Priority(str(value)) for value in model.predict(_matrix(rows))]


# ---------------------------------------------------------------- evaluation


@dataclass(frozen=True, slots=True)
class FoldResult:
    """The scores of one fold.

    Attributes:
        test_topology: The held-out topology.
        train_rows: Number of training rows.
        test_rows: Number of held-out rows.
        model_macro_f1: Random Forest macro-F1 on the held-out rows.
        baseline_macro_f1: Baseline macro-F1 on the held-out rows.
        baseline_low: Lower baseline cut-off fitted on the training rows.
        baseline_high: Upper baseline cut-off fitted on the training rows.
    """

    test_topology: str
    train_rows: int
    test_rows: int
    model_macro_f1: float
    baseline_macro_f1: float
    baseline_low: float
    baseline_high: float


@dataclass(frozen=True, slots=True)
class Evaluation:
    """Leave-one-topology-out scores.

    Attributes:
        folds: One result per fold.
        mean_model_macro_f1: Mean of the fold model scores.
        mean_baseline_macro_f1: Mean of the fold baseline scores.
        pooled_model_macro_f1: Model macro-F1 over every held-out prediction together.
        pooled_baseline_macro_f1: Baseline macro-F1 over every held-out prediction together.
    """

    folds: tuple[FoldResult, ...]
    mean_model_macro_f1: float
    mean_baseline_macro_f1: float
    pooled_model_macro_f1: float
    pooled_baseline_macro_f1: float

    @property
    def mean_margin(self) -> float:
        """Mean model macro-F1 minus mean baseline macro-F1."""
        return self.mean_model_macro_f1 - self.mean_baseline_macro_f1

    @property
    def pooled_margin(self) -> float:
        """Pooled model macro-F1 minus pooled baseline macro-F1."""
        return self.pooled_model_macro_f1 - self.pooled_baseline_macro_f1

    def to_dict(self) -> dict[str, Any]:
        """Return the scores as plain JSON-ready data, rounded to four decimals.

        Returns:
            A dictionary with ``folds``, the means, the pooled scores and both margins.
        """
        data = asdict(self)
        data["mean_margin"] = self.mean_margin
        data["pooled_margin"] = self.pooled_margin
        rounded: dict[str, Any] = _rounded(data)
        return rounded


def _rounded(value: Any) -> Any:
    """Round every float in nested dicts and lists to :data:`METRIC_DIGITS` decimals."""
    if isinstance(value, float):
        return round(value, METRIC_DIGITS)
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_rounded(item) for item in value]
    return value


def evaluate(rows: Sequence[FeatureRow], factory: ModelFactory = make_model) -> Evaluation:
    """Run leave-one-topology-out evaluation of the Random Forest and the baseline.

    Args:
        rows: Every row.
        factory: Returns an untrained classifier for each fold.

    Returns:
        The per-fold, mean and pooled scores.
    """
    results = []
    pooled_truth: list[Priority] = []
    pooled_model: list[Priority] = []
    pooled_baseline: list[Priority] = []
    for fold in leave_one_topology_out(rows):
        cutoffs = fit_baseline(fold.train)
        model = fit_model(fold.train, factory)
        truth = [row.label for row in fold.test]
        model_pred = predict(model, fold.test)
        baseline_pred = cutoffs.predict(fold.test)
        pooled_truth.extend(truth)
        pooled_model.extend(model_pred)
        pooled_baseline.extend(baseline_pred)
        result = FoldResult(
            test_topology=fold.test_topology,
            train_rows=len(fold.train),
            test_rows=len(fold.test),
            model_macro_f1=macro_f1(truth, model_pred),
            baseline_macro_f1=macro_f1(truth, baseline_pred),
            baseline_low=cutoffs.low,
            baseline_high=cutoffs.high,
        )
        LOGGER.info(
            "fold %s: train %d, test %d, model macro-F1 %.4f, baseline macro-F1 %.4f",
            result.test_topology,
            result.train_rows,
            result.test_rows,
            result.model_macro_f1,
            result.baseline_macro_f1,
        )
        results.append(result)
    return Evaluation(
        folds=tuple(results),
        mean_model_macro_f1=sum(r.model_macro_f1 for r in results) / len(results),
        mean_baseline_macro_f1=sum(r.baseline_macro_f1 for r in results) / len(results),
        pooled_model_macro_f1=macro_f1(pooled_truth, pooled_model),
        pooled_baseline_macro_f1=macro_f1(pooled_truth, pooled_baseline),
    )


# ---------------------------------------------------------------- model file and its hash


def sha256_file(path: Path) -> str:
    """Return the SHA-256 of a file as 64 lower-case hex digits.

    Args:
        path: The file.

    Returns:
        The hex digest.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_sidecar(model_path: Path) -> Path:
    """Return the sidecar path that records a model's SHA-256 (``<model>.sha256``).

    Args:
        model_path: The model file.

    Returns:
        The sidecar path next to it.
    """
    return model_path.with_name(model_path.name + SHA256_SUFFIX)


def save_model(model: RandomForestClassifier, path: Path) -> str:
    """Save a trained model with joblib and record its SHA-256 in the sidecar file.

    Args:
        model: The trained model.
        path: Where to write the model; the sidecar goes next to it.

    Returns:
        The SHA-256 of the written file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    digest = sha256_file(path)
    sha256_sidecar(path).write_text(f"{digest}  {path.name}\n", encoding="utf-8", newline="\n")
    LOGGER.info("saved %s (sha256 %s)", path.name, digest)
    return digest


def recorded_sha256(model_path: Path) -> str:
    """Read the SHA-256 recorded for a model at training time.

    Args:
        model_path: The model file.

    Returns:
        The recorded hex digest.

    Raises:
        ModelIntegrityError: If the sidecar is missing or does not hold one valid digest for this
            file name.
    """
    sidecar = sha256_sidecar(model_path)
    if not sidecar.is_file():
        msg = f"{model_path.name}: no recorded SHA-256 ({sidecar.name} is missing); not loading"
        raise ModelIntegrityError(msg)
    parts = sidecar.read_text(encoding="utf-8").split()
    if (
        len(parts) != SIDECAR_FIELDS
        or not SHA256_PATTERN.fullmatch(parts[0])
        or parts[1] != model_path.name
    ):
        msg = f"{sidecar.name}: not a valid SHA-256 record for {model_path.name}; not loading"
        raise ModelIntegrityError(msg)
    return parts[0]


def load_model(path: Path) -> RandomForestClassifier:
    """Load a model only after its SHA-256 matches the recorded one.

    The file is hashed and compared with :func:`recorded_sha256` **before** ``joblib.load`` runs,
    so a changed or replaced file is never unpickled.

    Args:
        path: The model file (a regular file, not a symlink).

    Returns:
        The loaded classifier.

    Raises:
        ModelIntegrityError: If the file is missing or a symlink, the record is missing or bad, the
            SHA-256 differs, or the file does not hold a Random Forest.
    """
    if path.is_symlink() or not path.is_file():
        msg = f"{path.name}: not a regular model file; not loading"
        raise ModelIntegrityError(msg)
    expected = recorded_sha256(path)
    actual = sha256_file(path)
    if not hmac.compare_digest(actual, expected):
        msg = f"{path.name}: SHA-256 {actual} does not match the recorded {expected}; not loading"
        raise ModelIntegrityError(msg)
    model = joblib.load(path)
    if not isinstance(model, RandomForestClassifier):
        msg = f"{path.name}: does not hold a RandomForestClassifier"
        raise ModelIntegrityError(msg)
    return model


# ---------------------------------------------------------------- command line


@dataclass(frozen=True, slots=True)
class DryRunOutput:
    """What a dry run produced.

    Attributes:
        evaluation: The leave-one-topology-out scores.
        model_path: The final model trained on every synthetic row.
        model_sha256: Its SHA-256, also in the sidecar file.
        metrics_path: The JSON file with the scores.
    """

    evaluation: Evaluation
    model_path: Path
    model_sha256: str
    metrics_path: Path


def dry_run(
    seed: int = DEFAULT_SEED,
    rows_per_topology: int = DEFAULT_ROWS_PER_TOPOLOGY,
    model_dir: Path = MODEL_DIR,
) -> DryRunOutput:
    """Evaluate and train on synthetic rows, save the model with its hash, and load it back.

    Args:
        seed: Seed of the synthetic row generator (the model seed stays 42).
        rows_per_topology: Synthetic rows per topology.
        model_dir: Folder for the model, its sidecar and the metrics file.

    Returns:
        The scores and the written paths.
    """
    rows = generate_rows(seed, rows_per_topology)
    evaluation = evaluate(rows)
    model_path = model_dir / DRY_RUN_MODEL_NAME
    digest = save_model(fit_model(rows), model_path)
    load_model(model_path)
    metrics = {
        "synthetic": True,
        "note": "SYNTHETIC dry run: random rows and random classes; these numbers mean nothing",
        "seed": seed,
        "rows_per_topology": rows_per_topology,
        "features": list(FEATURE_NAMES),
        "model_params": MODEL_PARAMS,
        "model_sha256": digest,
        **evaluation.to_dict(),
    }
    metrics_path = model_dir / DRY_RUN_METRICS_NAME
    metrics_path.write_text(
        json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return DryRunOutput(evaluation, model_path, digest, metrics_path)


def main(argv: Sequence[str] | None = None) -> int:
    """Command line: ``python -m ml.train --dry-run [--seed N] [--rows-per-topology N]``.

    Args:
        argv: Arguments without the program name (default: ``sys.argv[1:]``).

    Returns:
        0 on success, 2 if ``--dry-run`` is missing (real training arrives in Phase 4).
    """
    parser = argparse.ArgumentParser(
        prog="python -m ml.train",
        description="Leave-one-topology-out training of the severity ranker (Phase 1: dry run).",
    )
    parser.add_argument("--dry-run", action="store_true", help="train on synthetic rows only")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--rows-per-topology", type=int, default=DEFAULT_ROWS_PER_TOPOLOGY)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not args.dry_run:
        LOGGER.error("only --dry-run exists in Phase 1; training on real labels arrives in Phase 4")
        return 2
    output = dry_run(args.seed, args.rows_per_topology, MODEL_DIR)
    result = output.evaluation
    LOGGER.info("SYNTHETIC dry run (seed %d); the numbers below mean nothing", args.seed)
    LOGGER.info(
        "mean macro-F1: model %.4f, baseline %.4f, margin %+.4f",
        result.mean_model_macro_f1,
        result.mean_baseline_macro_f1,
        result.mean_margin,
    )
    LOGGER.info(
        "pooled macro-F1: model %.4f, baseline %.4f, margin %+.4f",
        result.pooled_model_macro_f1,
        result.pooled_baseline_macro_f1,
        result.pooled_margin,
    )
    LOGGER.info("model %s, sha256 %s", output.model_path, output.model_sha256)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
