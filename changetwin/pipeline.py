"""The pipeline (module M3): one case folder in, one validated ``result.json`` per workflow out.

:func:`run_case` runs a case end to end, in this order (PROJECT_SPEC section 6, ADRs 0006 to
0008, 0012 and 0013):

1. **Inputs** (:func:`load_case_folder`): both inventories and the rules through M1
   (``inventory.load_case_inputs``: the folder must lie inside its base folder, no ``..``, no
   symlinks; YAML only through ``yaml.safe_load``), the optional ``case.yaml``, both snapshot
   folders checked as the Batfish client checks them, and the change type from the block diff
   (``change_type.classify_snapshots``). An out-of-scope change raises
   :class:`~changetwin.errors.OutOfScopeChangeError` before Batfish is asked anything.
2. **Facts** from a :class:`FactsSource`: :class:`BatfishSource` asks a running Batfish (M2,
   ``BatfishClient.open_case``) and keeps the network open for the follow-up questions;
   :class:`EvidenceSource` reads the raw answers that ``tools/evidence.py`` saved, after checking
   that the evidence was collected from exactly the files in the case folder. The files given to
   Batfish are never masked (threat model C35) and never copied or changed: the input folder is
   only read, so it is byte-identical after a run (tested).
3. **Gate and verdicts**: the coverage gate C1 to C4 on both snapshots (``gate.evaluate_gate``)
   and the verdict of every requested workflow (``verdict.decide``).
4. **Explanations**, ``changetwin`` only, each one switchable (:class:`Features`): the root cause of
   every FAIL with its fix checked on a patched copy when Batfish is live (``root_cause``), the
   unintended impact, the rollback check, the dependency coverage and the advisory ACL lint (M1,
   ``acl_lint``), confirmed by ``filterLineReachability`` when Batfish is live. None of them can
   change a verdict: the verdicts are decided before any of them is built (tested by running
   every demo case with all of them on and all of them off).
5. **Results**: one :class:`~changetwin.schema.Result` per workflow, validated by the result
   models and the cross-file checks; :func:`write_results` writes them to
   ``<out>/<workflow>/result.json`` outside the case folder.

**From saved evidence** two answers are missing, and the result says so instead of guessing:
``testFilters`` (a FAIL decided by an ACL then gets a root cause whose ``not_found_reason`` says
the line was not looked up, and no fix) and the zone-bounded impact query (``unintended_impact``
has status ``error`` with the reason). The fix is ``not_verified`` ("verification was not run")
and lint findings keep ``batfish_confirmed`` ``None``.

**When a root cause cannot be built** (issue #94): if ``build_root_cause`` raises
:class:`~changetwin.errors.RootCauseError` (a Batfish value or a config line that does not fit the
result format), the verdict stays exactly as decided, the run goes on, and the root cause keeps the
failing flow and its paths with no line, no fix and a ``not_found_reason`` that starts with
:data:`ROOT_CAUSE_NOT_BUILT` and gives the reason (logged at WARNING). Every other error still
stops the run. A ``RootCauseError`` from choosing the failing flow or building its paths still
stops the run: the result format has no root cause without a flow yet (issue #107).

Example:
    >>> import datetime as dt
    >>> from pathlib import Path
    >>> case = load_case_folder(Path("cases/demo/case1"), base=Path("cases"))
    >>> stamp = RunStamp("0000000", dt.datetime(2026, 12, 10, tzinfo=dt.UTC))
    >>> run = run_case(case, EvidenceSource(Path("evidence/demo/case1")), stamp)
    >>> verdict_letters(run.verdicts[Workflow.CHANGETWIN])
    'UPUUUU'
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import tempfile
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass, fields
from pathlib import Path, PurePosixPath
from typing import Final, Protocol

from pydantic import ValidationError

from changetwin.acl_lint import (
    UnreachableLine,
    confirm_with_batfish,
    lint_change,
    parse_unreachable_rows,
    watched_acls,
)
from changetwin.batfish_client import (
    CaseFacts,
    CaseInput,
    FilterMatch,
    check_snapshot_dir,
    load_evidence_facts,
    rule_packets,
    zone_packets,
    zones_touched,
)
from changetwin.batfish_client import Flow as BatfishFlow
from changetwin.change_type import classify_snapshots
from changetwin.dependency import DependencySet, dependency_sets
from changetwin.errors import PipelineError, RootCauseError
from changetwin.gate import SNAPSHOT_ORDER, GateResult, SnapshotView, evaluate_gate, reason_text
from changetwin.inventory import CaseInputs, load_case_inputs, read_configs, resolve_inside
from changetwin.ios_blocks import ParsedConfig, read_snapshot
from changetwin.root_cause import (
    FixVerifier,
    FlowPair,
    Judge,
    build_root_cause,
    failing_flow,
    impact_report,
    impact_unavailable,
    schema_flow,
    trace_path,
)
from changetwin.schema import (
    RULE_IDS,
    BatfishFacts,
    CaseSpec,
    ChangeType,
    Disposition,
    ImpactStatus,
    LintCode,
    LintFinding,
    Result,
    RootCause,
    Rule,
    RuleId,
    RuleResult,
    Snapshot,
    ToolVersions,
    UnintendedImpact,
    Verdict,
    Workflow,
    check_result_against_case,
    check_result_against_rules,
    check_result_complete,
    is_valid_identifier,
    load_case,
)
from changetwin.verdict import RuleVerdict, decide, rollback_check

__all__ = [
    "CASE_FILE",
    "OFFLINE_FILTERS_REASON",
    "OFFLINE_IMPACT_REASON",
    "RESULT_FILE",
    "ROOT_CAUSE_NOT_BUILT",
    "WORKFLOWS",
    "BatfishSource",
    "CaseAnalysis",
    "CaseFolder",
    "CaseRun",
    "EvidenceSource",
    "FactsSource",
    "Features",
    "LiveClient",
    "LiveQuestions",
    "RunStamp",
    "SavedAnalysis",
    "SnapshotInputs",
    "batfish_facts",
    "case_request",
    "check_evidence_inputs",
    "gate_results",
    "image_digest",
    "load_case_folder",
    "read_snapshot_inputs",
    "result_bytes",
    "run_case",
    "verdict_letters",
    "write_results",
]

LOGGER = logging.getLogger(__name__)

WORKFLOWS: Final = (Workflow.BATFISH_ONLY, Workflow.ANY_WARNING, Workflow.CHANGETWIN)
"""Every workflow, in the order results are written and reported."""

CASE_FILE: Final = "case.yaml"
"""The optional case file of a dataset case (an upload has none)."""

RESULT_FILE: Final = "result.json"
"""The file name of each workflow's result."""

