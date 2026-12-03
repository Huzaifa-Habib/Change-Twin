"""Unit tests for the per-run Batfish network (issue #41). They need no Batfish and no pybatfish.

``unique_network_name`` is pure. ``temporary_network`` and ``fetch_parse_status`` are tested with a
fake session; the two pybatfish modules they import are replaced by small stand-ins in
``sys.modules``, so the tests run in ``nox -s tests``, where pybatfish is not installed.
"""

from __future__ import annotations

import logging
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tools.batfish_smoke import (
    NETWORK_PREFIX,
    NETWORK_SUFFIX_LENGTH,
    NetworkNameError,
    fetch_parse_status,
    temporary_network,
    unique_network_name,
)

NAME_RE = re.compile(r"^changetwin-smoke-[0-9a-f]{12}$")
VALID_PREFIX = st.from_regex(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,47}\Z")


class FakeBatfishError(Exception):
    """Stands in for ``pybatfish.exception.BatfishException``."""


class FakeSession:
    """Records the network calls a pybatfish ``Session`` would receive."""

    def __init__(self, delete_error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.network: str | None = None
        self.delete_error = delete_error

    def set_network(self, name: str) -> str:
        self.calls.append(("set", name))
        self.network = name
        return name

    def delete_network(self, name: str) -> None:
        self.calls.append(("delete", name))
        if self.delete_error is not None:
            raise self.delete_error


@pytest.fixture
def fake_pybatfish(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """Install stand-ins for the pybatfish modules that the code under test imports."""
    root = types.ModuleType("pybatfish")
    exception = types.ModuleType("pybatfish.exception")
    exception.BatfishException = FakeBatfishError  # type: ignore[attr-defined]
    client = types.ModuleType("pybatfish.client")
    session_module = types.ModuleType("pybatfish.client.session")
    monkeypatch.setitem(sys.modules, "pybatfish", root)
    monkeypatch.setitem(sys.modules, "pybatfish.exception", exception)
    monkeypatch.setitem(sys.modules, "pybatfish.client", client)
    monkeypatch.setitem(sys.modules, "pybatfish.client.session", session_module)
    return session_module


# ------------------------------------------------------------------ unique_network_name


def test_name_is_prefix_dash_twelve_hex_digits() -> None:
    assert NAME_RE.fullmatch(unique_network_name(NETWORK_PREFIX))


def test_names_differ_between_calls() -> None:
    count = 2000
    names = {unique_network_name("p") for _ in range(count)}
    assert len(names) == count


@given(prefix=VALID_PREFIX)
def test_valid_prefix_is_kept_and_suffixed(prefix: str) -> None:
    name = unique_network_name(prefix)
    head, _, suffix = name.rpartition("-")
    assert head == prefix
    assert re.fullmatch(rf"[0-9a-f]{{{NETWORK_SUFFIX_LENGTH}}}", suffix)
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name)


@pytest.mark.parametrize(
    "prefix",
    ["", "-lead", "_lead", "has space", "../up", "a/b", "a\\b", "x" * 49, "café", "a.b", "a\n"],
)
def test_bad_prefix_is_rejected(prefix: str) -> None:
    with pytest.raises(NetworkNameError, match="network prefix"):
        unique_network_name(prefix)


def test_longest_prefix_is_accepted() -> None:
    assert len(unique_network_name("x" * 48)) == 48 + 1 + NETWORK_SUFFIX_LENGTH


# ------------------------------------------------------------------ temporary_network


@pytest.mark.usefixtures("fake_pybatfish")
def test_network_is_set_then_deleted() -> None:
    session = FakeSession()
    with temporary_network(session, "unit") as name:
        assert session.calls == [("set", name)]
    assert session.calls == [("set", name), ("delete", name)]
    assert name.startswith("unit-")


@pytest.mark.usefixtures("fake_pybatfish")
def test_network_is_deleted_when_the_block_fails() -> None:
    session = FakeSession()
    with pytest.raises(RuntimeError, match="boom"), temporary_network(session, "unit"):
        raise RuntimeError("boom")
    assert [call[0] for call in session.calls] == ["set", "delete"]


@pytest.mark.usefixtures("fake_pybatfish")
@pytest.mark.parametrize("error", [OSError("refused"), FakeBatfishError("bad")])
def test_delete_failure_is_logged_not_raised(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    session = FakeSession(delete_error=error)
    with caplog.at_level(logging.WARNING), temporary_network(session, "unit") as name:
        pass
    assert f"could not delete Batfish network {name}" in caplog.text


@pytest.mark.usefixtures("fake_pybatfish")
def test_delete_failure_does_not_hide_the_block_error() -> None:
    session = FakeSession(delete_error=OSError("refused"))
    with pytest.raises(RuntimeError, match="boom"), temporary_network(session, "unit"):
        raise RuntimeError("boom")


@pytest.mark.usefixtures("fake_pybatfish")
def test_unexpected_delete_error_is_not_swallowed() -> None:
    session = FakeSession(delete_error=ValueError("bug"))
    with pytest.raises(ValueError, match="bug"), temporary_network(session, "unit"):
        pass


def test_bad_prefix_creates_no_network() -> None:
    session = FakeSession()
    with pytest.raises(NetworkNameError), temporary_network(session, "bad prefix"):
        pass  # pragma: no cover - never entered
    assert session.calls == []


# ------------------------------------------------------------------ fetch_parse_status


class FakeFrame:
    """A pandas-like frame with one row."""

    def to_dict(self, orient: str) -> list[dict[str, object]]:
        assert orient == "records"
        return [{"File_Name": "configs/r1.cfg", "Status": "PASSED"}]


class FakeServiceSession(FakeSession):
    """A fake ``Session(host=..., port=...)`` whose snapshot upload can be made to fail."""

    instances: list[FakeServiceSession] = []  # noqa: RUF012 - reset by each test
    fail_upload = False

    def __init__(self, host: str, port: int) -> None:
        super().__init__()
        self.host, self.port = host, port
        FakeServiceSession.instances.append(self)
        self.q = types.SimpleNamespace(fileParseStatus=self._question)

    def init_snapshot(self, path: str, name: str, overwrite: bool) -> str:
        self.calls.append(("init", f"{self.network}/{name}"))
        if FakeServiceSession.fail_upload:
            raise OSError("400 Bad Request")
        return name

    def _question(self) -> Any:
        return types.SimpleNamespace(answer=lambda: types.SimpleNamespace(frame=FakeFrame))


@pytest.fixture
def fake_service(
    fake_pybatfish: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> type[FakeServiceSession]:
    """Make ``pybatfish.client.session.Session`` the fake service session."""
    monkeypatch.setattr(FakeServiceSession, "instances", [])
    monkeypatch.setattr(FakeServiceSession, "fail_upload", False)
    fake_pybatfish.Session = FakeServiceSession  # type: ignore[attr-defined]
    return FakeServiceSession


def test_fetch_uses_a_fresh_network_and_deletes_it(
    fake_service: type[FakeServiceSession], tmp_path: Path
) -> None:
    rows = fetch_parse_status(tmp_path, "127.0.0.1", 9996)
    assert rows == [{"File_Name": "configs/r1.cfg", "Status": "PASSED"}]
    (session,) = fake_service.instances
    (set_call, init_call, delete_call) = session.calls
    assert set_call[0] == "set" and NAME_RE.fullmatch(set_call[1])
    assert init_call == ("init", f"{set_call[1]}/smoke")
    assert delete_call == ("delete", set_call[1])


def test_two_fetches_use_different_networks(
    fake_service: type[FakeServiceSession], tmp_path: Path
) -> None:
    fetch_parse_status(tmp_path, "127.0.0.1", 9996)
    fetch_parse_status(tmp_path, "127.0.0.1", 9996)
    first, second = (session.calls[0][1] for session in fake_service.instances)
    assert first != second


def test_fetch_deletes_the_network_when_upload_fails(
    fake_service: type[FakeServiceSession], tmp_path: Path
) -> None:
    fake_service.fail_upload = True
    with pytest.raises(OSError, match="400"):
        fetch_parse_status(tmp_path, "127.0.0.1", 9996, network_prefix="unit-fail")
    (session,) = fake_service.instances
    assert [call[0] for call in session.calls] == ["set", "init", "delete"]
    assert session.calls[0][1].startswith("unit-fail-")
