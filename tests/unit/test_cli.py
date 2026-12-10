"""Unit and functional tests for :mod:`changetwin.cli` (no Batfish needed).

The CLI runs end to end on the five demo cases with ``--offline`` (the saved evidence). The
unsafe-path, out-of-scope and other input errors must give one plain line on standard error and
exit code 3, never a stack trace. The git readers are tested with Hypothesis.
"""

from __future__ import annotations

import hashlib
import io
import logging
import shutil
import string
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import cli
from changetwin.errors import (
    BatfishServiceError,
    CliError,
    OutOfScopeChangeError,
    PipelineError,
    UnsafePathError,
)
from changetwin.pipeline import Features
from changetwin.schema import Verdict, load_result

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence"
T1 = ROOT / "networks" / "T1"
PERMIT = ROOT / "tests" / "integration" / "fixtures" / "experiments" / "permit" / "configs"
SHA = "0123456789abcdef0123456789abcdef01234567"
FULL_SHA_LENGTH = 40
DIGEST = "sha256:" + "a" * 64

DEMO = {
    "case1": ("PPFFPF", "PPFFPF", "UPUUUU"),
    "case2": ("PPFFPF", "PPFFPF", "UPUUPU"),
    "case3": ("PPPPPP", "UUUUUU", "UUPPPP"),
    "case4": ("PPPPPP", "UUUUUU", "UUPPPP"),
    "case5": ("PPPPPP", "UUUUUU", "PPPPUP"),
}


