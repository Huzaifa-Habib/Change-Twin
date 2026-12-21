# api (FastAPI)

**Purpose.** The local HTTP API that the web app calls (module M5, owner Huzaifa). Phase 2 task 7 built the
read-only part: a health check, the list of stored results, and one stored `result.json`. Phase 3 task 9 added
the upload of an old/new zip pair, which is checked at the boundary and then run through the pipeline against
the Batfish service in the background, one run at a time (decision D2). No endpoint applies a fix or changes a
file: every fix in a result is advice only.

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
| `GET /api/networks` | `{"networks": ["T1", "T2", "T3"]}`: the lab networks an upload can be checked against |
| `POST /api/uploads/{network}` | multipart form with exactly two files, `old` and `new` (zips); 202 `{"run_id", "network", "state": "running", "status_url"}` |
| `GET /api/runs/{run_id}` | `{"run_id", "network", "state", "message", "results"}`; `state` is `running`, `done`, `failed` or `timed_out`; `results` maps `batfish_only`, `any_warning`, `changetwin` to their result when `done` |
| `GET /api/openapi.json` | the OpenAPI document (the interactive `/docs` and `/redoc` pages are off) |

### Uploading a case

Each zip holds one snapshot: config files at `configs/<device>.cfg` (or `.txt`) and nothing else. The upload
is checked against one lab network: its `inventory.json` becomes both inventories of the case and its
`rules.yaml` the rules. In order:

1. The network must exist (`404`), the API must know the Batfish image digest (`503 not_configured`), and no
   other upload or run may hold the single slot (`409 busy`, `Retry-After: 30`).
2. The form must have exactly the two files and no other field; each file at most 20 MiB (`413
   file_too_large`); the whole request at most 41 MiB (`413 body_too_large`, before parsing).
3. Each zip is checked from its headers, then extracted into a fresh folder (`api/upload.py`, rules below).
   Any breach is `400 upload_rejected`, with a message that names the zip and the entry.
4. The case folder is validated exactly as the command line validates a case
   (`changetwin.pipeline.load_case_folder`). A change ChangeTwin cannot check (no difference, NAT, VPN, an
   unclassified command, and so on) is `422 out_of_scope` with the helpful message of issue #5; any other
   invalid case is `422 invalid_upload`.
5. Only then does the run start in the background and the answer is `202`. Poll `status_url`.

Upload rules (CLAUDE.md, threat model C03 to C12): at most 20 MiB per zip, 200 entries and 100 MiB uncompressed
per zip, 20 MiB per extracted file, no file compressed more than 200 times (zip bombs; the inflated bytes are
also counted while copying, because headers can lie); only `.cfg`/`.txt` files with plain names directly under
`configs/` (the only folder entry allowed is `configs/` itself; Windows device names are refused); no absolute
path, drive letter, backslash, `..`, empty or `.` part, or control character; no symlink or other special
entry, no encrypted entry, only the `stored` and `deflate` methods; no duplicate names, also by letter case;
every resolved target must stay inside the folder, and files are opened with exclusive create.

### Runs (decision D2)

The run happens in a `spawn` child process (`api/runner.py`), because a Python thread cannot be stopped. The
child gets only strings and writes only `result.json` files (or `error.json` with a safe message); the parent
reads each result back through `changetwin.schema.load_result` and checks it names the run. After
`run_timeout_seconds` the child is stopped and the run is `timed_out`; a stopped child cannot delete its
Batfish network, which Batfish keeps in memory until `docker compose restart batfish`. The run's working
folder is deleted when it ends. Run ids are 128-bit random hex. The last 20 finished runs are kept in memory
only, so a restart forgets them; run the API with one uvicorn worker (the slot lives in that process).

Every error has one shape, `{"error": {"code": "...", "message": "..."}}`, with a message for the user and
never a stack trace. The details go to the server log.

