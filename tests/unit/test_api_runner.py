"""Tests for running an upload through the pipeline (``api/runner.py``, decision D2).

No Batfish is needed. The pipeline itself runs in-process on the demo case's saved evidence
(:func:`execute` with an ``EvidenceSource``). :class:`ProcessRunner` is tested with real ``spawn``
children whose targets are the small module-level fakes below: one copies prepared results, one
refuses the case, one crashes and one sleeps past the time limit (it must be stopped).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest

from api import runner as runner_module
from api.jobs import RunJob, RunState
from api.runner import (
    ERROR_FILE,
    EXIT_REFUSED,
    MAX_MESSAGE_CHARS,
    NO_RESULT_MESSAGE,
    UNKNOWN_COMMIT,
    ChildArgs,
    ProcessRunner,
    execute,
    list_networks,
    network_dir,
    prepare_job,
    read_outcome,
    resolve_commit,
    resolve_image,
    run_in_child,
    safe_message,
)
from changetwin.errors import (
    BatfishServiceError,
    OutOfScopeChangeError,
    SchemaError,
    UploadRejectedError,
)
from changetwin.pipeline import EvidenceSource
from changetwin.schema import Workflow

ROOT = Path(__file__).parents[2]
DEMO = ROOT / "cases" / "demo" / "case1"
EVIDENCE = ROOT / "evidence" / "demo" / "case1"
NETWORKS = ROOT / "networks"
DEMO_ID = "T1-INC-DEV-01"
RESULTS_ENV = "CHANGETWIN_TEST_PREPARED_RESULTS"
STAMP = "2026-12-22T10:00:00+00:00"
MAX_WAIT_SECONDS = 60
SHORT_COMMIT = 7
FIXED_TIME = dt.datetime(2026, 12, 22, 10, 0, 0, 123456, tzinfo=dt.UTC)


# ---------------------------------------------------------------- child targets (module level)


def copy_prepared(args: ChildArgs) -> None:
    """Fake child: copy results prepared by the test into the run's output folder."""
    shutil.copytree(os.environ[RESULTS_ENV], args.out_dir, dirs_exist_ok=True)


def refuse(args: ChildArgs) -> None:
    """Fake child: refuse the case the way :func:`run_in_child` does."""
    (Path(args.out_dir) / ERROR_FILE).write_text(
        json.dumps({"message": "This change cannot be checked: test refusal."}), encoding="utf-8"
    )
    sys.exit(EXIT_REFUSED)


def crash(args: ChildArgs) -> None:
    """Fake child: fail without writing anything."""
    sys.exit(1)


def sleep_forever(args: ChildArgs) -> None:
    """Fake child: never finish on its own."""
    time.sleep(120)


# ---------------------------------------------------------------- helpers


def demo_case(tmp_path: Path) -> tuple[Path, Path]:
    """A copy of demo case 1 (case folder, base folder)."""
    base = tmp_path / "cases"
    shutil.copytree(DEMO, base / "case1")
    return base / "case1", base


def child_args(case_dir: Path, base: Path, out_dir: Path) -> ChildArgs:
    return ChildArgs(
        case_dir=str(case_dir),
        base=str(base),
        out_dir=str(out_dir),
        host="127.0.0.1",
        port=1,
        image="sha256:" + "0" * 64,
        git_commit="abcdef0",
        created_at=STAMP,
    )


def job_for(run_id: str, case_dir: Path, base: Path, out_dir: Path) -> RunJob:
    return RunJob(
        run_id=run_id,
        network="T1",
        workdir=base.parent,
        case_dir=case_dir,
        base=base,
        out_dir=out_dir,
    )