def _tree(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _offline(case: Path, out: Path, *extra: str, cases_dir: Path = CASES) -> list[str]:
    return [
        str(case),
        "--cases-dir",
        str(cases_dir),
        "--offline",
        "--evidence-dir",
        str(EVIDENCE),
        "--out",
        str(out),
        "--git-commit",
        SHA[:7],
        *extra,
    ]


def _main(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    return cli.main(argv, out), out.getvalue()


# ---------------------------------------------------------------- functional: the demo cases


@pytest.mark.parametrize("name", sorted(DEMO))
def test_demo_case_offline(name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = _tree(CASES / "demo" / name)
    code, text = _main(_offline(CASES / "demo" / name, tmp_path))
    assert code == cli.EXIT_ANY_UNKNOWN  # every demo case has an UNKNOWN in changetwin
    letters = DEMO[name]
    for workflow, expected in zip(
        ("batfish_only", "any_warning", "changetwin"), letters, strict=True
    ):
        line = next(row for row in text.splitlines() if row.startswith(workflow))
        assert line.split()[1] == expected
        result = load_result(tmp_path / "demo" / name / workflow / "result.json")
        assert result.git_commit == SHA[:7]
    assert "rollback: unknown" in text
    assert _tree(CASES / "demo" / name) == before
    assert capsys.readouterr().err == ""


def test_one_workflow_decides_the_exit_code(tmp_path: Path) -> None:
    code, text = _main(_offline(CASES / "demo" / "case1", tmp_path, "--workflow", "batfish_only"))
    assert code == cli.EXIT_ANY_FAIL
    assert "changetwin reasons" not in text
    assert not (tmp_path / "demo" / "case1" / "changetwin").exists()


def test_without_switches_explanations_off_but_not_verdicts(tmp_path: Path) -> None:
    argv = _offline(CASES / "demo" / "case5", tmp_path, "--without", "lint", "--without", "impact")
    code, text = _main(argv)
    assert code == cli.EXIT_ANY_UNKNOWN
    assert "PPPPUP" in text
    result = load_result(tmp_path / "demo" / "case5" / "changetwin" / "result.json")
    assert (result.lint, result.unintended_impact) == (None, None)


def test_without_rollback_prints_no_rollback_line(tmp_path: Path) -> None:
    code, text = _main(_offline(CASES / "demo" / "case5", tmp_path, "--without", "rollback"))
    assert code == cli.EXIT_ANY_UNKNOWN
    assert "changetwin reasons" in text
    assert "rollback:" not in text


def test_other_handlers_on_the_package_logger_are_kept(tmp_path: Path) -> None:
    package = logging.getLogger("changetwin")
    foreign = logging.NullHandler()
    package.addHandler(foreign)
    try:
        _main(_offline(CASES / "demo" / "case5", tmp_path))
        assert foreign in package.handlers
    finally:
        package.removeHandler(foreign)


def test_log_file_keeps_the_details(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "run.log"
    argv = _offline(CASES / "demo" / "nope", tmp_path, "--log-file", str(log))
    assert cli.main(argv, io.StringIO()) == cli.EXIT_INPUT_ERROR
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "Traceback" in log.read_text(encoding="utf-8")
    # main closes the file handler before it returns; the console handler stays
    assert not any(
        isinstance(handler, logging.FileHandler)
        for handler in logging.getLogger("changetwin").handlers
    )
    log.unlink()  # not held open (Windows refuses to delete an open file)


# ---------------------------------------------------------------- input errors: exit 3, one line


def _error(argv: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    code, text = _main(argv)
    err = capsys.readouterr().err
    assert code == cli.EXIT_INPUT_ERROR
    assert text == ""
    assert "Traceback" not in err
    assert len(err.strip().splitlines()) == 1
    return err


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("cases/demo/../demo/case1", "must not use '..'"),
        ("/elsewhere/case1", "must lie inside the cases folder"),
        ("cases", "must lie inside the cases folder"),
        ("cases/demo/bad name", "is not accepted"),
        ("cases/demo/-case1", "is not accepted"),
    ],
)
def test_unsafe_paths_are_refused(
    case: str, message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _offline(Path(case), tmp_path, cases_dir=Path("cases"))
    err = _error(argv, capsys)
    assert err.startswith("error: unsafe path refused:")
    assert message in err


def test_a_symlinked_case_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Creating a real symlink on Windows needs extra rights, so the link is simulated, as in
    # tests/unit/test_inventory.py; the code under test only asks Path.is_symlink.
    cases = tmp_path / "cases"
    shutil.copytree(CASES / "demo" / "case1", cases / "demo" / "case1")
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "case1" or real(self))
    err = _error(_offline(cases / "demo" / "case1", tmp_path / "out", cases_dir=cases), capsys)
    assert "unsafe path refused" in err
    assert "symlink" in err
    assert not (tmp_path / "out").exists()


def _lab_case(tmp: Path, extra: bytes) -> Path:
    folder = tmp / "cases" / "lab" / "case1"
    for snapshot, source in (("old", T1 / "configs"), ("new", PERMIT)):
        shutil.copytree(source, folder / snapshot / "configs")
    for target in ("inventory_old.json", "inventory_new.json"):
        shutil.copy(T1 / "inventory.json", folder / target)
    shutil.copy(T1 / "rules.yaml", folder / "rules.yaml")
    edge = folder / "new" / "configs" / "edge.cfg"
    edge.write_bytes(edge.read_bytes() + extra)
    return folder


def test_out_of_scope_change_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _lab_case(tmp_path, b"ip nat inside source list 1 interface Gi0/0 overload\n")
    before = _tree(folder)
    err = _error(_offline(folder, tmp_path / "out", cases_dir=tmp_path / "cases"), capsys)
    assert err.startswith("error: the change cannot be checked:")
    assert not (tmp_path / "out").exists()
    assert _tree(folder) == before


def test_evidence_that_does_not_match_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _lab_case(tmp_path, b"")
    err = _error(_offline(folder, tmp_path / "out", cases_dir=tmp_path / "cases"), capsys)
    assert "no evidence folder" in err


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--without", "everything"], "invalid choice"),
        (["--workflow", "magic"], "invalid choice"),
        (["--port", "many"], "invalid int value"),
        (["--git-commit", "HEAD"], "7 to 40 lower-case hex digits"),
    ],
)
def test_bad_arguments_exit_3(
    extra: list[str], message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert message in _error([*_offline(CASES / "demo" / "case1", tmp_path), *extra], capsys)


def test_missing_case_argument_exits_3(capsys: pytest.CaptureFixture[str]) -> None:
    assert "required" in _error([], capsys)


def test_missing_git_commit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "read_git_commit", lambda start: None)
    argv = [
        a
        for a in _offline(CASES / "demo" / "case1", tmp_path)
        if a not in ("--git-commit", SHA[:7])
    ]
    assert "pass --git-commit" in _error(argv, capsys)


def test_git_commit_is_read_from_the_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "read_git_commit", lambda start: SHA)
    argv = [
        a
        for a in _offline(CASES / "demo" / "case5", tmp_path)
        if a not in ("--git-commit", SHA[:7])
    ]
    assert _main(argv)[0] == cli.EXIT_ANY_UNKNOWN
    assert load_result(tmp_path / "demo" / "case5" / "changetwin" / "result.json").git_commit == SHA