EVIDENCE_CASE_FILES: Final = ("case.yaml", "rules.yaml", "inventory_old.json", "inventory_new.json")
"""The case-level files ``tools/evidence.py`` hashes into a manifest when they exist."""

MAX_MANIFEST_BYTES: Final = 1024 * 1024
"""Largest evidence manifest read."""

MAX_LISTED_PROBLEMS: Final = 5
"""Most evidence mismatches named in one message; the rest are counted."""

OFFLINE_FILTERS_REASON: Final = (
    "the responsible line was not looked up: this run read saved evidence, which holds no "
    "testFilters answers; run the case with Batfish to find it"
)
"""Root-cause reason for a FAIL decided by an ACL when the run reads saved evidence."""

OFFLINE_IMPACT_REASON: Final = (
    "the impact query was not asked: this run read saved evidence, which holds no zone-bounded "
    "differentialReachability answers"
)
"""Impact reason when the run reads saved evidence (ADR 0007)."""

ROOT_CAUSE_NOT_BUILT: Final = "the root cause was not built"
"""Start of ``not_found_reason`` when ``build_root_cause`` raised ``RootCauseError`` (issue #94)."""

SHADOW_CODES: Final = frozenset({LintCode.SHADOWED_LINE, LintCode.SHADOWING_LINE})
"""The lint codes ``filterLineReachability`` can confirm (experiment 10)."""

_IMAGE_PREFIX: Final = "batfish/allinone@"


# ---------------------------------------------------------------- options and inputs


@dataclass(frozen=True)
class Features:
    """Which explanations the ``changetwin`` results carry. None of them changes a verdict.

    Attributes:
        root_cause: The root cause of every FAIL (ADRs 0006, 0012). A ``changetwin`` FAIL needs
            one, so switching it off makes a case with a FAIL raise :class:`PipelineError`.
        impact: The unintended-impact section (ADR 0007); off also skips the impact query.
        rollback: The rollback check (ADR 0013 item 4).
        coverage: ``dependency_coverage`` on every rule (ADR 0013 item 8).
        lint: The advisory ACL lint (ADR 0013 item 9).
    """

    root_cause: bool = True
    impact: bool = True
    rollback: bool = True
    coverage: bool = True
    lint: bool = True

    @classmethod
    def none(cls) -> Features:
        """Return the options with every explanation switched off.

        Returns:
            All five off.
        """
        return cls(**{item.name: False for item in fields(cls)})

    @property
    def complete(self) -> bool:
        """Whether every explanation is on (then the result must have every Phase 2 section)."""
        return all(getattr(self, item.name) for item in fields(self))


@dataclass(frozen=True)
class CaseFolder:
    """A validated case folder.

    Attributes:
        folder: The resolved case folder.
        base: The folder it lies inside (the bound of every path check).
        inputs: Both inventories and the rules (M1).
        case_id: ``case.yaml``'s id, or the folder name for an upload.
        change_type: ``ACL``, ``ROUTE`` or ``MIXED``, from the block diff.
        spec: The validated ``case.yaml``, or ``None``.
    """

    folder: Path
    base: Path
    inputs: CaseInputs
    case_id: str
    change_type: ChangeType
    spec: CaseSpec | None

    def snapshot_dir(self, snapshot: Snapshot) -> Path:
        """Return the folder of one snapshot (the one holding ``configs/``).

        Args:
            snapshot: ``old`` or ``new``.

        Returns:
            The folder.
        """
        return self.folder / snapshot.value