@pytest.fixture(scope="module")
def demo_results(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The demo case run once from saved evidence; returns its output folder."""
    tmp = tmp_path_factory.mktemp("demo")
    case_dir, base = demo_case(tmp)
    out = tmp / "out"
    execute(child_args(case_dir, base, out), EvidenceSource(EVIDENCE))
    return out


def snapshot_zip(folder: Path) -> io.BytesIO:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            archive.writestr(f"configs/{path.name}", path.read_bytes())
    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------- execute and read_outcome


def test_execute_writes_every_workflow_result(demo_results: Path) -> None:
    for workflow in Workflow:
        assert (demo_results / workflow.value / "result.json").is_file()


def test_read_outcome_reads_back_validated_results(demo_results: Path, tmp_path: Path) -> None:
    job = job_for(DEMO_ID, tmp_path, tmp_path, demo_results)
    outcome = read_outcome(job, 0)
    assert outcome.state is RunState.DONE
    assert outcome.message is None
    assert set(outcome.results) == set(Workflow)
    changetwin = outcome.results[Workflow.CHANGETWIN]
    assert changetwin.case_id == DEMO_ID
    assert changetwin.git_commit == "abcdef0"
    letters = "".join(v.verdict.value[0] for v in changetwin.rules)
    assert letters == "UPUUUU"  # as the golden file for demo case 1 says


def test_execute_leaves_the_case_folder_unchanged(tmp_path: Path) -> None:
    case_dir, base = demo_case(tmp_path)
    before = {p: p.read_bytes() for p in case_dir.rglob("*") if p.is_file()}
    execute(child_args(case_dir, base, tmp_path / "out"), EvidenceSource(EVIDENCE))
    after = {p: p.read_bytes() for p in case_dir.rglob("*") if p.is_file()}
    assert before == after


def test_result_naming_another_case_is_refused(demo_results: Path, tmp_path: Path) -> None:
    outcome = read_outcome(job_for("another-run", tmp_path, tmp_path, demo_results), 0)
    assert (outcome.state, outcome.message) == (RunState.FAILED, NO_RESULT_MESSAGE)


def test_missing_result_is_refused(demo_results: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    shutil.copytree(demo_results, out)
    (out / "any_warning" / "result.json").unlink()
    outcome = read_outcome(job_for(DEMO_ID, tmp_path, tmp_path, out), 0)
    assert outcome.state is RunState.FAILED


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('{"message": "This change cannot be checked: x."}', "This change cannot be checked: x."),
        ('{"message": "  two\\n lines  "}', "two lines"),
        ("not json", NO_RESULT_MESSAGE),
        ('{"other": 1}', NO_RESULT_MESSAGE),
        ('{"message": ""}', NO_RESULT_MESSAGE),
        ('["message"]', NO_RESULT_MESSAGE),
        (b"\xff\xfe".decode("latin-1"), NO_RESULT_MESSAGE),
    ],
)
def test_error_file_is_read_carefully(tmp_path: Path, content: str, expected: str) -> None:
    (tmp_path / ERROR_FILE).write_text(content, encoding="latin-1")
    outcome = read_outcome(job_for("r1", tmp_path, tmp_path, tmp_path), EXIT_REFUSED)
    assert (outcome.state, outcome.message) == (RunState.FAILED, expected)


def test_long_and_oversized_error_files(tmp_path: Path) -> None:
    (tmp_path / ERROR_FILE).write_text(json.dumps({"message": "x" * 5000}), encoding="utf-8")
    message = read_outcome(job_for("r1", tmp_path, tmp_path, tmp_path), EXIT_REFUSED).message
    assert message is not None
    assert len(message) == MAX_MESSAGE_CHARS
    (tmp_path / ERROR_FILE).write_text(json.dumps({"message": "x" * 20_000}), encoding="utf-8")
    outcome = read_outcome(job_for("r1", tmp_path, tmp_path, tmp_path), EXIT_REFUSED)
    assert outcome.message == NO_RESULT_MESSAGE


def test_crash_without_error_file(tmp_path: Path) -> None:
    outcome = read_outcome(job_for("r1", tmp_path, tmp_path, tmp_path), 1)
    assert (outcome.state, outcome.message) == (RunState.FAILED, NO_RESULT_MESSAGE)


# ---------------------------------------------------------------- run_in_child (in-process)


def test_run_in_child_writes_the_refusal(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    args = child_args(tmp_path / "cases" / "missing", tmp_path / "cases", out)
    (tmp_path / "cases").mkdir()
    with pytest.raises(SystemExit) as stopped:
        run_in_child(args)
    assert stopped.value.code == EXIT_REFUSED
    message = json.loads((out / ERROR_FILE).read_text(encoding="utf-8"))["message"]
    assert "Traceback" not in message
    assert message.endswith(".")


def test_run_in_child_without_pybatfish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(args: ChildArgs, source: object) -> None:
        raise ModuleNotFoundError("No module named 'pybatfish'", name="pybatfish.client")

    monkeypatch.setattr(runner_module, "execute", missing)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(SystemExit) as stopped:
        run_in_child(child_args(tmp_path, tmp_path, out))
    assert stopped.value.code == EXIT_REFUSED
    message = json.loads((out / ERROR_FILE).read_text(encoding="utf-8"))["message"]
    assert "pybatfish" in message


def test_run_in_child_unexpected_error_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(args: ChildArgs, source: object) -> None:
        msg = "boom"
        raise RuntimeError(msg)

    monkeypatch.setattr(runner_module, "execute", broken)
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stopped:
        run_in_child(child_args(tmp_path, tmp_path, tmp_path))
    assert stopped.value.code == 1
    assert not (tmp_path / ERROR_FILE).exists()
    assert "boom" in caplog.text


# ---------------------------------------------------------------- ProcessRunner (spawn children)


def process_runner(target: object, timeout: float = 60.0) -> ProcessRunner:
    return ProcessRunner(
        host="127.0.0.1",
        port=1,
        image="sha256:" + "0" * 64,
        git_commit="abcdef0",
        timeout=timeout,
        target=target,  # type: ignore[arg-type]
        clock=lambda: FIXED_TIME,
    )


def test_process_runner_reads_the_child_results(
    demo_results: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(RESULTS_ENV, str(demo_results))
    job = job_for(DEMO_ID, tmp_path, tmp_path, tmp_path / "out")
    outcome = process_runner(copy_prepared)(job)
    assert outcome.state is RunState.DONE
    assert set(outcome.results) == set(Workflow)


def test_process_runner_reports_a_refusal(tmp_path: Path) -> None:
    outcome = process_runner(refuse)(job_for("r1", tmp_path, tmp_path, tmp_path / "out"))
    assert (outcome.state, outcome.message) == (
        RunState.FAILED,
        "This change cannot be checked: test refusal.",
    )


def test_process_runner_reports_a_crash(tmp_path: Path) -> None:
    outcome = process_runner(crash)(job_for("r1", tmp_path, tmp_path, tmp_path / "out"))
    assert (outcome.state, outcome.message) == (RunState.FAILED, NO_RESULT_MESSAGE)


def test_process_runner_stops_a_run_at_the_time_limit(tmp_path: Path) -> None:
    started = time.monotonic()
    outcome = process_runner(sleep_forever, timeout=2.0)(
        job_for("r1", tmp_path, tmp_path, tmp_path / "out")
    )
    assert outcome.state is RunState.TIMED_OUT
    assert outcome.message is not None
    assert "longer than 2 seconds" in outcome.message
    assert time.monotonic() - started < MAX_WAIT_SECONDS


# ---------------------------------------------------------------- messages


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (OutOfScopeChangeError("This change cannot be checked: NAT."), "This change cannot be "),
        (BatfishServiceError("connection refused"), "Batfish is not available: connection"),
        (SchemaError("inventory.json: bad"), "Inventory.json: bad."),
        (ValueError("secret /home/x"), NO_RESULT_MESSAGE),
        (ModuleNotFoundError("x", name="pybatfish"), "The Batfish client (pybatfish)"),
        (ModuleNotFoundError("x", name="pandas"), NO_RESULT_MESSAGE),
        (UploadRejectedError(""), NO_RESULT_MESSAGE),
    ],
)
def test_safe_message(error: BaseException, expected: str) -> None:
    message = safe_message(error)
    assert message.startswith(expected)
    assert message.endswith(".")
    assert "secret" not in message


def test_safe_message_is_flat_and_short() -> None:
    message = safe_message(SchemaError("a\nb\r\n" + "c " * 1000))
    assert "\n" not in message
    assert len(message) == MAX_MESSAGE_CHARS
    assert message.endswith("...")


# ---------------------------------------------------------------- image, commit, networks


def test_resolve_image() -> None:
    configured = "sha256:" + "1" * 64
    assert resolve_image(configured) == configured
    from_compose = resolve_image(None)
    assert from_compose is not None
    assert from_compose.startswith("sha256:")


def test_resolve_image_without_compose_file(tmp_path: Path) -> None:
    assert resolve_image(None, tmp_path / "docker-compose.yml") is None


def test_resolve_commit(tmp_path: Path) -> None:
    assert resolve_commit("abc1234", tmp_path) == "abc1234"
    assert resolve_commit(None, tmp_path) == UNKNOWN_COMMIT
    found = resolve_commit(None, ROOT)
    assert len(found) >= SHORT_COMMIT
    assert all(char in "0123456789abcdef" for char in found)


def test_networks_are_listed_and_found() -> None:
    assert list_networks(NETWORKS) == ("T1", "T2", "T3")
    folder = network_dir(NETWORKS, "T1")
    assert folder == (NETWORKS / "T1").resolve()


@pytest.mark.parametrize("name", ["T9", "..", "../networks/T1", "T1/..", "", ".T1", "T1\n"])
def test_unknown_or_unsafe_networks_are_none(name: str) -> None:
    assert network_dir(NETWORKS, name) is None


def test_network_without_its_files_is_none(tmp_path: Path) -> None:
    (tmp_path / "T1").mkdir()
    (tmp_path / "T1" / "inventory.json").write_text("{}", encoding="utf-8")
    assert network_dir(tmp_path, "T1") is None
    (tmp_path / "file").write_text("x", encoding="utf-8")
    assert network_dir(tmp_path, "file") is None
    assert list_networks(tmp_path) == ()
    assert list_networks(tmp_path / "missing") == ()
    assert network_dir(tmp_path / "missing", "T1") is None


def test_symlinked_network_files_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "T1"
    shutil.copytree(NETWORKS / "T1", folder)
    assert network_dir(tmp_path, "T1") is not None
    real = Path.is_symlink

    def rules_is_a_link(path: Path) -> bool:
        return path.name == "rules.yaml" or real(path)

    monkeypatch.setattr(Path, "is_symlink", rules_is_a_link)
    assert network_dir(tmp_path, "T1") is None


# ---------------------------------------------------------------- prepare_job


def test_prepare_job_builds_a_checked_case_folder(tmp_path: Path) -> None:
    archives = (snapshot_zip(DEMO / "old" / "configs"), snapshot_zip(DEMO / "new" / "configs"))
    job = prepare_job("run1", NETWORKS / "T1", tmp_path, archives)
    assert job.network == "T1"
    assert job.case_dir == tmp_path / "run1" / "cases" / "run1"
    assert job.base == tmp_path / "run1" / "cases"
    assert job.out_dir == tmp_path / "run1" / "out"
    assert sorted(p.name for p in (job.case_dir / "old" / "configs").iterdir()) == sorted(
        p.name for p in (DEMO / "old" / "configs").iterdir()
    )
    inventory = (NETWORKS / "T1" / "inventory.json").read_bytes()
    assert (job.case_dir / "inventory_old.json").read_bytes() == inventory
    assert (job.case_dir / "inventory_new.json").read_bytes() == inventory
    assert (job.case_dir / "rules.yaml").read_bytes() == (
        NETWORKS / "T1" / "rules.yaml"
    ).read_bytes()


def test_prepare_job_refuses_an_unchanged_snapshot_and_cleans_up(tmp_path: Path) -> None:
    same = DEMO / "old" / "configs"
    with pytest.raises(OutOfScopeChangeError, match="no differences"):
        prepare_job("run1", NETWORKS / "T1", tmp_path, (snapshot_zip(same), snapshot_zip(same)))
    assert not (tmp_path / "run1").exists()


def test_prepare_job_names_the_bad_zip_and_cleans_up(tmp_path: Path) -> None:
    good = snapshot_zip(DEMO / "old" / "configs")
    with pytest.raises(UploadRejectedError, match=r"^new zip: the file is not a valid zip"):
        prepare_job("run1", NETWORKS / "T1", tmp_path, (good, io.BytesIO(b"nope")))
    assert not (tmp_path / "run1").exists()


def test_prepare_job_refuses_an_existing_folder_and_leaves_it(tmp_path: Path) -> None:
    (tmp_path / "run1").mkdir()
    (tmp_path / "run1" / "keep").write_text("x", encoding="utf-8")
    good = snapshot_zip(DEMO / "old" / "configs")
    with pytest.raises(UploadRejectedError, match="already exists"):
        prepare_job("run1", NETWORKS / "T1", tmp_path, (good, good))
    assert (tmp_path / "run1" / "keep").exists()


def test_prepare_job_refuses_an_oversized_network_file(tmp_path: Path) -> None:
    network = tmp_path / "net" / "T1"
    shutil.copytree(NETWORKS / "T1", network)
    (network / "rules.yaml").write_bytes(b"#" * (1024 * 1024 + 1))
    archives = (snapshot_zip(DEMO / "old" / "configs"), snapshot_zip(DEMO / "new" / "configs"))
    with pytest.raises(SchemaError, match="larger than 1 MiB"):
        prepare_job("run1", network, tmp_path / "runs", archives)


def test_prepare_job_logs_clean_up_problems(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def failing_rmtree(path: Path, onexc: object) -> None:
        assert callable(onexc)
        onexc(failing_rmtree, str(path), PermissionError("in use"))

    monkeypatch.setattr(runner_module.shutil, "rmtree", failing_rmtree)
    same = DEMO / "old" / "configs"
    with pytest.raises(OutOfScopeChangeError):
        prepare_job("run1", NETWORKS / "T1", tmp_path, (snapshot_zip(same), snapshot_zip(same)))
    assert "could not delete" in caplog.text