# ---------------------------------------------------------------- the live source (not called)


@dataclass
class _Args:
    offline: bool = False
    batfish_image: str | None = None
    host: str = "127.0.0.1"
    port: int = 9996
    evidence_dir: Path = EVIDENCE


def test_live_source_uses_the_pinned_image() -> None:
    source, described = cli._source(_Args(batfish_image=DIGEST), ("demo", "case1"))  # type: ignore[arg-type]
    assert described == "Batfish at 127.0.0.1:9996"
    assert source.image == DIGEST  # type: ignore[attr-defined]
    source, _ = cli._source(_Args(), ("demo", "case1"))  # type: ignore[arg-type]
    assert source.image == cli.compose_image(cli.DEFAULT_COMPOSE_FILE)  # type: ignore[attr-defined]


def test_live_source_refuses_a_bad_image() -> None:
    with pytest.raises(CliError, match="pinned by sha256"):
        cli._source(_Args(batfish_image="latest"), ("demo", "case1"))  # type: ignore[arg-type]


# ---------------------------------------------------------------- pure helpers


@dataclass(frozen=True)
class _V:
    verdict: Verdict


@pytest.mark.parametrize(
    ("verdicts", "code"),
    [
        ((), cli.EXIT_PASS),
        ((Verdict.PASS,) * 6, cli.EXIT_PASS),
        ((Verdict.PASS, Verdict.UNKNOWN), cli.EXIT_ANY_UNKNOWN),
        ((Verdict.UNKNOWN, Verdict.FAIL), cli.EXIT_ANY_FAIL),
    ],
)
def test_exit_code(verdicts: tuple[Verdict, ...], code: int) -> None:
    assert cli.exit_code(_V(v) for v in verdicts) == code  # type: ignore[misc]


def test_features_without() -> None:
    assert cli.features_without([]) == Features()
    assert cli.features_without(["lint"]) == Features(lint=False)
    with pytest.raises(CliError, match="unknown feature 'colour'"):
        cli.features_without(["colour"])


def test_case_parts(tmp_path: Path) -> None:
    assert cli.case_parts(tmp_path / "demo" / "case1", tmp_path) == ("demo", "case1")
    with pytest.raises(UnsafePathError):
        cli.case_parts(tmp_path, tmp_path)


@pytest.mark.parametrize(
    ("exc", "start"),
    [
        (OutOfScopeChangeError("x"), "the change cannot be checked: x"),
        (UnsafePathError("x"), "unsafe path refused: x"),
        (BatfishServiceError("down"), "Batfish is not available: down"),
        (PipelineError("bad\n  evidence"), "bad evidence"),
        (
            FileNotFoundError(2, "No such file", "C:/x/secret.cfg"),
            "could not read or write secret.cfg",
        ),
        (PermissionError(13, ""), "could not read or write a file: I/O error"),
        (ValueError("internal detail"), "internal error; no result was written"),
    ],
)
def test_message(exc: BaseException, start: str) -> None:
    text = cli._message(exc)
    assert text.startswith(start)
    assert "internal detail" not in text
    assert "\n" not in text


def test_message_is_cut() -> None:
    text = cli._message(PipelineError("y" * 2000))
    assert len(text) == cli.MAX_MESSAGE_CHARS
    assert text.endswith("...")


def test_unexpected_error_gives_no_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("secret internals")

    monkeypatch.setattr(cli, "run_case", boom)
    err = _error(_offline(CASES / "demo" / "case1", tmp_path), capsys)
    assert "secret internals" not in err
    assert "internal error" in err


# ---------------------------------------------------------------- git and compose readers

_HEX = st.text(alphabet="0123456789abcdef", min_size=40, max_size=40)
_REF_NAME = st.text(alphabet=string.ascii_letters + string.digits + "_-", min_size=1, max_size=30)


@given(_HEX)
def test_parse_head_detached(commit: str) -> None:
    assert cli.parse_head(commit + "\n") == (commit, None)


@given(_REF_NAME)
def test_parse_head_symbolic(name: str) -> None:
    assert cli.parse_head(f"ref: refs/heads/{name}\n") == (None, f"refs/heads/{name}")


@given(st.text(max_size=200))
def test_parse_head_never_fails(text: str) -> None:
    commit, ref = cli.parse_head(text)
    assert commit is None or len(commit) == FULL_SHA_LENGTH
    assert ref is None or (ref.startswith("refs/") and ".." not in ref)