def load_case_folder(folder: Path, *, base: Path) -> CaseFolder:
    """Validate a case folder at the input boundary.

    Args:
        folder: The case folder, for example ``cases/demo/case1``.
        base: The folder it must lie inside, for example ``cases``.

    Returns:
        The validated case.

    Raises:
        UnsafePathError: If the folder or a file in it leaves ``base``, uses ``..`` or is a
            symlink.
        SchemaError: If an input file is missing or invalid.
        BatfishInputError: If a snapshot folder is not a real folder of regular config files.
        OutOfScopeChangeError: If the change touches anything ChangeTwin cannot check.
        PipelineError: If an upload's folder name is not a valid id, or ``case.yaml`` names
            another change type than the diff gives.
    """
    inputs = load_case_inputs(folder, base=base)
    root = inputs.folder
    for snapshot in SNAPSHOT_ORDER:
        check_snapshot_dir(root / snapshot.value)
    case_path = resolve_inside(root, CASE_FILE)
    spec = load_case(case_path) if case_path.exists() else None
    if spec is None and not is_valid_identifier(root.name):
        msg = (
            f"the case folder name {root.name[:64]!r} is not a valid case id (1 to 64 letters, "
            "digits, '_' or '-', starting with a letter or digit)"
        )
        raise PipelineError(msg)
    classified = classify_snapshots(root / Snapshot.OLD.value, root / Snapshot.NEW.value)
    if spec is not None and spec.change_type != classified.change_type:
        msg = (
            f"case.yaml says change_type {spec.change_type}, but the diff of old and new is "
            f"{classified.change_type}"
        )
        raise PipelineError(msg)
    LOGGER.info("case %s: change type %s", root.name, classified.change_type)
    return CaseFolder(
        folder=root,
        base=base,
        inputs=inputs,
        case_id=str(spec.id) if spec is not None else root.name,
        change_type=classified.change_type,
        spec=spec,
    )


def case_request(case: CaseFolder, *, impact: bool) -> CaseInput:
    """Build what the Batfish client is asked about a case.

    Args:
        case: The validated case.
        impact: Whether to ask the zone-bounded impact query (ADR 0007).

    Returns:
        The snapshot folders, each snapshot's rule packets and, if asked, the impact packets.
    """
    rules = case.inputs.rules
    return CaseInput(
        old_dir=case.snapshot_dir(Snapshot.OLD),
        new_dir=case.snapshot_dir(Snapshot.NEW),
        old_packets=rule_packets(rules, case.inputs.inventory_old),
        new_packets=rule_packets(rules, case.inputs.inventory_new),
        impact_packets=zone_packets(case.inputs.inventory_new) if impact else None,
    )


# ---------------------------------------------------------------- fact sources


class CaseAnalysis(Protocol):
    """The Batfish side of one case run: the facts and the follow-up questions."""

    @property
    def facts(self) -> CaseFacts:
        """The facts of both snapshots."""
        ...  # pragma: no cover - protocol

    @property
    def image(self) -> str:
        """The Batfish image digest, ``sha256:`` plus 64 hex digits."""
        ...  # pragma: no cover - protocol

    @property
    def judge(self) -> Judge | None:
        """Runs a patched new snapshot through Batfish and the gate, or ``None`` offline."""
        ...  # pragma: no cover - protocol

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: BatfishFlow, start: str | None, /
    ) -> FilterMatch | None:
        """Ask ``testFilters`` (the root cause's ``FilterLookup``)."""
        ...  # pragma: no cover - protocol

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...] | None:
        """Ask ``filterLineReachability`` for one node, or return ``None`` when not available."""
        ...  # pragma: no cover - protocol


class FactsSource(Protocol):
    """Where a case's Batfish facts come from: a live service or saved evidence."""

    def open(self, case: CaseFolder, request: CaseInput) -> AbstractContextManager[CaseAnalysis]:
        """Open the Batfish side of one case run; it is closed when the block ends."""
        ...  # pragma: no cover - protocol


@dataclass(frozen=True)
class SavedAnalysis:
    """The Batfish side of a run that reads saved evidence: facts only, no follow-up question.

    Attributes:
        facts: The parsed saved answers.
        image: The Batfish image digest recorded in the evidence manifest.
        judge: Always ``None``: a fix cannot be checked without Batfish.
    """

    facts: CaseFacts
    image: str
    judge: Judge | None = None

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: BatfishFlow, start: str | None, /
    ) -> FilterMatch | None:
        """Refuse: saved evidence holds no ``testFilters`` answers.

        Args:
            snapshot: Unused.
            node: Unused.
            filter_name: Unused.
            flow: Unused.
            start: Unused.

        Raises:
            PipelineError: Always, with :data:`OFFLINE_FILTERS_REASON`.
        """
        del snapshot, node, filter_name, flow, start
        raise PipelineError(OFFLINE_FILTERS_REASON)

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...] | None:
        """Return ``None``: saved evidence holds no ``filterLineReachability`` answers.

        Args:
            snapshot: Unused.
            node: Unused.

        Returns:
            ``None``.
        """
        del snapshot, node
        return None


def image_digest(image: str) -> str:
    """Return the digest of a pinned Batfish image reference.

    Args:
        image: ``batfish/allinone@sha256:<64 hex digits>``.

    Returns:
        ``sha256:<64 hex digits>``.

    Raises:
        PipelineError: If the reference is not a ``batfish/allinone`` image pinned by digest.
    """
    digest = image.removeprefix(_IMAGE_PREFIX)
    hex_part = digest.removeprefix("sha256:")
    if (
        not image.startswith(_IMAGE_PREFIX)
        or not digest.startswith("sha256:")
        or len(hex_part) != 64  # noqa: PLR2004 (SHA-256 hex length)
        or any(char not in "0123456789abcdef" for char in hex_part)
    ):
        msg = f"the Batfish image {image[:120]!r} is not batfish/allinone pinned by sha256 digest"
        raise PipelineError(msg)
    return digest


