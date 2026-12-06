"""Functional and OWASP API Top 10 style tests for the read-only API (Phase 2 task 7).

The app is built with :func:`api.app.create_app` and driven through Starlette's ``TestClient``,
so every request passes the full middleware stack. The security tests cover:

- API1/API5 (object and function level access): path traversal variants, bad ids, symlinks, the
  read-only method set;
- API4 (resource consumption): oversized bodies, the rate limit (429), the time limit (504);
- API8 (security misconfiguration): CORS refused for other origins, security headers on every
  response, no stack trace on an error, a Host allow-list against DNS rebinding.
"""

import asyncio
import json
import logging
import shutil
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from api.app import HEALTH_PATH, create_app
from api.middleware import SECURITY_HEADERS
from api.settings import DEFAULT_RESULTS_DIR, Settings
from changetwin.schema import is_valid_identifier

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "docs" / "schemas" / "examples" / "result.json"
EXAMPLE_ID = "T1-INC-DEV-01"
BASE_URL = "http://127.0.0.1:8000"
WEB_ORIGIN = "http://127.0.0.1:5173"
OUTSIDE_MARKER = "SECRET-OUTSIDE-THE-RESULTS-FOLDER"


def client_for(settings: Settings | None = None) -> TestClient:
    """A test client for a fresh app; server exceptions become responses, as in production."""
    app = create_app(settings or Settings(rate_limit_requests=10_000))
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)


@pytest.fixture
def results(tmp_path: Path) -> Path:
    """A results folder with the example, next to a secret file a traversal would try to read."""
    folder = tmp_path / "results"
    (folder / EXAMPLE_ID).mkdir(parents=True)
    shutil.copyfile(EXAMPLE, folder / EXAMPLE_ID / "result.json")
    secret = tmp_path / "secret"
    secret.mkdir()
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["case_id"] = "secret"
    (secret / "result.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "passwd").write_text(OUTSIDE_MARKER, encoding="utf-8")
    (secret / "notes.txt").write_text(OUTSIDE_MARKER, encoding="utf-8")
    return folder


@pytest.fixture
def client(results: Path) -> TestClient:
    return client_for(Settings(results_dir=results, rate_limit_requests=10_000))


def error_code(response_json: object) -> str:
    assert isinstance(response_json, dict)
    error = response_json["error"]
    assert isinstance(error, dict)
    assert set(error) == {"code", "message"}
    code = error["code"]
    assert isinstance(code, str)
    return code


# ---------------------------------------------------------------- functional


def test_health() -> None:
    response = client_for().get(HEALTH_PATH)
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok", "api_version": "1"}


def test_list_mock_results() -> None:
    response = client_for().get("/api/results")
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"case_ids": [EXAMPLE_ID], "mock_data": True}


def test_list_from_another_folder_is_not_mock_data(client: TestClient) -> None:
    assert client.get("/api/results").json() == {"case_ids": [EXAMPLE_ID], "mock_data": False}


def test_get_result_returns_the_stored_file_unchanged() -> None:
    response = client_for().get(f"/api/results/{EXAMPLE_ID}")
    assert response.status_code == HTTPStatus.OK
    assert response.headers["content-type"] == "application/json"
    assert response.json() == json.loads(EXAMPLE.read_text(encoding="utf-8"))


def test_unknown_case_is_404_with_a_helpful_message(client: TestClient) -> None:
    response = client.get("/api/results/no-such-case")
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json() == {
        "error": {"code": "not_found", "message": "No stored result for case no-such-case."}
    }


@pytest.mark.parametrize("path", ["/api/nothing-here", "/api/results/", "/"])
def test_not_found_message_keeps_the_case_of_the_id(client: TestClient) -> None:
    response = client.get("/api/results/T9-Missing")
    assert response.json()["error"]["message"] == "No stored result for case T9-Missing."


def test_unknown_path_is_404_json(client: TestClient, path: str) -> None:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert error_code(response.json()) == "not_found"


