"""Evaluation dry run: score saved results against confirmed expected verdicts (Phase 3 task 4).

What it does:

1. For each case folder given on the command line, loads ``case.yaml`` through
   :func:`changetwin.schema.load_case`. A case whose ``expected_confirmed_by`` is ``null`` is
   **skipped and counted as skipped**; its results are not even read (CLAUDE.md, "Human-only work").
2. For each confirmed case and each workflow (``batfish_only``, ``any_warning``, ``changetwin``),
   loads ``<results>/<case folder name>/<workflow>.json`` through the schema loaders (a full
   ``result.json`` with :func:`changetwin.schema.load_result`, or, with ``--golden``, a golden file
   with :func:`changetwin.golden.load_golden_case`). The file is never trusted: it must stay inside
   the results folder, be a regular file within the size cap, validate, name the same workflow, and
   pass :func:`changetwin.schema.check_result_against_case`.
3. Scores the **target rule** of each case only (ADR 0008: the other rules have no confirmed
   expected verdict), and can add clearly synthetic decisions (``SYN-*`` ids, ``--synthetic N``).
4. Computes per workflow the accuracy, the false PASS count and rate, the unnecessary UNKNOWN count
   and rate (:mod:`ml.metrics`), and a confusion table per target rule.
5. Writes ``summary.csv``, ``confusion.csv`` and ``summary.md`` to an output folder (default: a
   fresh temporary folder). It refuses a folder inside the repository unless
   ``--allow-repo-output`` is given, and never overwrites a file.

Phase 3 has only a dry run: ``--dry-run`` is required, and every output row and heading says
:data:`DRY_RUN_LABEL`. The real evaluation on the 150 cases arrives in Phase 4. Severity labels
play no part here: this module reads verdicts only.

Exit codes of ``python -m ml.run_eval``:

- ``0``: the tables were written.
- ``1``: an input is missing or invalid (a case folder, ``case.yaml``, a result file, a result that
  does not match its case), or an output file could not be written.
- ``2``: a usage error: bad arguments, ``--dry-run`` missing, or the output folder refused (inside
  the repository without ``--allow-repo-output``, a symlink, not empty, or its parent missing).

Example:
    >>> table = summarise(synthetic_decisions(seed=1, cases=4), sources=(SOURCE_SYNTHETIC,))
    >>> [row.workflow.value for row in table]
    ['batfish_only', 'any_warning', 'changetwin']
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
import os
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np

from changetwin.errors import ChangeTwinError, SchemaError, TrainingError, UnsafePathError
from changetwin.golden import load_golden_case
from changetwin.inventory import resolve_inside
from changetwin.schema import (
    MAX_FILE_BYTES,
    RULE_IDS,
    CaseSpec,
    ResultBody,
    RuleId,
    Verdict,
    Workflow,
    check_result_against_case,
    is_valid_identifier,
    load_case,
    load_result,
)
from ml.metrics import (
    VERDICT_ORDER,
    VerdictCounts,
    accuracy,
    false_pass_count,
    false_pass_rate,
    unnecessary_unknown_count,
    unnecessary_unknown_rate,
)

__all__ = [
    "CASE_FILE",
    "DRY_RUN_LABEL",
    "EXIT_DATA_ERROR",
    "EXIT_OK",
    "EXIT_USAGE",
    "SOURCE_SAVED",
    "SOURCE_SYNTHETIC",
    "WORKFLOW_ORDER",
    "Decision",
    "LoadedCases",
    "WorkflowSummary",
    "check_output_dir",
    "confusion_rows",
    "load_decisions",
    "load_saved_result",
    "main",
    "render_markdown",
    "summarise",
    "summary_rows",
    "synthetic_decisions",
    "write_outputs",
]

LOGGER: Final = logging.getLogger(__name__)

DRY_RUN_LABEL: Final = "dry run — not evaluation results"
"""Written on every output row and as the Markdown title, so no number can be quoted as a result."""

WORKFLOW_ORDER: Final[tuple[Workflow, ...]] = (
    Workflow.BATFISH_ONLY,
    Workflow.ANY_WARNING,
    Workflow.CHANGETWIN,
)
"""The three workflows, in table order (PROJECT_SPEC section 6)."""

CASE_FILE: Final = "case.yaml"
"""The case spec inside each case folder."""

SOURCE_SAVED: Final = "saved"
"""Decisions read from saved result files."""

SOURCE_SYNTHETIC: Final = "synthetic"
"""Decisions drawn at random by :func:`synthetic_decisions`."""

SOURCES: Final[tuple[str, ...]] = (SOURCE_SAVED, SOURCE_SYNTHETIC)

SYNTHETIC_PREFIX: Final = "SYN-"
"""Every synthetic case id starts with this, so it can never be mistaken for a dataset case."""

MAX_SYNTHETIC_CASES: Final = 10_000
"""Largest ``--synthetic`` value accepted."""

DEFAULT_SEED: Final = 2026

EXIT_OK: Final = 0
EXIT_DATA_ERROR: Final = 1
EXIT_USAGE: Final = 2

SUMMARY_CSV: Final = "summary.csv"
CONFUSION_CSV: Final = "confusion.csv"
SUMMARY_MD: Final = "summary.md"
OUTPUT_FILES: Final[tuple[str, ...]] = (SUMMARY_CSV, CONFUSION_CSV, SUMMARY_MD)

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
"""The repository root; output inside it needs ``--allow-repo-output``."""

TEMP_PREFIX: Final = "changetwin-eval-dry-run-"

SUMMARY_HEADER: Final[tuple[str, ...]] = (
    "label",
    "source",
    "workflow",
    "scored",
    "correct",
    "accuracy",
    "expected_fail_or_unknown",
    "false_pass",
    "false_pass_rate",
    "expected_pass_or_fail",
    "unnecessary_unknown",
    "unnecessary_unknown_rate",
    "skipped_unconfirmed",
)

CONFUSION_HEADER: Final[tuple[str, ...]] = (
    "label",
    "source",
    "workflow",
    "rule",
    "expected",
    *(f"answered_{verdict.value}" for verdict in VERDICT_ORDER),
)


# ---------------------------------------------------------------- data


@dataclass(frozen=True, slots=True)
class Decision:
    """One scored answer: a workflow's verdict on a case's target rule, and the expected verdict.

    Attributes:
        source: :data:`SOURCE_SAVED` or :data:`SOURCE_SYNTHETIC`.
        case_id: The case id (``SYN-*`` for synthetic decisions).
        workflow: The workflow that answered.
        rule: The case's target rule.
        expected: The confirmed expected verdict.
        answered: The verdict the workflow gave.
    """

    source: str
    case_id: str
    workflow: Workflow
    rule: RuleId
    expected: Verdict
    answered: Verdict

    def __post_init__(self) -> None:
        """Check the source, the id pattern and the enum values.

        Raises:
            TrainingError: If any check fails.
        """
        if self.source not in SOURCES:
            msg = f"decision: unknown source {self.source!r}"
            raise TrainingError(msg)
        if not is_valid_identifier(self.case_id):
            msg = "decision: case id does not match ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
            raise TrainingError(msg)
        synthetic_id = self.case_id.startswith(SYNTHETIC_PREFIX)
        if synthetic_id != (self.source == SOURCE_SYNTHETIC):
            msg = f"decision: only synthetic decisions may use ids starting {SYNTHETIC_PREFIX}"
            raise TrainingError(msg)
        try:
            object.__setattr__(self, "workflow", Workflow(self.workflow))
            object.__setattr__(self, "rule", RuleId(self.rule))
            object.__setattr__(self, "expected", Verdict(self.expected))
            object.__setattr__(self, "answered", Verdict(self.answered))
        except ValueError as exc:
            msg = f"decision {self.case_id}: bad workflow, rule or verdict"
            raise TrainingError(msg) from exc


@dataclass(frozen=True, slots=True)
class LoadedCases:
    """What :func:`load_decisions` read from the case folders.

    Attributes:
        decisions: One decision per confirmed case and workflow.
        scored: Case ids whose expected verdict is confirmed, in the order given.
        skipped: Case ids skipped because ``expected_confirmed_by`` is ``null``.
    """

    decisions: tuple[Decision, ...]
    scored: tuple[str, ...]
    skipped: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowSummary:
    """The metrics of one workflow over the decisions of one source.

    Attributes:
        source: :data:`SOURCE_SAVED` or :data:`SOURCE_SYNTHETIC`.
        workflow: The workflow.
        table: Its confusion table over every target rule.
    """

    source: str
    workflow: Workflow
    table: VerdictCounts


# ---------------------------------------------------------------- loading


def _check_case_folder(folder: Path) -> Path:
    """Return ``folder`` as an absolute path after checking its name and that it is a real folder.

    Raises:
        UnsafePathError: If the name breaks the identifier rule, uses ``..``, is a symlink, or is
            not a folder.
    """
    if ".." in folder.parts:
        msg = f"case folder '{folder.as_posix()}' must not use '..'"
        raise UnsafePathError(msg)
    absolute = Path(os.path.abspath(folder))
    if not is_valid_identifier(absolute.name):
        msg = "case folder name does not match ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
        raise UnsafePathError(msg)
    if absolute.is_symlink() or not absolute.is_dir():
        msg = f"case folder '{folder.as_posix()}' is not a folder (symlinks are refused)"
        raise UnsafePathError(msg)
    return absolute


def load_saved_result(path: Path, *, golden: bool) -> ResultBody:
    """Load one saved result through the schema loaders, without trusting the file.

    Args:
        path: The ``.json`` file, already checked to lie inside the results folder.
        golden: ``True`` for a golden file (no ``created_at`` or ``git_commit``), ``False`` for a
            full ``result.json``.

    Returns:
        The validated result.

    Raises:
        SchemaError: If the file is missing, a symlink, not a regular file, too large, or invalid.
        GoldenFileError: If a golden file is invalid.
    """
    if path.is_symlink() or not path.is_file():
        msg = f"{path.as_posix()}: result file missing (or not a regular file)"
        raise SchemaError(msg)
    if not golden:
        return load_result(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        msg = f"{path.as_posix()}: file is larger than {MAX_FILE_BYTES} bytes"
        raise SchemaError(msg)
    return load_golden_case(path)


def _case_decisions(
    case: CaseSpec, folder_name: str, results_dir: Path, *, golden: bool
) -> tuple[Decision, ...]:
    """Return the three decisions (one per workflow) of one confirmed case."""
    decisions = []
    for workflow in WORKFLOW_ORDER:
        path = resolve_inside(results_dir, folder_name, f"{workflow.value}.json")
        result = load_saved_result(path, golden=golden)
        if result.workflow != workflow:
            msg = f"{path.as_posix()}: holds workflow {result.workflow}, expected {workflow}"
            raise SchemaError(msg)
        check_result_against_case(result, case)
        answered = next(entry.verdict for entry in result.rules if entry.rule == case.target_rule)
        decisions.append(
            Decision(SOURCE_SAVED, case.id, workflow, case.target_rule, case.expected, answered)
        )
    return tuple(decisions)


def load_decisions(
    case_dirs: Sequence[Path], results_dir: Path | None, *, golden: bool
) -> LoadedCases:
    """Read the confirmed cases and their saved results.

    Args:
        case_dirs: Case folders, each holding a ``case.yaml``.
        results_dir: The folder holding ``<case folder name>/<workflow>.json``. Needed only if a
            case is confirmed.
        golden: Whether the result files are golden files (see :func:`load_saved_result`).

    Returns:
        The decisions and the scored and skipped case ids.

    Raises:
        UnsafePathError: If a folder or file breaks a path rule.
        SchemaError: If a file is missing or invalid, or a result does not match its case.
        GoldenFileError: If a golden file is invalid.
        TrainingError: If two folders share a name or a case id, or ``results_dir`` is missing.
    """
    decisions: list[Decision] = []
    scored: list[str] = []
    skipped: list[str] = []
    names: set[str] = set()
    ids: set[str] = set()
    for given in case_dirs:
        folder = _check_case_folder(given)
        if folder.name in names:
            msg = f"case folder name {folder.name} given twice"
            raise TrainingError(msg)
        names.add(folder.name)
        case = load_case(resolve_inside(folder, CASE_FILE))
        if case.id in ids:
            msg = f"case id {case.id} given twice"
            raise TrainingError(msg)
        ids.add(case.id)
        if case.expected_confirmed_by is None:
            LOGGER.warning("%s: expected verdict not confirmed; skipped", case.id)
            skipped.append(case.id)
            continue
        if results_dir is None:
            msg = "--results is needed to score a confirmed case"
            raise TrainingError(msg)
        decisions.extend(_case_decisions(case, folder.name, results_dir, golden=golden))
        scored.append(case.id)
    return LoadedCases(tuple(decisions), tuple(scored), tuple(skipped))


def synthetic_decisions(seed: int, cases: int) -> tuple[Decision, ...]:
    """Draw clearly synthetic decisions: random rules, expected and answered verdicts.

    Each synthetic case (``SYN-0001`` ...) gets one rule and one expected verdict, then one random
    answer per workflow. They describe nothing about ChangeTwin; they only exercise the code.

    Args:
        seed: Seed for :func:`numpy.random.default_rng`.
        cases: How many synthetic cases (0 to :data:`MAX_SYNTHETIC_CASES`).

    Returns:
        ``3 * cases`` decisions.

    Raises:
        TrainingError: If ``cases`` is out of range.
    """
    if not 0 <= cases <= MAX_SYNTHETIC_CASES:
        msg = f"synthetic cases must be from 0 to {MAX_SYNTHETIC_CASES}"
        raise TrainingError(msg)
    rng = np.random.default_rng(seed)
    decisions = []
    for number in range(1, cases + 1):
        rule = RULE_IDS[int(rng.integers(len(RULE_IDS)))]
        expected = VERDICT_ORDER[int(rng.integers(len(VERDICT_ORDER)))]
        for workflow in WORKFLOW_ORDER:
            answered = VERDICT_ORDER[int(rng.integers(len(VERDICT_ORDER)))]
            decisions.append(
                Decision(
                    SOURCE_SYNTHETIC,
                    f"{SYNTHETIC_PREFIX}{number:04d}",
                    workflow,
                    rule,
                    expected,
                    answered,
                )
            )
    return tuple(decisions)


# ---------------------------------------------------------------- metrics and tables


def summarise(
    decisions: Iterable[Decision], sources: Sequence[str] = SOURCES
) -> tuple[WorkflowSummary, ...]:
    """Return one summary per source and workflow, in table order.

    Every workflow of every listed source gets a row, even with no decision (its rates are then
    ``None``), so "zero cases" is visible instead of silently missing.

    Args:
        decisions: The scored decisions.
        sources: The sources to report.

    Returns:
        The summaries, source by source, workflow by workflow.
    """
    items = tuple(decisions)
    return tuple(
        WorkflowSummary(
            source,
            workflow,
            VerdictCounts.from_pairs(
                (d.expected, d.answered)
                for d in items
                if d.source == source and d.workflow == workflow
            ),
        )
        for source in sources
        for workflow in WORKFLOW_ORDER
    )


def _format_rate(value: float | None) -> str:
    """Four decimals, or ``n/a`` for an undefined rate."""
    return "n/a" if value is None else f"{value:.4f}"


def summary_rows(summaries: Iterable[WorkflowSummary], skipped: int) -> tuple[tuple[str, ...], ...]:
    """Return the ``summary.csv`` rows (without the header).

    Args:
        summaries: From :func:`summarise`.
        skipped: Cases skipped because their expected verdict is not confirmed.

    Returns:
        One row per summary, in :data:`SUMMARY_HEADER` order.
    """
    rows: list[tuple[str, ...]] = []
    for summary in summaries:
        table = summary.table
        rows.append(
            (
                DRY_RUN_LABEL,
                summary.source,
                summary.workflow.value,
                str(table.total),
                str(table.correct),
                _format_rate(accuracy(table)),
                str(table.expected_in(frozenset({Verdict.FAIL, Verdict.UNKNOWN}))),
                str(false_pass_count(table)),
                _format_rate(false_pass_rate(table)),
                str(table.expected_in(frozenset({Verdict.PASS, Verdict.FAIL}))),
                str(unnecessary_unknown_count(table)),
                _format_rate(unnecessary_unknown_rate(table)),
                str(skipped if summary.source == SOURCE_SAVED else 0),
            )
        )
    return tuple(rows)


def confusion_rows(decisions: Iterable[Decision]) -> tuple[tuple[str, ...], ...]:
    """Return the ``confusion.csv`` rows: per source, workflow and target rule, three rows.

    Args:
        decisions: The scored decisions.

    Returns:
        Rows in :data:`CONFUSION_HEADER` order; a (source, workflow, rule) with no decision has no
        rows.
    """
    items = tuple(decisions)
    rows: list[tuple[str, ...]] = []
    for source in SOURCES:
        for workflow in WORKFLOW_ORDER:
            for rule in RULE_IDS:
                chosen = [
                    (d.expected, d.answered)
                    for d in items
                    if d.source == source and d.workflow == workflow and d.rule == rule
                ]
                if not chosen:
                    continue
                table = VerdictCounts.from_pairs(chosen)
                rows.extend(
                    (
                        DRY_RUN_LABEL,
                        source,
                        workflow.value,
                        rule.value,
                        expected.value,
                        *(str(table.count(expected, answered)) for answered in VERDICT_ORDER),
                    )
                    for expected in VERDICT_ORDER
                )
    return tuple(rows)


def render_markdown(
    summaries: Sequence[WorkflowSummary],
    decisions: Sequence[Decision],
    loaded: LoadedCases,
    synthetic_cases: int,
    seed: int,
) -> str:
    """Return ``summary.md``: the dry-run label, the counts, the summary and confusion tables.

    Args:
        summaries: From :func:`summarise`.
        decisions: Every scored decision.
        loaded: From :func:`load_decisions` (for the scored and skipped ids).
        synthetic_cases: How many synthetic cases were drawn.
        seed: The synthetic seed.

    Returns:
        The Markdown text, ending with one newline.
    """
    skipped = ", ".join(loaded.skipped) or "none"
    lines = [
        f"# {DRY_RUN_LABEL.capitalize()}",
        "",
        "Written by `python -m ml.run_eval --dry-run` (Phase 3 task 4). These numbers only check "
        "the evaluation code on saved demo results and on synthetic decisions. They are **not "
        "evaluation results** and must not be quoted as ChangeTwin's performance.",
        "",
        f"- Saved cases scored (expected verdict confirmed): {len(loaded.scored)}",
        f"- Saved cases skipped (`expected_confirmed_by: null`): {len(loaded.skipped)} ({skipped})",
        f"- Synthetic cases (`SYN-*`, random, seed {seed}): {synthetic_cases}",
        "- Only the target rule of each case is scored (ADR 0008).",
        "",
        "## Summary per workflow",
        "",
        "| Source | Workflow | Scored | Correct | Accuracy | False PASS | False PASS rate "
        "| Unnecessary UNKNOWN | Unnecessary UNKNOWN rate |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in summary_rows(summaries, len(loaded.skipped)):
        (_, source, workflow, scored, correct, acc, _, fp, fp_rate, _, uu, uu_rate, _) = row
        lines.append(
            f"| {source} | {workflow} | {scored} | {correct} | {acc} | {fp} | {fp_rate} "
            f"| {uu} | {uu_rate} |"
        )
    lines += ["", "## Confusion table per target rule", ""]
    rows = confusion_rows(decisions)
    if not rows:
        lines.append("No decisions were scored.")
    header = "| Expected \\ answered | " + " | ".join(v.value for v in VERDICT_ORDER) + " |"
    for start in range(0, len(rows), len(VERDICT_ORDER)):
        block = rows[start : start + len(VERDICT_ORDER)]
        _, source, workflow, rule, *_ = block[0]
        lines += [f"### {source} · {workflow} · {rule}", "", header, "|---|---|---|---|"]
        lines += [f"| {row[4]} | " + " | ".join(row[5:]) + " |" for row in block]
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------------------------------------------------------------- output


def check_output_dir(out: Path | None, *, allow_repo: bool) -> Path | None:
    """Check where the tables may go, without creating anything.

    Args:
        out: The folder asked for, or ``None`` for a fresh temporary folder.
        allow_repo: Whether a folder inside the repository is accepted.

    Returns:
        The absolute folder to create (it may already exist, empty), or ``None`` for a fresh
        temporary folder.

    Raises:
        UnsafePathError: If the folder is inside the repository without ``allow_repo``, uses
            ``..``, is a symlink, is a file or a non-empty folder, or its parent does not exist.
    """
    if out is None:
        target = Path(tempfile.gettempdir()).resolve()
        if target.is_relative_to(REPO_ROOT) and not allow_repo:
            msg = "the temporary folder is inside the repository; give --out or --allow-repo-output"
            raise UnsafePathError(msg)
        return None
    if ".." in out.parts:
        msg = f"output folder '{out.as_posix()}' must not use '..'"
        raise UnsafePathError(msg)
    absolute = Path(os.path.abspath(out))
    if absolute.is_symlink():
        msg = f"output folder '{out.as_posix()}' is a symlink; symlinks are refused"
        raise UnsafePathError(msg)
    if absolute.exists() and (not absolute.is_dir() or any(absolute.iterdir())):
        msg = f"output folder '{out.as_posix()}' must be new or empty"
        raise UnsafePathError(msg)
    if not absolute.parent.is_dir():
        msg = f"the parent of output folder '{out.as_posix()}' does not exist"
        raise UnsafePathError(msg)
    if absolute.resolve().is_relative_to(REPO_ROOT) and not allow_repo:
        msg = "output folder is inside the repository; pass --allow-repo-output to allow it"
        raise UnsafePathError(msg)
    return absolute


def _csv_text(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Return CSV text with LF line ends."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def write_outputs(target: Path | None, texts: dict[str, str]) -> Path:
    """Create the output folder and write each file once (never overwriting).

    Args:
        target: From :func:`check_output_dir`; ``None`` makes a fresh temporary folder.
        texts: File name (one of :data:`OUTPUT_FILES`) -> text.

    Returns:
        The folder written to.

    Raises:
        OSError: If the folder or a file cannot be created (an existing file is never replaced).
    """
    if target is None:
        folder = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))
    else:
        target.mkdir(exist_ok=True)
        folder = target
    for name, text in texts.items():
        with (folder / name).open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    return folder


# ---------------------------------------------------------------- command line


def _build_parser() -> argparse.ArgumentParser:
    """The ``python -m ml.run_eval`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m ml.run_eval",
        description=(
            "Evaluation dry run (Phase 3): score saved results against confirmed expected "
            "verdicts per workflow. Exit codes: 0 written, 1 bad input, 2 usage or output refused."
        ),
    )
    parser.add_argument("case_dirs", nargs="*", type=Path, help="case folders with a case.yaml")
    parser.add_argument(
        "--results", type=Path, help="folder holding <case folder name>/<workflow>.json"
    )
    parser.add_argument(
        "--golden",
        action="store_true",
        help="the result files are golden files (no volatile fields)",
    )
    parser.add_argument("--synthetic", type=int, default=0, help="synthetic cases to add (SYN-*)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="seed for synthetic cases")
    parser.add_argument("--out", type=Path, help="output folder (default: a fresh temporary one)")
    parser.add_argument(
        "--allow-repo-output",
        action="store_true",
        help="accept an output folder inside the repository",
    )
    parser.add_argument("--dry-run", action="store_true", help="required in Phase 3")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Command line: ``python -m ml.run_eval --dry-run [case folders] --results DIR [...]``.

    Args:
        argv: Arguments without the program name (default: ``sys.argv[1:]``).

    Returns:
        :data:`EXIT_OK`, :data:`EXIT_DATA_ERROR` or :data:`EXIT_USAGE` (see the module docstring).
    """
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_OK if exc.code == 0 else EXIT_USAGE
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not args.dry_run:
        LOGGER.error("only --dry-run exists in Phase 3; the real evaluation arrives in Phase 4")
        return EXIT_USAGE
    try:
        target = check_output_dir(args.out, allow_repo=args.allow_repo_output)
    except UnsafePathError as exc:
        LOGGER.error("output refused: %s", exc)
        return EXIT_USAGE
    try:
        loaded = load_decisions(args.case_dirs, args.results, golden=args.golden)
        synthetic = synthetic_decisions(args.seed, args.synthetic)
    except ChangeTwinError as exc:
        LOGGER.error("%s", exc)
        return EXIT_DATA_ERROR
    decisions = loaded.decisions + synthetic
    summaries = summarise(decisions)
    texts = {
        SUMMARY_CSV: _csv_text(SUMMARY_HEADER, summary_rows(summaries, len(loaded.skipped))),
        CONFUSION_CSV: _csv_text(CONFUSION_HEADER, confusion_rows(decisions)),
        SUMMARY_MD: render_markdown(summaries, decisions, loaded, args.synthetic, args.seed),
    }
    try:
        folder = write_outputs(target, texts)
    except OSError as exc:
        LOGGER.error("cannot write the tables: %s", exc.strerror or type(exc).__name__)
        return EXIT_DATA_ERROR
    if not loaded.scored and not synthetic:
        LOGGER.warning("no decision was scored (zero cases, or every case skipped)")
    LOGGER.info(
        "%s: %d saved cases scored, %d skipped, %d synthetic; tables in %s",
        "DRY RUN, NOT EVALUATION RESULTS",
        len(loaded.scored),
        len(loaded.skipped),
        args.synthetic,
        folder,
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