def _read_manifest(folder: Path) -> Mapping[str, object]:
    """Read an evidence folder's ``manifest.json`` (a small JSON object)."""
    path = folder / "manifest.json"
    if path.is_symlink() or not path.is_file():
        msg = f"the evidence folder {folder.name!r} has no manifest.json"
        raise PipelineError(msg)
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        msg = f"the manifest of evidence folder {folder.name!r} is larger than 1 MiB"
        raise PipelineError(msg)
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = f"the manifest of evidence folder {folder.name!r} is not JSON: {exc}"
        raise PipelineError(msg) from exc
    if not isinstance(data, dict):
        msg = f"the manifest of evidence folder {folder.name!r} is not a JSON object"
        raise PipelineError(msg)
    return data


def _text_field(data: Mapping[str, object], key: str, where: str) -> str:
    """Return a text value of a manifest object, or raise PipelineError."""
    value = data.get(key)
    if not isinstance(value, str):
        msg = f"manifest.json: {where}{key} is missing or not text"
        raise PipelineError(msg)
    return value


def _manifest_entries(manifest: Mapping[str, object]) -> dict[PurePosixPath, str]:
    """Return the manifest's input files (repository-relative path -> SHA-256)."""
    entries = manifest.get("inputs")
    if not isinstance(entries, list):
        msg = "manifest.json: inputs is missing or not a list"
        raise PipelineError(msg)
    found: dict[PurePosixPath, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            msg = "manifest.json: an inputs entry is not an object"
            raise PipelineError(msg)
        found[PurePosixPath(_text_field(entry, "path", "inputs."))] = _text_field(
            entry, "sha256", "inputs."
        )
    return found


def _case_files(case: CaseFolder) -> set[PurePosixPath]:
    """The case-folder files ``tools/evidence.py`` hashes: case files and every config file."""
    found = {PurePosixPath(name) for name in EVIDENCE_CASE_FILES if (case.folder / name).is_file()}
    for snapshot in SNAPSHOT_ORDER:
        configs = case.snapshot_dir(snapshot) / "configs"
        found.update(
            PurePosixPath(snapshot.value, "configs", path.name)
            for path in configs.iterdir()
            if path.is_file()
        )
    return found


def check_evidence_inputs(manifest: Mapping[str, object], case: CaseFolder) -> None:
    """Check that saved evidence was collected from exactly the files in the case folder.

    The manifest of ``tools/evidence.py`` lists every input file with its SHA-256, relative to the
    repository; the case folder is the parent of its ``batfish_snapshots.old`` folder. Each listed
    file must exist in the case folder with the same hash, and every case file and config file in
    the folder must be listed, so the facts and the configs the gate reads belong together.

    Args:
        manifest: The parsed ``manifest.json``.
        case: The validated case.

    Raises:
        PipelineError: On any difference (each one is named, at most five).
    """
    snapshots = manifest.get("batfish_snapshots")
    if not isinstance(snapshots, dict):
        msg = "manifest.json: batfish_snapshots is missing or not an object"
        raise PipelineError(msg)
    old = PurePosixPath(_text_field(snapshots, "old", "batfish_snapshots."))
    new = PurePosixPath(_text_field(snapshots, "new", "batfish_snapshots."))
    prefix = old.parent
    if new.parent != prefix or (old.name, new.name) != ("old", "new"):
        msg = "manifest.json: batfish_snapshots must be <case>/old and <case>/new"
        raise PipelineError(msg)
    listed: dict[PurePosixPath, str] = {}
    for path, sha in _manifest_entries(manifest).items():
        if not path.is_relative_to(prefix):
            msg = f"manifest.json: input {str(path)[:120]!r} is outside the case folder"
            raise PipelineError(msg)
        listed[path.relative_to(prefix)] = sha
    problems: list[str] = []
    for relative, sha in sorted(listed.items()):
        target = resolve_inside(case.folder, *relative.parts)
        if not target.is_file():
            problems.append(f"{relative} is missing")
        elif hashlib.sha256(target.read_bytes()).hexdigest() != sha:
            problems.append(f"{relative} has changed")
    problems.extend(
        f"{relative} is not in the evidence manifest"
        for relative in sorted(_case_files(case) - listed.keys())
    )
    if problems:
        shown = "; ".join(problems[:MAX_LISTED_PROBLEMS])
        if len(problems) > MAX_LISTED_PROBLEMS:
            shown += f"; and {len(problems) - MAX_LISTED_PROBLEMS} more"
        msg = f"the saved evidence was not collected from this case folder: {shown}"
        raise PipelineError(msg)


@dataclass(frozen=True)
class EvidenceSource:
    """Reads a case's facts from the raw answers saved by ``tools/evidence.py`` (no Batfish).

    Attributes:
        evidence_dir: The case's evidence folder, for example ``evidence/demo/case1``.
    """

    evidence_dir: Path

    @contextmanager
    def open(self, case: CaseFolder, request: CaseInput) -> Iterator[CaseAnalysis]:
        """Check that the evidence belongs to the case and parse it.

        Args:
            case: The validated case.
            request: Unused beyond the impact choice: saved evidence holds no impact query.

        Yields:
            The saved facts (:class:`SavedAnalysis`).

        Raises:
            PipelineError: If the evidence does not belong to the case or its manifest is broken.
            BatfishInputError: If an answer file is missing or too large.
            BatfishAnswerError: If a saved answer does not have the measured shape.
        """
        del request
        if self.evidence_dir.is_symlink() or not self.evidence_dir.is_dir():
            msg = f"no evidence folder {self.evidence_dir.name!r}"
            raise PipelineError(msg)
        manifest = self._manifest(case)
        versions = manifest.get("versions")
        if not isinstance(versions, dict):
            msg = "manifest.json: versions is missing or not an object"
            raise PipelineError(msg)
        image = image_digest(_text_field(versions, "image", "versions."))
        yield SavedAnalysis(load_evidence_facts(self.evidence_dir), image)

    def _manifest(self, case: CaseFolder) -> Mapping[str, object]:
        """Read the manifest and check it against the case folder."""
        manifest = _read_manifest(self.evidence_dir)
        check_evidence_inputs(manifest, case)
        return manifest


class LiveQuestions(Protocol):
    """The follow-up questions of one case loaded in a live network (``LiveCase``, M2)."""

    @property
    def facts(self) -> CaseFacts:
        """The facts of both snapshots."""
        ...  # pragma: no cover - protocol

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: BatfishFlow, start: str | None, /
    ) -> FilterMatch | None:
        """Ask ``testFilters``."""
        ...  # pragma: no cover - protocol

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...]:
        """Ask ``filterLineReachability``."""
        ...  # pragma: no cover - protocol