@pytest.mark.parametrize("text", ["ref: refs/heads/../../x", "ref: /etc/passwd", "garbage", ""])
def test_parse_head_refuses_odd_refs(text: str) -> None:
    assert cli.parse_head(text) == (None, None)


@given(_HEX, _REF_NAME, st.lists(st.text(max_size=60), max_size=5))
def test_parse_packed_refs(commit: str, name: str, noise: list[str]) -> None:
    ref = f"refs/heads/{name}"
    text = "\n".join(["# pack-refs with: peeled fully-peeled sorted", *noise, f"{commit} {ref}"])
    assert cli.parse_packed_refs(text, ref) == commit
    assert cli.parse_packed_refs("\n".join(noise), "refs/heads/" + "z" * 31) is None


def _git(tmp: Path, head: str) -> Path:
    git = tmp / "repo" / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(head, encoding="utf-8")
    return git


def test_read_git_commit_loose_packed_and_detached(tmp_path: Path) -> None:
    git = _git(tmp_path, "ref: refs/heads/main\n")
    inside = tmp_path / "repo" / "sub"
    inside.mkdir()
    assert cli.read_git_commit(inside) is None
    (git / "packed-refs").write_text(f"{SHA} refs/heads/main\n", encoding="utf-8")
    assert cli.read_git_commit(inside) == SHA
    other = SHA[::-1]
    (git / "refs" / "heads" / "main").write_text(other + "\n", encoding="utf-8")
    assert cli.read_git_commit(inside) == other
    (git / "HEAD").write_text(SHA + "\n", encoding="utf-8")
    assert cli.read_git_commit(inside) == SHA
    (git / "HEAD").write_bytes(b"\xff\xfe")
    assert cli.read_git_commit(inside) is None


def test_read_git_commit_in_a_worktree(tmp_path: Path) -> None:
    common = _git(tmp_path, f"{SHA}\n")
    (common / "packed-refs").write_text(f"{SHA} refs/heads/m3/x\n", encoding="utf-8")
    worktree_git = common / "worktrees" / "w"
    worktree_git.mkdir(parents=True)
    (worktree_git / "HEAD").write_text("ref: refs/heads/m3/x\n", encoding="utf-8")
    (worktree_git / "commondir").write_text("../..\n", encoding="utf-8")
    checkout = tmp_path / "w"
    checkout.mkdir()
    (checkout / ".git").write_text(f"gitdir: {worktree_git}\n", encoding="utf-8")
    assert cli.read_git_commit(checkout) == SHA


def test_read_git_commit_outside_a_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_git_dir", lambda start: None)
    assert cli.read_git_commit(tmp_path) is None


def test_git_dir_is_none_without_any_dot_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No folder from tmp_path up to the drive root counts as holding a .git (whatever the
    # machine has there): no .git folder and no readable .git file.
    real = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda self: self.name != ".git" and real(self))
    monkeypatch.setattr(cli, "_small_text", lambda path: None)
    assert cli._git_dir(tmp_path) is None


def test_read_git_commit_of_this_checkout() -> None:
    commit = cli.read_git_commit(ROOT)
    assert commit is not None
    assert len(commit) == FULL_SHA_LENGTH


def test_small_text_refuses_large_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "HEAD"
    path.write_text("x" * 20, encoding="utf-8")
    monkeypatch.setattr(cli, "MAX_GIT_FILE_BYTES", 10)
    assert cli._small_text(path) is None
    assert cli._small_text(tmp_path / "missing") is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (None, "cannot read"),
        ("services: [unclosed", "not valid YAML"),
        ("- a list\n", "no batfish service image"),
        ("services:\n  batfish: {}\n", "no batfish service image"),
        ("services:\n  batfish: text\n", "no batfish service image"),
        ("services:\n  batfish:\n    image: batfish/allinone:latest\n", "pinned by sha256"),
    ],
)
def test_compose_image_refuses(text: str | None, message: str, tmp_path: Path) -> None:
    path = tmp_path / "docker-compose.yml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(CliError, match=message):
        cli.compose_image(path)


def test_compose_image_reads_the_pin(tmp_path: Path) -> None:
    path = tmp_path / "docker-compose.yml"
    path.write_text(
        f"services:\n  batfish:\n    image: batfish/allinone@{DIGEST}\n", encoding="utf-8"
    )
    assert cli.compose_image(path) == DIGEST
    assert cli.compose_image(cli.DEFAULT_COMPOSE_FILE).startswith("sha256:")
