# api (FastAPI)

**Purpose.** The local HTTP API that the web app calls. Phase 2 (task 7, module M5, owner Huzaifa) has the
read-only part: a health check, the list of stored results, and one stored `result.json`. Uploading a case and
running the check arrive in Phase 3.

**Mock data.** By default the API reads `api/mock_results/`, which holds one case,
`T1-INC-DEV-01/result.json`: a byte-for-byte copy of `docs/schemas/examples/result.json`
(`tests/unit/test_api_store.py` fails if they differ). It illustrates the result format and is not the output
of a real run. The list endpoint says so with `"mock_data": true`. When the example changes, copy it again.

## Run it

```sh
uv run uvicorn --factory api.app:create_app --host 127.0.0.1 --port 8000
cd web && npm run dev    # http://127.0.0.1:5173; Vite forwards /api to 127.0.0.1:8000
```

## Endpoints

| Method and path | Answer |
| --- | --- |
| `GET /api/health` | `{"status": "ok", "api_version": "1"}`; never rate limited (for container health checks) |
| `GET /api/results` | `{"case_ids": [...], "mock_data": bool}`: case folders that hold a regular `result.json`, sorted, at most 1000 |
| `GET /api/results/{case_id}` | the stored result, validated with `changetwin.schema.load_result` (ADR 0004) |
| `GET /api/openapi.json` | the OpenAPI document (the interactive `/docs` and `/redoc` pages are off) |

Every error has one shape, `{"error": {"code": "...", "message": "..."}}`, with a message for the user and
never a stack trace. The details go to the server log.

| Status | `code` | When |
| --- | --- | --- |
| 400 | `bad_request` | the case id does not match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`, or the `Content-Length` header is invalid |
| 400 | `bad_host` | the `Host` header is not an allowed host (DNS rebinding defence) |
| 404 | `not_found` | no stored result for the case, or no such path |
| 405 | `method_not_allowed` | anything but GET: the API is read-only |
| 413 | `body_too_large` | the request body is over the limit |
| 429 | `rate_limited` | too many requests from this client; `Retry-After` says how long to wait |
| 500 | `invalid_stored_result` | the stored file is not a valid result or names another case |
| 500 | `internal_error` | an unexpected error (logged with its traceback) |
| 504 | `timeout` | the request took longer than the time limit |

## Results folder layout

```text
<results_dir>/<case_id>/result.json
```

The case id comes from the URL and is untrusted. Before a file is opened, the id must match the pattern; the
case folder and the file must not be symlinks or junctions; and the resolved file must sit directly in
`<results_dir>/<case_id>/` (threat model C13, C14). A symlinked results folder is not read at all.

## Settings (`api/settings.py`)

A frozen Pydantic model. Each field can be set with an environment variable `CHANGETWIN_API_<FIELD>`. No
setting is a secret and no `.env` file is read.

| Field | Default | Meaning |
| --- | --- | --- |
| `results_dir` | `api/mock_results` | where the stored results are |
| `web_origin` | `http://127.0.0.1:5173` | the only CORS origin; must be a loopback `http(s)` origin |
| `allowed_hosts` | `127.0.0.1,localhost,api` | accepted `Host` names (comma-separated in the variable) |
| `rate_limit_requests` / `rate_limit_window_seconds` | 120 / 60 | requests per client per window |
| `max_body_bytes` | 16384 | largest request body (the read-only API expects none) |
| `request_timeout_seconds` | 10 | time limit per request |
| `max_listed_cases` | 1000 | most cases the list returns |

An unknown `CHANGETWIN_API_*` variable or an invalid value stops the start-up with `SettingsError`, which
names the variable but not its value.

## Security controls (threat model)

Middleware order, outermost first: security headers, error shield, Host check, CORS, rate limit, body size,
time limit. So 413, 429, 500 and 504 answers carry the security headers too.

| Control | Where | Tests |
| --- | --- | --- |
| C13, C14 path parameters | `store.py`, the `CaseId` path type in `app.py` | `test_api_store.py`, `test_api_app.py` (25 traversal variants, symlinks, Hypothesis) |
| C21 CORS: one local origin, GET only, no credentials | `app.py` | `test_api_app.py` |
| C43 no stack traces | `ErrorShieldMiddleware`, exception handlers | forced error in `test_api_app.py`, `test_api_middleware.py` |
| C44 rate limit, body size, time limit | `RateLimitMiddleware`, `BodySizeLimitMiddleware`, `TimeoutMiddleware` | `test_api_middleware.py`, `test_api_app.py` |
| C61 security headers | `SecurityHeadersMiddleware` | `test_api_app.py`, `test_api_middleware.py` |
| C62 Host allow-list | `HostCheckMiddleware` | `test_api_middleware.py`, `test_api_app.py` |

**Why an in-process rate limiter.** The API is one process bound to `127.0.0.1` with one user (ADR 0003). A
sliding window in memory (`RateLimiter`, about forty lines, tested with a fake clock) is enough. The usual
library, `slowapi`, would add two more dependencies (`slowapi` and `limits`) to pin and audit for the same
behaviour.

**Import boundary.** `api/` imports only `changetwin.schema` and `changetwin.errors` from the engine, never
engine internals, and never `ml/`, `tools/` or `pybatfish`; `changetwin/` never imports `api/`
(`tests/unit/test_architecture.py`).

## Modules

| File | Public names |
| --- | --- |
| `__init__.py` | `API_VERSION` |
| `app.py` | `create_app`, `HEALTH_PATH` |
| `settings.py` | `Settings`, `SettingsError`, `DEFAULT_RESULTS_DIR` |
| `store.py` | `ResultStore`, `InvalidCaseIdError`, `ResultNotFoundError`, `StoredResultError` |
| `middleware.py` | the six middleware classes, `RateLimiter`, `SECURITY_HEADERS` |
| `responses.py` | `HealthResponse`, `ResultList`, `ErrorResponse`, `error_bytes`, `send_error` |

Example:

```python
from fastapi.testclient import TestClient
from api.app import create_app
from api.settings import Settings

client = TestClient(create_app(Settings()), base_url="http://127.0.0.1:8000")
client.get("/api/results").json()  # {"case_ids": ["T1-INC-DEV-01"], "mock_data": True}
```