class LiveClient(Protocol):
    """What the pipeline uses of the Batfish client (``BatfishClient``, M2)."""

    def open_case(self, case: CaseInput) -> AbstractContextManager[LiveQuestions]:
        """Load a case in a new network kept open for follow-up questions."""
        ...  # pragma: no cover - protocol

    def collect(self, case: CaseInput) -> CaseFacts:
        """Collect the facts of a case in its own network."""
        ...  # pragma: no cover - protocol


@dataclass(frozen=True)
class _LiveAnalysis:
    """The Batfish side of a live run."""

    live: LiveQuestions
    image: str
    judge: Judge | None

    @property
    def facts(self) -> CaseFacts:
        """The facts of both snapshots."""
        return self.live.facts

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: BatfishFlow, start: str | None, /
    ) -> FilterMatch | None:
        """Ask ``testFilters`` in the open network."""
        return self.live.test_filters(snapshot, node, filter_name, flow, start)

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...] | None:
        """Ask ``filterLineReachability`` in the open network."""
        return self.live.filter_lines(snapshot, node)


@dataclass(frozen=True)
class BatfishSource:
    """Asks a running Batfish service (M2) for a case's facts and follow-up questions.

    Attributes:
        client: The Batfish client (``changetwin.batfish_client.BatfishClient``).
        image: The pinned Batfish image digest the service runs, ``sha256:...``.
    """

    client: LiveClient
    image: str

    @contextmanager
    def open(self, case: CaseFolder, request: CaseInput) -> Iterator[CaseAnalysis]:
        """Load the case in a new network, kept open until the block ends.

        Args:
            case: The validated case.
            request: The folders and packets.

        Yields:
            The live facts, the follow-up questions and the fix judge.

        Raises:
            BatfishInputError: If a folder or the packets are not acceptable.
            BatfishServiceError: If Batfish cannot be reached or fails.
            BatfishAnswerError: If an answer does not have the measured shape.
        """
        with self.client.open_case(request) as live:
            yield _LiveAnalysis(live, self.image, _live_judge(self.client, case, request))


def _live_judge(client: LiveClient, case: CaseFolder, request: CaseInput) -> Judge:
    """Build the judge that checks a fix: Batfish, the gate and the changetwin verdicts."""

    def judge(patched: Path) -> tuple[RuleVerdict, ...]:
        facts = client.collect(
            CaseInput(request.old_dir, patched, request.old_packets, request.new_packets)
        )
        snapshots = {
            Snapshot.OLD: read_snapshot_inputs(
                case, Snapshot.OLD, case.snapshot_dir(Snapshot.OLD), case.base
            ),
            Snapshot.NEW: read_snapshot_inputs(case, Snapshot.NEW, patched, patched.parent),
        }
        gates = gate_results(facts, snapshots)
        return decide(Workflow.CHANGETWIN, case.inputs.rules, facts, gates)

    return judge


# ---------------------------------------------------------------- gate and verdicts


@dataclass(frozen=True)
class SnapshotInputs:
    """What M1 gives the gate about one snapshot.

    Attributes:
        parsed: The parsed configs, keyed ``configs/<file>``.
        dependencies: Each rule's dependency set in this snapshot.
    """

    parsed: Mapping[str, ParsedConfig]
    dependencies: Mapping[RuleId, DependencySet]