def test_invalid_stored_result_is_500_without_details(
    results: Path, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    (results / "broken").mkdir()
    (results / "broken" / "result.json").write_text('{"case_id": 1}', encoding="utf-8")
    response = client.get("/api/results/broken")
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    body = response.json()
    assert error_code(body) == "invalid_stored_result"
    assert str(results) not in response.text
    assert "Traceback" not in response.text
    assert "stored result refused" in caplog.text


def test_openapi_document_is_served_and_interactive_docs_are_off() -> None:
    client = client_for()
    assert client.get("/api/openapi.json").status_code == HTTPStatus.OK
    assert client.get("/docs").status_code == HTTPStatus.NOT_FOUND
    assert client.get("/redoc").status_code == HTTPStatus.NOT_FOUND


def test_create_app_reads_the_environment(results: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHANGETWIN_API_RESULTS_DIR", str(results))
    client = TestClient(create_app(), base_url=BASE_URL)
    assert client.get("/api/results").json()["mock_data"] is False


def test_default_results_dir_is_the_mock_folder() -> None:
    assert DEFAULT_RESULTS_DIR.name == "mock_results"
    assert (DEFAULT_RESULTS_DIR / EXAMPLE_ID / "result.json").is_file()


# ---------------------------------------------------------------- API1/API5: traversal and ids

TRAVERSAL_PATHS = [
    "/api/results/..",
    "/api/results/%2e%2e",
    "/api/results/%2E%2E%2Fsecret",
    "/api/results/..%2Fsecret",
    "/api/results/..%2F..%2Fpasswd",
    "/api/results/..%5Csecret",
    "/api/results/%2e%2e%5c%2e%2e%5cpasswd",
    "/api/results/%252e%252e%252fsecret",
    "/api/results/....%2F%2Fsecret",
    "/api/results/%2Fetc%2Fpasswd",
    "/api/results//etc/passwd",
    "/api/results/C:%5CWindows%5Cwin.ini",
    "/api/results/secret%00",
    "/api/results/secret%0A",
    "/api/results/%C0%AE%C0%AE%2Fsecret",
    "/api/results/%EF%BC%8E%EF%BC%8E%EF%BC%8Fsecret",
    "/api/results/~root",
    "/api/results/.hidden",
    "/api/results/-leading-dash",
    "/api/results/_leading_underscore",
    "/api/results/with%20space",
    "/api/results/" + "a" * 65,
    "/api/results/" + EXAMPLE_ID + "/..%2F..%2Fsecret",
    "/api/results/" + EXAMPLE_ID + "/result.json",
    "/api/../secret/notes.txt",
]


@pytest.mark.parametrize("path", TRAVERSAL_PATHS)
def test_path_traversal_and_bad_ids_never_reach_a_file(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code in {400, 404}, response.text
    assert error_code(response.json()) in {"bad_request", "not_found"}
    assert OUTSIDE_MARKER not in response.text
    assert '"case_id":"secret"' not in response.text.replace(" ", "")


def test_a_valid_id_outside_the_folder_is_not_found(client: TestClient) -> None:
    # "secret" matches the id pattern, but it is a sibling of the results folder, not inside it.
    assert client.get("/api/results/secret").status_code == HTTPStatus.NOT_FOUND


def test_bad_id_message_explains_the_pattern_without_echoing_input(client: TestClient) -> None:
    response = client.get("/api/results/%3Cscript%3E")
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert "<script>" not in response.text
    assert "starting with a letter or digit" in response.json()["error"]["message"]


def test_symlinked_case_folder_is_not_served(results: Path, client: TestClient) -> None:
    (results / "linked").symlink_to(results.parent / "secret", target_is_directory=True)
    assert client.get("/api/results/linked").status_code == HTTPStatus.NOT_FOUND
    assert client.get("/api/results").json()["case_ids"] == [EXAMPLE_ID]


MOCK_CLIENT = client_for()
"""One client for the property test below, so each example does not build a new app."""


@given(case_id=st.text(max_size=80))
def test_any_case_id_gives_200_only_for_the_stored_case(case_id: str) -> None:
    client = MOCK_CLIENT
    response = client.get("/api/results/" + quote(case_id, safe=""))
    assert response.status_code in {200, 400, 404, 405}, response.text
    assert "Traceback" not in response.text
    if response.status_code == HTTPStatus.OK:
        assert case_id == EXAMPLE_ID
    if response.status_code == HTTPStatus.BAD_REQUEST:
        assert not is_valid_identifier(case_id)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_api_is_read_only(client: TestClient, method: str) -> None:
    response = client.request(method, f"/api/results/{EXAMPLE_ID}")
    assert response.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert error_code(response.json()) == "method_not_allowed"


# ---------------------------------------------------------------- API4: resource consumption


def test_oversized_body_is_413(results: Path) -> None:
    client = client_for(Settings(results_dir=results, max_body_bytes=100))
    response = client.post("/api/results", content=b"x" * 101)
    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert error_code(response.json()) == "body_too_large"
    assert "100 bytes" in response.json()["error"]["message"]


def test_rate_limit_hit_returns_429_and_health_stays_up(results: Path) -> None:
    client = client_for(Settings(results_dir=results, rate_limit_requests=3))
    statuses = [client.get("/api/results").status_code for _ in range(4)]
    assert statuses == [200, 200, 200, 429]
    response = client.get(f"/api/results/{EXAMPLE_ID}")
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(response.headers["retry-after"]) >= 1
    assert error_code(response.json()) == "rate_limited"
    for header, value in SECURITY_HEADERS:
        assert response.headers[header.decode()] == value.decode()
    assert client.get(HEALTH_PATH).status_code == HTTPStatus.OK


def test_rate_limited_answer_is_readable_by_the_web_origin(results: Path) -> None:
    client = client_for(Settings(results_dir=results, rate_limit_requests=1))
    client.get("/api/results")
    response = client.get("/api/results", headers={"Origin": WEB_ORIGIN})
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert response.headers["access-control-allow-origin"] == WEB_ORIGIN


def test_slow_request_is_stopped_with_504(results: Path) -> None:
    app = create_app(Settings(results_dir=results, request_timeout_seconds=0.05))

    async def slow() -> dict[str, str]:
        await asyncio.sleep(5)
        return {}  # pragma: no cover - never reached

    app.add_api_route("/api/test-slow", slow)
    response = TestClient(app, base_url=BASE_URL).get("/api/test-slow")
    assert response.status_code == HTTPStatus.GATEWAY_TIMEOUT
    assert error_code(response.json()) == "timeout"


# ---------------------------------------------------------------- API8: misconfiguration


def forced_error_app(results: Path) -> FastAPI:
    app = create_app(Settings(results_dir=results))

    def broken() -> None:
        raise RuntimeError("secret detail at /srv/changetwin/api/store.py line 42")

    app.add_api_route("/api/test-broken", broken)
    return app


def test_forced_error_has_no_stack_trace_and_is_logged(
    results: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = TestClient(forced_error_app(results), base_url=BASE_URL, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR):
        response = client.get("/api/test-broken")
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert response.headers["content-type"] == "application/json"
    assert error_code(response.json()) == "internal_error"
    for leak in ("Traceback", "RuntimeError", "secret", "/srv/", "store.py", 'File "'):
        assert leak not in response.text
    for header, value in SECURITY_HEADERS:
        assert response.headers[header.decode()] == value.decode()
    assert "secret detail" in caplog.text
    assert "Traceback" in caplog.text


@pytest.mark.parametrize(
    "path",
    [HEALTH_PATH, "/api/results", f"/api/results/{EXAMPLE_ID}", "/missing", "/api/results/.."],
)
def test_security_headers_on_every_response(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_cors_allows_the_local_web_origin(client: TestClient) -> None:
    response = client.get("/api/results", headers={"Origin": WEB_ORIGIN})
    assert response.headers["access-control-allow-origin"] == WEB_ORIGIN
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example",
        "http://127.0.0.1:5174",
        "http://localhost:5173",
        "https://127.0.0.1:5173",
        "null",
    ],
)
def test_cors_refuses_other_origins(client: TestClient, origin: str) -> None:
    response = client.get("/api/results", headers={"Origin": origin})
    assert "access-control-allow-origin" not in response.headers
    preflight = client.options(
        "/api/results",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == HTTPStatus.BAD_REQUEST
    assert "access-control-allow-origin" not in preflight.headers


def test_cors_preflight_refuses_write_methods(client: TestClient) -> None:
    preflight = client.options(
        "/api/results",
        headers={"Origin": WEB_ORIGIN, "Access-Control-Request-Method": "DELETE"},
    )
    assert preflight.status_code == HTTPStatus.BAD_REQUEST


def test_cors_preflight_from_the_web_origin(client: TestClient) -> None:
    preflight = client.options(
        "/api/results",
        headers={"Origin": WEB_ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == HTTPStatus.OK
    assert preflight.headers["access-control-allow-origin"] == WEB_ORIGIN


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.nip.io", "attacker.localhost"])
def test_dns_rebinding_host_is_refused(client: TestClient, host: str) -> None:
    response = client.get("/api/results", headers={"Host": host})
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert error_code(response.json()) == "bad_host"
