"""Tests for the one-run-at-a-time job manager (``api/jobs.py``, decision D2)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

import api.jobs as jobs_module
from api.jobs import (
    MAX_KEPT_RUNS,
    RUN_ID_BYTES,
    UNEXPECTED_FAILURE,
    RunJob,
    RunManager,
    RunOutcome,
    RunState,
)
from changetwin.schema import is_valid_identifier

WAIT = 10.0
CONTENDERS = 16
KEPT_BY_DEFAULT = 20


def job_for(run_id: str, tmp_path: Path) -> RunJob:
    workdir = tmp_path / run_id
    (workdir / "cases" / run_id).mkdir(parents=True)
    return RunJob(
        run_id=run_id,
        network="T1",
        workdir=workdir,
        case_dir=workdir / "cases" / run_id,
        base=workdir / "cases",
        out_dir=workdir / "out",
    )


class GatedRunner:
    """A fake runner that blocks until the test opens the gate."""

    def __init__(self, outcome: RunOutcome | None = None) -> None:
        self.gate = threading.Event()
        self.started = threading.Event()
        self.calls: list[str] = []
        self.outcome = outcome or RunOutcome(RunState.DONE)

    def __call__(self, job: RunJob) -> RunOutcome:
        self.calls.append(job.run_id)
        self.started.set()
        assert self.gate.wait(WAIT)
        return self.outcome


@pytest.fixture
def runner() -> Iterator[GatedRunner]:
    fake = GatedRunner()
    yield fake
    fake.gate.set()


def test_run_ids_are_random_and_valid_path_parameters() -> None:
    manager = RunManager(GatedRunner())
    first = manager.reserve()
    assert first is not None
    manager.release(first)
    second = manager.reserve()
    assert second is not None
    assert first != second
    for run_id in (first, second):
        assert len(run_id) == 2 * RUN_ID_BYTES
        assert is_valid_identifier(run_id)


def test_second_reservation_is_refused_while_the_slot_is_taken(tmp_path: Path) -> None:
    manager = RunManager(GatedRunner())
    run_id = manager.reserve()
    assert run_id is not None
    assert manager.busy
    assert manager.reserve() is None
    manager.release(run_id)
    assert not manager.busy
    assert manager.reserve() is not None


def test_release_by_another_id_does_nothing() -> None:
    manager = RunManager(GatedRunner())
    run_id = manager.reserve()
    manager.release("someone-else")
    assert manager.busy
    assert run_id is not None


def test_a_run_holds_the_slot_until_it_ends(tmp_path: Path, runner: GatedRunner) -> None:
    manager = RunManager(runner)
    run_id = manager.reserve()
    assert run_id is not None
    job = job_for(run_id, tmp_path)
    manager.start(job)
    assert runner.started.wait(WAIT)
    record = manager.get(run_id)
    assert record is not None
    assert record.state is RunState.RUNNING
    assert manager.reserve() is None
    manager.release(run_id)  # a started run cannot be released by mistake
    assert manager.busy
    runner.gate.set()
    assert manager.wait(run_id, WAIT)
    done = manager.get(run_id)
    assert done is not None
    assert done.state is RunState.DONE
    assert not manager.busy
    assert not job.workdir.exists()  # the working folder is deleted


def test_only_one_of_many_simultaneous_reservations_wins() -> None:
    manager = RunManager(GatedRunner())
    barrier = threading.Barrier(CONTENDERS)
    won: list[str | None] = []
    lock = threading.Lock()

    def contend() -> None:
        barrier.wait(WAIT)
        got = manager.reserve()
        with lock:
            won.append(got)

    threads = [threading.Thread(target=contend) for _ in range(CONTENDERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
    assert len(won) == CONTENDERS
    assert sum(1 for got in won if got is not None) == 1


def test_start_needs_the_reserved_id(tmp_path: Path) -> None:
    manager = RunManager(GatedRunner())
    with pytest.raises(RuntimeError, match="holds the slot"):
        manager.start(job_for("not-reserved", tmp_path))


def test_start_twice_is_refused(tmp_path: Path, runner: GatedRunner) -> None:
    manager = RunManager(runner)
    run_id = manager.reserve()
    assert run_id is not None
    job = job_for(run_id, tmp_path)
    manager.start(job)
    with pytest.raises(RuntimeError):
        manager.start(job)


def test_runner_exception_becomes_a_failed_run_without_details(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(job: RunJob) -> RunOutcome:
        msg = "secret detail /home/user/path"
        raise ValueError(msg)

    manager = RunManager(broken)
    run_id = manager.reserve()
    assert run_id is not None
    job = job_for(run_id, tmp_path)
    with caplog.at_level(logging.ERROR, logger="api.jobs"):
        manager.start(job)
        assert manager.wait(run_id, WAIT)
    record = manager.get(run_id)
    assert record is not None
    assert record.state is RunState.FAILED
    assert record.message == UNEXPECTED_FAILURE
    assert "secret detail" in caplog.text  # the details go to the log only
    assert not manager.busy
    assert not job.workdir.exists()


def test_clean_up_problems_are_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_rmtree(path: Path, onexc: object) -> None:
        assert callable(onexc)
        onexc(failing_rmtree, str(path), PermissionError("in use"))

    monkeypatch.setattr(jobs_module.shutil, "rmtree", failing_rmtree)
    manager = RunManager(lambda job: RunOutcome(RunState.DONE))
    run_id = manager.reserve()
    assert run_id is not None
    manager.start(job_for(run_id, tmp_path))
    assert manager.wait(run_id, WAIT)
    assert "could not delete" in caplog.text


def test_unknown_run_is_none_and_wait_returns_at_once() -> None:
    manager = RunManager(GatedRunner())
    assert manager.get("nope") is None
    assert manager.wait("nope", 0.01)


def test_only_the_last_runs_are_kept(tmp_path: Path) -> None:
    counter = iter(range(1000))
    manager = RunManager(
        lambda job: RunOutcome(RunState.DONE), max_kept=3, new_id=lambda: f"run{next(counter)}"
    )
    ids = []
    for _ in range(5):
        run_id = manager.reserve()
        assert run_id is not None
        manager.start(job_for(run_id, tmp_path))
        assert manager.wait(run_id, WAIT)
        ids.append(run_id)
    assert [manager.get(run_id) is not None for run_id in ids] == [False, False, True, True, True]


def test_default_kept_runs_is_twenty() -> None:
    assert MAX_KEPT_RUNS == KEPT_BY_DEFAULT


def test_outcome_message_and_results_reach_the_record(tmp_path: Path) -> None:
    outcome = RunOutcome(RunState.TIMED_OUT, "took too long")
    manager = RunManager(lambda job: outcome)
    run_id = manager.reserve()
    assert run_id is not None
    manager.start(job_for(run_id, tmp_path))
    assert manager.wait(run_id, WAIT)
    record = manager.get(run_id)
    assert record is not None
    assert (record.state, record.message, dict(record.results)) == (
        RunState.TIMED_OUT,
        "took too long",
        {},
    )