def read_snapshot_inputs(
    case: CaseFolder, snapshot: Snapshot, folder: Path, base: Path
) -> SnapshotInputs:
    """Read one snapshot's configs and build its dependency sets (M1).

    Args:
        case: The validated case.
        snapshot: Which snapshot the folder is (gives the inventory).
        folder: The snapshot folder (the case's, or a patched copy's).
        base: The folder ``folder`` must lie inside.

    Returns:
        The parsed configs and the dependency sets.

    Raises:
        UnsafePathError: If a path leaves ``base`` or a config file is a symlink.
        ConfigTextError: If a config cannot be split into lines and blocks.
        DependencyError: If a rule and the inventory do not agree.
    """
    texts = read_configs(folder, base=base).texts
    return SnapshotInputs(
        parsed=read_snapshot(folder),
        dependencies=dependency_sets(case.inputs.inventory(snapshot), case.inputs.rules, texts),
    )


def gate_results(
    facts: CaseFacts, snapshots: Mapping[Snapshot, SnapshotInputs]
) -> Mapping[RuleId, GateResult]:
    """Run the coverage gate C1 to C4 for every rule on both snapshots.

    Args:
        facts: The Batfish facts.
        snapshots: Each snapshot's M1 inputs.

    Returns:
        Rule id -> gate result.

    Raises:
        GateError: If the gate cannot judge a rule.
    """
    views = [
        SnapshotView(
            name,
            facts.snapshot(name.value),
            snapshots[name].parsed,
            snapshots[name].dependencies,
        )
        for name in SNAPSHOT_ORDER
    ]
    return evaluate_gate(RULE_IDS, views)


def _check_rules_present(facts: CaseFacts) -> None:
    """Fail closed when the facts do not cover every rule (R1 to R6) in both snapshots."""
    try:
        for rule in RULE_IDS:
            facts.old.rule(rule)
            facts.new.rule(rule)
            facts.rule_differential(rule)
    except KeyError as exc:
        msg = f"the Batfish facts have no answers for rule {exc.args[0]}"
        raise PipelineError(msg) from exc


def verdict_letters(verdicts: Sequence[RuleVerdict]) -> str:
    """Return the verdicts as letters, R1 first: ``P`` PASS, ``F`` FAIL, ``U`` UNKNOWN.

    Args:
        verdicts: The verdicts of one workflow.

    Returns:
        For example ``UPUUUU``.
    """
    return "".join(verdict.verdict.value[0] for verdict in verdicts)


# ---------------------------------------------------------------- result building


def _disposition(value: str, where: str) -> Disposition:
    """Convert a Batfish disposition to the format's enum, or raise PipelineError."""
    try:
        return Disposition(value)
    except ValueError as exc:
        msg = f"{where}: Batfish disposition {value[:60]!r} is not in the result format"
        raise PipelineError(msg) from exc


def batfish_facts(
    rule: RuleId, verdict: RuleVerdict, facts: CaseFacts, case: CaseFolder
) -> BatfishFacts:
    """Build a rule's ``batfish`` section of ``result.json``.

    ``dispositions`` are every trace disposition of the rule in both snapshots; ``diff_flows``
    and ``diff_zones`` come from its ``differentialReachability`` (zones of both inventories, as
    in ``tools/evidence.py``); ``trace_hops`` is the largest ``len(trace.hops)`` over every
    new-snapshot trace, 0 for none (``docs/batfish_notes.md``, issue #6).

    Args:
        rule: The rule id.
        verdict: The rule's verdict (its ``old_ok`` and ``new_ok``).
        facts: The Batfish facts.
        case: The validated case (for the inventories).

    Returns:
        The validated section.

    Raises:
        PipelineError: If a disposition is not in the result format.
    """
    seen = {*facts.old.rule(rule).dispositions, *facts.new.rule(rule).dispositions}
    differential = facts.rule_differential(rule)
    inventories = (case.inputs.inventory_old, case.inputs.inventory_new)
    return BatfishFacts(
        old_ok=verdict.traffic.old_ok,
        new_ok=verdict.traffic.new_ok,
        dispositions=tuple(sorted(_disposition(value, f"rule {rule}") for value in seen)),
        diff_flows=differential.changed_flows,
        diff_zones=len(zones_touched(differential, inventories)),
        trace_hops=max((len(trace.hops) for trace in facts.new.rule(rule).traces), default=0),
    )


def _unexplained(verdict: RuleVerdict, pair: FlowPair, reason: str) -> RootCause:
    """A root cause with the failing flow and paths but no line, saying why.

    Raises:
        RootCauseError: If the flow or a path does not fit the result format.
    """
    rule = verdict.rule
    return RootCause(
        flow=schema_flow(pair.flow),
        old_path=trace_path(pair.old),
        new_path=trace_path(pair.new),
        old_disposition=_disposition(pair.old.disposition, f"rule {rule}"),
        new_disposition=_disposition(pair.new.disposition, f"rule {rule}"),
        responsible=None,
        not_found_reason=reason_text(reason),
        fix=None,
    )


@dataclass(frozen=True)
class _Context:
    """Everything one run's result builders read."""

    case: CaseFolder
    facts: CaseFacts
    analysis: CaseAnalysis
    snapshots: Mapping[Snapshot, SnapshotInputs]
    gates: Mapping[RuleId, GateResult]
    features: Features
    work: Callable[[], Path]


