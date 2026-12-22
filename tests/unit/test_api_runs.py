"""Functional and abuse tests for the upload and run endpoints (Phase 3 task 9, decision D2).

The app runs with a fake runner (no Batfish, no child process), so every request passes the full
middleware stack. Covered:

- the happy path: upload a demo pair, get 202 and a run id, poll the result;
- every upload rule through HTTP (oversize, too many entries, zip bombs, zip slip, absolute path,
  symlink entry, wrong extension, outside ``configs/``, duplicate names) and malformed forms;
- out-of-scope diffs answered with issue #5's helpful message;
- one run at a time: a second upload gets 409 with ``Retry-After``, also when many arrive at once;
- id-checked results: bad ids, unknown ids, random 128-bit ids;
- error bodies with no traceback and no server path; rate limits still apply; no fix endpoint.
"""

from __future__ import annotations

import io
import stat
import threading
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import api.app as app_module
import api.runner as runner_module
from api.app import UPLOAD_PREFIX, create_app
from api.jobs import RunJob, RunOutcome, RunState
from api.settings import Settings
from api.upload import MAX_ENTRIES, MAX_UPLOAD_BYTES
from changetwin.errors import SchemaError
from changetwin.schema import Workflow, is_valid_identifier, load_result

ROOT = Path(__file__).parents[2]
DEMO = ROOT / "cases" / "demo" / "case1"
EXAMPLE = ROOT / "docs" / "schemas" / "examples" / "result.json"
BASE_URL = "http://127.0.0.1:8000"
WEB_ORIGIN = "http://127.0.0.1:5173"
WAIT = 10.0
MIB = 1024 * 1024
RUN_ID_CHARS = 32
CONTENDERS = 8


class FakeRunner:
    """Records each job, optionally waits for the test, and reports a fixed outcome."""

    def __init__(self, outcome: RunOutcome | None = None, gated: bool = False) -> None:
        self.jobs: list[RunJob] = []
        self.seen_files: list[list[str]] = []
        self.gate = threading.Event()
        if not gated:
            self.gate.set()
        example = load_result(EXAMPLE)
        self.outcome = outcome or RunOutcome(
            RunState.DONE, None, {workflow: example for workflow in Workflow}
        )

    def __call__(self, job: RunJob) -> RunOutcome:
        self.jobs.append(job)
        self.seen_files.append(
            sorted(p.relative_to(job.case_dir).as_posix() for p in job.case_dir.rglob("*"))
        )
        assert self.gate.wait(WAIT)
        return self.outcome