| Status | `code` | When |
| --- | --- | --- |
| 400 | `bad_request` | an id in the address does not match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`, or the `Content-Length` header is invalid |
| 400 | `bad_host` | the `Host` header is not an allowed host (DNS rebinding defence) |
| 400 | `upload_rejected` | the form is not exactly `old` and `new`, or a zip breaks an upload rule |
| 404 | `not_found` | no stored result, no such network, no such run (or forgotten), or no such path |
| 405 | `method_not_allowed` | a method the address does not accept (only the upload accepts POST) |
| 409 | `busy` | another upload or run holds the single slot; `Retry-After` says when to try again |
| 413 | `body_too_large` | the request body is over the limit (16 KiB; 41 MiB for the upload) |
| 413 | `file_too_large` | one zip is over 20 MiB |
| 422 | `out_of_scope` | the change cannot be checked (issue #5) |
| 422 | `invalid_upload` | the case folder built from the upload is not valid for another reason |
| 503 | `not_configured` | no Batfish image digest is configured or readable |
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
| `networks_dir` | `networks` | the lab networks an upload is checked against |
| `runs_dir` | a new temporary folder | where each run gets its fresh working folder (compose: `/tmp/changetwin-runs`) |
| `batfish_host` / `batfish_port` | `127.0.0.1` / 9996 | the Batfish service (compose: `batfish`) |
| `batfish_image` | read from `docker-compose.yml` | the `sha256:` digest written into each result |
| `git_commit` | read from `.git`, else `0000000` | the commit written into each result (`0000000` means unknown) |
| `run_timeout_seconds` | 900 | a run is stopped and reported `timed_out` after this |
| `upload_timeout_seconds` | 60 | time limit of the upload request itself (reading and checking the zips) |

An unknown `CHANGETWIN_API_*` variable or an invalid value stops the start-up with `SettingsError`, which
names the variable but not its value.

## Security controls (threat model)

Middleware order, outermost first: security headers, error shield, Host check, CORS, rate limit, body size,
time limit. So 413, 429, 500 and 504 answers carry the security headers too.

| Control | Where | Tests |
| --- | --- | --- |
| C13, C14 path parameters | `store.py`, the `CaseId` path type in `app.py` | `test_api_store.py`, `test_api_app.py` (25 traversal variants, symlinks, Hypothesis) |
| C01, C03 to C12 upload rules | `upload.py`, the form checks in `app.py`, `runner.prepare_job` | `test_api_upload.py` (abuse zips, Hypothesis), `test_api_runs.py` (the same through HTTP), `test_api_runner.py` |
| D2 one run at a time, time limit, id-checked result | `jobs.py`, `runner.ProcessRunner` | `test_api_jobs.py` (16 threads race for the slot), `test_api_runs.py` (8 simultaneous uploads), `test_api_runner.py` (a child stopped at the limit) |
| C21 CORS: one local origin, GET and POST, no credentials | `app.py` | `test_api_app.py`, `test_api_runs.py` |
| C43 no stack traces | `ErrorShieldMiddleware`, exception handlers | forced error in `test_api_app.py`, `test_api_middleware.py` |
| C44 rate limit, body size, time limit | `RateLimitMiddleware`, `BodySizeLimitMiddleware`, `TimeoutMiddleware` | `test_api_middleware.py`, `test_api_app.py` |
| C61 security headers | `SecurityHeadersMiddleware` | `test_api_app.py`, `test_api_middleware.py` |
| C62 Host allow-list | `HostCheckMiddleware` | `test_api_middleware.py`, `test_api_app.py` |

**Why an in-process rate limiter.** The API is one process bound to `127.0.0.1` with one user (ADR 0003). A
sliding window in memory (`RateLimiter`, about forty lines, tested with a fake clock) is enough. The usual
library, `slowapi`, would add two more dependencies (`slowapi` and `limits`) to pin and audit for the same
behaviour.

**Why python-multipart.** Starlette needs it to parse a multipart form; the API calls
`request.form(max_files=2, max_fields=0, max_part_size=1024)`, so a form with more files or any text field is
refused while it is parsed. Writing a multipart parser for untrusted input by hand would be riskier.

**Import boundary.** `api/` imports only `changetwin.schema` and `changetwin.errors` from the engine, never
`ml/`, `tools/` or `pybatfish`. One file, `api/runner.py`, also imports the pipeline's public entry points
(`changetwin.pipeline`, `changetwin.batfish_client.BatfishClient`, and `compose_image` and `read_git_commit`
from `changetwin.cli`), exactly as the command line runs a case. `changetwin/` never imports `api/`
(`tests/unit/test_architecture.py`).

## Modules

| File | Public names |
| --- | --- |
| `__init__.py` | `API_VERSION` |
| `app.py` | `create_app`, `HEALTH_PATH`, `UPLOAD_PREFIX` |
| `upload.py` | `extract_snapshot`, `plan_archive`, `PlannedFile`, the limit constants |
| `jobs.py` | `RunManager`, `RunJob`, `RunOutcome`, `RunRecord`, `RunState`, `Runner` |
| `runner.py` | `ProcessRunner`, `prepare_job`, `execute`, `run_in_child`, `read_outcome`, `network_dir`, `list_networks`, `resolve_image`, `resolve_commit`, `safe_message` |
| `settings.py` | `Settings`, `SettingsError`, `DEFAULT_RESULTS_DIR`, `DEFAULT_NETWORKS_DIR` |
| `store.py` | `ResultStore`, `InvalidCaseIdError`, `ResultNotFoundError`, `StoredResultError` |
| `middleware.py` | the six middleware classes, `RateLimiter`, `SECURITY_HEADERS` |
| `responses.py` | `HealthResponse`, `ResultList`, `NetworkList`, `RunAccepted`, `RunStatus`, `ErrorResponse`, `error_bytes`, `send_error` |

Example:

```python
from fastapi.testclient import TestClient
from api.app import create_app
from api.settings import Settings

client = TestClient(create_app(Settings()), base_url="http://127.0.0.1:8000")
client.get("/api/results").json()  # {"case_ids": ["T1-INC-DEV-01"], "mock_data": True}
```