def _root_cause(
    context: _Context, verdict: RuleVerdict, new: Mapping[RuleId, Verdict]
) -> RootCause:
    """Build the root cause of one changetwin FAIL, checking its fix when Batfish is live.

    The verdict is already decided and is never changed here. A ``PipelineError`` from the
    offline ``testFilters`` stand-in and a ``RootCauseError`` from ``build_root_cause`` give a root
    cause without a line that says why (issue #94); any other error is raised.

    Raises:
        RootCauseError: If no failing flow can be chosen or its paths do not fit the format.
    """
    rule = verdict.rule
    facts = context.facts
    pair = failing_flow(
        verdict.traffic.expect,
        facts.old.rule(rule),
        facts.new.rule(rule),
        facts.rule_differential(rule),
    )
    judge = context.analysis.judge
    verifier = None
    if judge is not None:
        verifier = FixVerifier(
            new_dir=context.case.snapshot_dir(Snapshot.NEW),
            work_dir=context.work(),
            judge=judge,
            new_verdicts=new,
            case_id=context.case.case_id,
        )
    configs = (context.snapshots[Snapshot.OLD].parsed, context.snapshots[Snapshot.NEW].parsed)
    try:
        return build_root_cause(verdict, pair, configs, context.analysis.test_filters, verifier)
    except PipelineError as exc:
        LOGGER.info("rule %s: %s", rule, exc)
        return _unexplained(verdict, pair, str(exc))
    except RootCauseError as exc:
        LOGGER.warning(
            "case %s rule %s: %s; the verdict %s stays: %s",
            context.case.case_id,
            rule,
            ROOT_CAUSE_NOT_BUILT,
            verdict.verdict,
            exc,
        )
        return _unexplained(verdict, pair, f"{ROOT_CAUSE_NOT_BUILT}: {exc}")


def _rule_entry(
    context: _Context,
    rule: Rule,
    verdict: RuleVerdict,
    new: Mapping[RuleId, Verdict],
) -> RuleResult:
    """Build one ``rules[*]`` entry."""
    changetwin = verdict.workflow == Workflow.CHANGETWIN
    root_cause = None
    if changetwin and verdict.verdict == Verdict.FAIL:
        if not context.features.root_cause:
            msg = (
                f"rule {rule.id} is a changetwin FAIL, and a FAIL needs its root cause "
                "(ADR 0012); root cause cannot be switched off for this case"
            )
            raise PipelineError(msg)
        root_cause = _root_cause(context, verdict, new)
    coverage = verdict.dependency_coverage if changetwin and context.features.coverage else None
    return RuleResult(
        rule=rule.id,
        name=rule.name,
        expect=rule.expect,
        rule_priority=rule.priority,
        protected=rule.protected,
        verdict=verdict.verdict,
        reason=verdict.reason,
        checks=verdict.checks,
        missing_devices=verdict.missing_devices,
        missing_links=verdict.missing_links,
        related_warnings=verdict.related_warnings,
        unrelated_warnings=verdict.unrelated_warnings,
        batfish=batfish_facts(rule.id, verdict, context.facts, context.case),
        priority=None,
        root_cause=root_cause,
        dependency_coverage=coverage,
    )


def _gate_failure(gates: Mapping[RuleId, GateResult]) -> str | None:
    """The first failed rule's gate reason, for the impact status (ADR 0007), or ``None``."""
    for rule in RULE_IDS:
        reason = gates[rule].reason
        if reason is not None:
            return f"the gate failed for {rule}: {reason}"
    return None


def _impact(context: _Context) -> UnintendedImpact:
    """Build the unintended-impact section."""
    if context.facts.impact is None:
        return impact_unavailable(ImpactStatus.ERROR, OFFLINE_IMPACT_REASON)
    return impact_report(
        context.facts.impact,
        context.case.inputs.inventory_new,
        context.case.inputs.rules,
        _gate_failure(context.gates),
    )


def _lint(context: _Context) -> tuple[LintFinding, ...]:
    """Run the advisory ACL lint (M1) and confirm shadow findings with Batfish when live."""
    old = context.snapshots[Snapshot.OLD].parsed
    new = context.snapshots[Snapshot.NEW].parsed
    inputs = context.case.inputs
    report = lint_change(old, new, watched_acls(inputs.inventory_new, inputs.rules, new))
    devices = sorted({f.device for f in report.findings if f.code in SHADOW_CODES})
    rows: list[UnreachableLine] = []
    for device in devices:
        answer = context.analysis.filter_lines(Snapshot.NEW.value, device)
        if answer is None:
            LOGGER.info("lint: filterLineReachability is not available; findings not confirmed")
            return report.findings
        rows.extend(parse_unreachable_rows(answer))
    if devices:
        report = confirm_with_batfish(report, rows, devices)
    return report.findings


def _short(exc: ValidationError) -> str:
    """The first problems of a validation error, in one line."""
    return "; ".join(str(error["msg"]) for error in exc.errors()[:3])


def _result(
    context: _Context,
    workflow: Workflow,
    verdicts: Sequence[RuleVerdict],
    new: Mapping[RuleId, Verdict],
    stamp: RunStamp,
) -> Result:
    """Build and validate one workflow's result."""
    case = context.case
    rules = case.inputs.rules
    entries = tuple(
        _rule_entry(context, rules.by_id(verdict.rule), verdict, new) for verdict in verdicts
    )
    changetwin = workflow == Workflow.CHANGETWIN
    features = context.features
    try:
        result = Result(
            case_id=case.case_id,
            workflow=workflow,
            change_type=case.change_type,
            tool_versions=ToolVersions(
                batfish_image=context.analysis.image, pybatfish=context.facts.versions.pybatfish
            ),
            rules=entries,
            rollback=(
                rollback_check(rules, context.facts, context.gates)
                if changetwin and features.rollback
                else None
            ),
            unintended_impact=_impact(context) if changetwin and features.impact else None,
            lint=_lint(context) if changetwin and features.lint else None,
            git_commit=stamp.git_commit,
            created_at=stamp.created_at,
        )
    except ValidationError as exc:
        msg = f"the {workflow} result does not fit the result format: {_short(exc)}"
        raise PipelineError(msg) from exc
    check_result_against_rules(result, rules)
    if case.spec is not None:
        check_result_against_case(result, case.spec)
    if features.complete:
        check_result_complete(result)
    return result