def configs_zip(folder: Path, extra: list[tuple[str, bytes]] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            archive.writestr(f"configs/{path.name}", path.read_bytes())
        for name, data in extra or []:
            archive.writestr(name, data)
    return buffer.getvalue()


OLD_ZIP = configs_zip(DEMO / "old" / "configs")
NEW_ZIP = configs_zip(DEMO / "new" / "configs")


def entries_zip(entries: list[tuple[str | zipfile.ZipInfo, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def files(old: bytes = OLD_ZIP, new: bytes = NEW_ZIP) -> dict[str, tuple[str, bytes, str]]:
    return {
        "old": ("old.zip", old, "application/zip"),
        "new": ("new.zip", new, "application/zip"),
    }


def make_client(
    tmp_path: Path, runner: FakeRunner | None = None, **overrides: object
) -> tuple[TestClient, FakeRunner]:
    fake = runner or FakeRunner()
    values: dict[str, object] = {
        "runs_dir": tmp_path / "runs",
        "batfish_image": "sha256:" + "a" * 64,
        "git_commit": "abcdef0",
        "rate_limit_requests": 10_000,
    }
    settings = Settings.model_validate(values | overrides)
    app = create_app(settings, runner=fake)
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=False), fake


@pytest.fixture
def client_and_runner(tmp_path: Path) -> Iterator[tuple[TestClient, FakeRunner]]:
    client, fake = make_client(tmp_path)
    yield client, fake
    fake.gate.set()


def wait_done(client: TestClient, run_id: str) -> dict[str, object]:
    manager = client.app.state.run_manager  # type: ignore[attr-defined]
    assert manager.wait(run_id, WAIT)
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code == HTTPStatus.OK
    body: dict[str, object] = response.json()
    return body


def error_of(response: object) -> tuple[str, str]:
    body = response.json()  # type: ignore[attr-defined]
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    text = response.text  # type: ignore[attr-defined]
    assert "Traceback" not in text
    assert 'File "' not in text
    return body["error"]["code"], body["error"]["message"]


# ---------------------------------------------------------------- happy path


def test_networks_lists_the_three_labs(client_and_runner: tuple[TestClient, FakeRunner]) -> None:
    client, _ = client_and_runner
    response = client.get("/api/networks")
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"networks": ["T1", "T2", "T3"]}


def test_upload_runs_in_the_background_and_the_result_is_polled(
    client_and_runner: tuple[TestClient, FakeRunner], tmp_path: Path
) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    body = response.json()
    run_id = body["run_id"]
    assert is_valid_identifier(run_id)
    assert len(run_id) == RUN_ID_CHARS
    assert body == {
        "run_id": run_id,
        "network": "T1",
        "state": "running",
        "status_url": f"/api/runs/{run_id}",
    }
    done = wait_done(client, run_id)
    assert done["state"] == "done"
    assert done["message"] is None
    results = done["results"]
    assert isinstance(results, dict)
    assert set(results) == {"batfish_only", "any_warning", "changetwin"}
    (job,) = fake.jobs
    assert job.run_id == run_id
    assert job.network == "T1"
    assert "old/configs/core.cfg" in fake.seen_files[0]
    assert "new/configs/core.cfg" not in fake.seen_files[0]  # demo case 1 leaves core.cfg out
    assert {"inventory_old.json", "inventory_new.json", "rules.yaml"} <= set(fake.seen_files[0])
    assert not (tmp_path / "runs" / run_id).exists()  # the working folder is deleted after the run


def test_failed_and_timed_out_runs_say_why(tmp_path: Path) -> None:
    for state, message in [
        (RunState.FAILED, "Batfish is not available: refused."),
        (RunState.TIMED_OUT, "The check took longer than 900 seconds and was stopped."),
    ]:
        client, _ = make_client(tmp_path / state.value, FakeRunner(RunOutcome(state, message)))
        run_id = client.post(UPLOAD_PREFIX + "T1", files=files()).json()["run_id"]
        done = wait_done(client, run_id)
        assert (done["state"], done["message"], done["results"]) == (state.value, message, None)


def test_running_state_is_reported(client_and_runner: tuple[TestClient, FakeRunner]) -> None:
    client, fake = client_and_runner
    fake.gate.clear()
    run_id = client.post(UPLOAD_PREFIX + "T1", files=files()).json()["run_id"]
    body = client.get(f"/api/runs/{run_id}").json()
    assert (body["state"], body["results"], body["message"]) == ("running", None, None)
    fake.gate.set()
    assert wait_done(client, run_id)["state"] == "done"


# ---------------------------------------------------------------- one run at a time (D2)


def test_second_upload_while_running_gets_409(tmp_path: Path) -> None:
    fake = FakeRunner(gated=True)
    client, _ = make_client(tmp_path, fake)
    first = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert first.status_code == HTTPStatus.ACCEPTED
    second = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert second.status_code == HTTPStatus.CONFLICT
    code, message = error_of(second)
    assert code == "busy"
    assert "one runs at a time" in message
    assert second.headers["retry-after"] == "30"
    fake.gate.set()
    wait_done(client, first.json()["run_id"])
    third = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert third.status_code == HTTPStatus.ACCEPTED
    wait_done(client, third.json()["run_id"])


def test_simultaneous_uploads_start_exactly_one_run(tmp_path: Path) -> None:
    fake = FakeRunner(gated=True)
    client, _ = make_client(tmp_path, fake)

    def post() -> int:
        return client.post(UPLOAD_PREFIX + "T1", files=files()).status_code

    with ThreadPoolExecutor(max_workers=CONTENDERS) as pool:
        statuses = list(pool.map(lambda _: post(), range(CONTENDERS)))
    assert statuses.count(HTTPStatus.ACCEPTED) == 1
    assert statuses.count(HTTPStatus.CONFLICT) == CONTENDERS - 1
    fake.gate.set()
    assert len(fake.jobs) == 1


def test_a_refused_upload_frees_the_slot(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    bad = client.post(UPLOAD_PREFIX + "T1", files=files(new=b"not a zip"))
    assert bad.status_code == HTTPStatus.BAD_REQUEST
    good = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert good.status_code == HTTPStatus.ACCEPTED


# ---------------------------------------------------------------- upload rules through HTTP


def symlink_entry() -> zipfile.ZipInfo:
    item = zipfile.ZipInfo("configs/edge.cfg")
    item.external_attr = (stat.S_IFLNK | 0o777) << 16
    return item


@pytest.mark.parametrize(
    ("entries", "words"),
    [
        ([("configs/../../evil.cfg", b"x")], "'..' is not allowed"),
        ([("/etc/evil.cfg", b"x")], "absolute paths"),
        ([(symlink_entry(), b"/etc/passwd")], "a symlink"),
        ([("configs/edge.exe", b"x")], "only .cfg and .txt"),
        ([("edge.cfg", b"x")], "directly in configs/"),
        ([("configs/edge.cfg", b"x"), ("configs/EDGE.cfg", b"y")], "appears twice"),
        ([("configs/bomb.cfg", b"\0" * (4 * MIB))], "zip bomb"),
        ([(f"configs/r{i}.cfg", b"x") for i in range(MAX_ENTRIES + 1)], "at most 200"),
    ],
    ids=["zip-slip", "absolute", "symlink", "extension", "outside", "duplicate", "bomb", "entries"],
)
def test_hostile_zips_are_refused_with_400(
    client_and_runner: tuple[TestClient, FakeRunner],
    tmp_path: Path,
    entries: list[tuple[str | zipfile.ZipInfo, bytes]],
    words: str,
) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", files=files(new=entries_zip(entries)))
    assert response.status_code == HTTPStatus.BAD_REQUEST
    code, message = error_of(response)
    assert code == "upload_rejected"
    assert message.startswith("New zip: ")
    assert words in message
    assert str(tmp_path) not in message
    assert not fake.jobs
    assert not (tmp_path / "evil.cfg").exists()
    assert list((tmp_path / "runs").iterdir()) == []  # the run folder was deleted again


def test_zip_file_over_20_mib_is_413(client_and_runner: tuple[TestClient, FakeRunner]) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", files=files(old=b"0" * (MAX_UPLOAD_BYTES + 1)))
    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert error_of(response) == ("file_too_large", "The old zip is larger than 20 MiB.")
    assert not fake.jobs


def test_request_over_the_upload_limit_is_413_before_parsing(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    big = b"0" * (MAX_UPLOAD_BYTES + MIB)
    response = client.post(UPLOAD_PREFIX + "T1", files=files(old=big, new=big))
    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert error_of(response)[0] == "body_too_large"


def test_other_endpoints_keep_the_small_body_limit(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    response = client.post("/api/runs/abc", content=b"x" * 20_000)
    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE


@pytest.mark.parametrize(
    "send",
    [
        {"data": {"old": "x", "new": "y"}},
        {"files": {"old": ("old.zip", OLD_ZIP, "application/zip")}},
        {"files": {**files(), "extra": ("x.zip", OLD_ZIP, "application/zip")}},
        {"files": files(), "data": {"note": "hello"}},
        {"files": [("old", ("a.zip", OLD_ZIP)), ("old", ("b.zip", OLD_ZIP))]},
        {"content": b"raw bytes", "headers": {"content-type": "application/zip"}},
        {
            "content": b"--x\r\nbroken",
            "headers": {"content-type": "multipart/form-data; boundary=x"},
        },
    ],
    ids=["fields", "missing", "three", "extra-field", "same-twice", "raw", "broken"],
)
def test_malformed_forms_are_refused(
    client_and_runner: tuple[TestClient, FakeRunner], send: dict[str, object]
) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", **send)  # type: ignore[arg-type]
    assert response.status_code == HTTPStatus.BAD_REQUEST
    code, message = error_of(response)
    assert code == "upload_rejected"
    assert "'old' and 'new'" in message
    assert not fake.jobs


# ---------------------------------------------------------------- out of scope (issue #5)


def test_unchanged_configs_get_the_helpful_out_of_scope_error(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", files=files(new=OLD_ZIP))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert error_of(response) == (
        "out_of_scope",
        "This change cannot be checked: the old and new configs have no differences.",
    )
    assert not fake.jobs


def test_nat_change_gets_the_helpful_out_of_scope_error(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    folder = DEMO / "old" / "configs"
    edge = (folder / "edge.cfg").read_text(encoding="utf-8")
    nat = edge.replace(
        "hostname edge", "hostname edge\nip nat inside source list 1 interface Gi0/0", 1
    )
    entries: list[tuple[str | zipfile.ZipInfo, bytes]] = [
        (f"configs/{p.name}", p.read_bytes())
        for p in sorted(folder.iterdir())
        if p.name != "edge.cfg"
    ]
    entries.append(("configs/edge.cfg", nat.encode("utf-8")))
    response = client.post(UPLOAD_PREFIX + "T1", files=files(new=entries_zip(entries)))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    code, message = error_of(response)
    assert code == "out_of_scope"
    assert "Only ACL changes, static routes and OSPF are in scope" in message
    assert "NAT is out of scope" in message
    assert "list 1 interface" not in message  # config text is not repeated beyond the keyword


def test_invalid_case_for_another_reason_is_422(
    client_and_runner: tuple[TestClient, FakeRunner], monkeypatch: pytest.MonkeyPatch
) -> None:
    def invalid(folder: Path, *, base: Path) -> None:
        msg = "inventory_old.json: link device 'core2' is not in devices"
        raise SchemaError(msg)

    monkeypatch.setattr(runner_module, "load_case_folder", invalid)
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert error_of(response) == (
        "invalid_upload",
        "The upload cannot be checked: inventory_old.json: link device 'core2' is not in devices.",
    )
    assert not fake.jobs


# ---------------------------------------------------------------- ids, networks, configuration


@pytest.mark.parametrize("network", ["T9", "networks", "t1x"])
def test_unknown_network_is_404(
    client_and_runner: tuple[TestClient, FakeRunner], network: str
) -> None:
    client, _ = client_and_runner
    response = client.post(UPLOAD_PREFIX + network, files=files())
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert error_of(response)[0] == "not_found"


@pytest.mark.parametrize("network", ["..%2fT1", "%2e%2e", "-T1", "T1%00", "a" * 65, "T%5c1"])
def test_bad_network_id_is_400_or_404(
    client_and_runner: tuple[TestClient, FakeRunner], network: str
) -> None:
    client, fake = client_and_runner
    response = client.post(UPLOAD_PREFIX + network, files=files())
    assert response.status_code in {HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND}
    error_of(response)
    assert not fake.jobs


@pytest.mark.parametrize("run_id", ["..%2f..%2fetc", "-x", "a" * 65, "x%00", "%2e%2e"])
def test_bad_run_id_is_400_or_404(
    client_and_runner: tuple[TestClient, FakeRunner], run_id: str
) -> None:
    client, _ = client_and_runner
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code in {HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND}
    _, message = error_of(response)
    if response.status_code == HTTPStatus.BAD_REQUEST:
        assert message.startswith("The id in the address must be")


def test_unknown_run_id_is_404(client_and_runner: tuple[TestClient, FakeRunner]) -> None:
    client, _ = client_and_runner
    response = client.get("/api/runs/" + "0" * 32)
    assert response.status_code == HTTPStatus.NOT_FOUND
    code, message = error_of(response)
    assert code == "not_found"
    assert message.startswith("There is no run with this id.")


def test_without_an_image_digest_uploads_are_503(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "resolve_image", lambda configured: None)
    client, fake = make_client(tmp_path)
    response = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert error_of(response)[0] == "not_configured"
    assert not fake.jobs


def test_default_runner_and_runs_folder_are_built(tmp_path: Path) -> None:
    app = create_app(Settings(batfish_image="sha256:" + "b" * 64, git_commit="abc1234"))
    client = TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)
    response = client.post(UPLOAD_PREFIX + "T1", files=files(new=OLD_ZIP))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY  # checked before any run


def test_rate_limit_still_applies_to_uploads(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path, rate_limit_requests=1)
    first = client.post(UPLOAD_PREFIX + "T1", files=files(new=OLD_ZIP))
    assert first.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    second = client.post(UPLOAD_PREFIX + "T1", files=files())
    assert second.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert error_of(second)[0] == "rate_limited"


def test_upload_answers_carry_the_security_headers(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    for response in (
        client.post(UPLOAD_PREFIX + "T1", files=files(new=OLD_ZIP)),
        client.get("/api/runs/" + "0" * 32),
    ):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "no-store"


def test_cors_allows_post_from_the_web_origin_only(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    allowed = client.options(
        UPLOAD_PREFIX + "T1",
        headers={"Origin": WEB_ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    assert allowed.status_code == HTTPStatus.OK
    refused = client.options(
        UPLOAD_PREFIX + "T1",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in refused.headers


def test_no_endpoint_applies_a_fix(client_and_runner: tuple[TestClient, FakeRunner]) -> None:
    client, _ = client_and_runner
    routes = [route for route in client.app.routes if isinstance(route, APIRoute)]  # type: ignore[attr-defined]
    writes = {route.path for route in routes if (route.methods or set()) - {"GET", "HEAD"}}
    assert writes == {UPLOAD_PREFIX + "{network}"}
    for route in routes:
        assert "fix" not in route.path.lower()
        assert "apply" not in route.path.lower()
        assert (route.methods or set()) <= {"GET", "HEAD", "POST"}


def test_openapi_documents_the_upload_form(
    client_and_runner: tuple[TestClient, FakeRunner],
) -> None:
    client, _ = client_and_runner
    spec = client.get("/api/openapi.json").json()
    upload = spec["paths"][UPLOAD_PREFIX + "{network}"]["post"]
    schema = upload["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["old", "new"]
    assert {"202", "400", "409", "413", "422"} <= set(upload["responses"])
    assert "/api/runs/{run_id}" in spec["paths"]