# ---------------------------------------------------------------- running a case


@dataclass(frozen=True)
class RunStamp:
    """The volatile fields every result of one run carries.

    Attributes:
        git_commit: The commit of the code (7 to 40 lower-case hex digits).
        created_at: When the run happened, in UTC.
    """

    git_commit: str
    created_at: dt.datetime


@dataclass(frozen=True)
class CaseRun:
    """The outcome of one case run.

    Attributes:
        case: The validated case.
        verdicts: Each requested workflow's verdicts, R1 to R6.
        results: Each requested workflow's validated result.
    """

    case: CaseFolder
    verdicts: Mapping[Workflow, tuple[RuleVerdict, ...]]
    results: Mapping[Workflow, Result]


def run_case(
    case: CaseFolder,
    source: FactsSource,
    stamp: RunStamp,
    *,
    workflows: Sequence[Workflow] = WORKFLOWS,
    features: Features | None = None,
) -> CaseRun:
    """Run one case end to end under the chosen workflows.

    Args:
        case: The validated case (:func:`load_case_folder`).
        source: Where the Batfish facts come from.
        stamp: The commit and time written into every result.
        workflows: The workflows to run, each at most once.
        features: The explanations to build (default: all of them).

    Returns:
        The verdicts and validated results of every workflow.

    Raises:
        PipelineError: If the facts do not cover every rule, a value does not fit the result
            format, or a ``changetwin`` FAIL has no root cause because it was switched off.
        ChangeTwinError: Any error of the modules it runs (Batfish, gate, root cause, schema).
    """
    chosen = tuple(dict.fromkeys(workflows))
    if not chosen:
        msg = "choose at least one workflow"
        raise PipelineError(msg)
    options = features or Features()
    changetwin = Workflow.CHANGETWIN in chosen
    request = case_request(case, impact=changetwin and options.impact)
    with ExitStack() as stack, source.open(case, request) as analysis:
        facts = analysis.facts
        _check_rules_present(facts)
        snapshots = {
            name: read_snapshot_inputs(case, name, case.snapshot_dir(name), case.base)
            for name in SNAPSHOT_ORDER
        }
        gates = gate_results(facts, snapshots)
        verdicts = {
            workflow: decide(workflow, case.inputs.rules, facts, gates) for workflow in chosen
        }
        new = {v.rule: v.verdict for v in verdicts[Workflow.CHANGETWIN]} if changetwin else {}

        def work() -> Path:
            return Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="changetwin-fix-")))

        context = _Context(case, facts, analysis, snapshots, gates, options, work)
        results = {
            workflow: _result(context, workflow, verdicts[workflow], new, stamp)
            for workflow in chosen
        }
    for workflow in chosen:
        LOGGER.info("%s %s: %s", case.case_id, workflow, verdict_letters(verdicts[workflow]))
    return CaseRun(case=case, verdicts=verdicts, results=results)


# ---------------------------------------------------------------- writing results


def result_bytes(result: Result) -> bytes:
    """Serialise a result the way it is written: UTF-8 JSON, two-space indent, LF end.

    Args:
        result: A validated result.

    Returns:
        The bytes of ``result.json``.
    """
    return (result.model_dump_json(indent=2) + "\n").encode("utf-8")


def _write_atomic(target: Path, data: bytes) -> None:
    """Write a file through a temporary name in the same folder, then move it into place."""
    if target.is_symlink():
        msg = f"{target.name}: is a symlink; refusing to replace it"
        raise PipelineError(msg)
    staging = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex[:12]}")
    try:
        staging.write_bytes(data)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def write_results(run: CaseRun, out_dir: Path) -> dict[Workflow, Path]:
    """Write ``<out_dir>/<workflow>/result.json`` for every result of a run.

    The output folder must lie outside the case folder (the input stays byte-identical), and no
    part of it may be a symlink.

    Args:
        run: The case run.
        out_dir: The case's output folder; created if missing.

    Returns:
        Workflow -> the file written.

    Raises:
        PipelineError: If the output folder overlaps the case folder, or a target is a symlink.
    """
    target = Path(os.path.abspath(out_dir))
    case_dir = run.case.folder
    if target.is_relative_to(case_dir) or case_dir.is_relative_to(target):
        msg = "the output folder must lie outside the case folder"
        raise PipelineError(msg)
    target.mkdir(parents=True, exist_ok=True)
    written: dict[Workflow, Path] = {}
    for workflow, result in run.results.items():
        folder = resolve_inside(target, workflow.value)
        folder.mkdir(exist_ok=True)
        path = folder / RESULT_FILE
        _write_atomic(path, result_bytes(result))
        written[workflow] = path
    return written
