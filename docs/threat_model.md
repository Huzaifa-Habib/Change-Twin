# ChangeTwin threat model

**Last updated:** 22 Dec 2026 (Phase 3 task 5: C20, C22 to C30 implemented for the full compose stack; C40 covers the app images); 21 Dec 2026 (C40: Batfish image bump and 5 scoped pebble exceptions in PR #104); 10 Dec 2026 (C40: Batfish image bump in PR #83); 6 Dec 2026 (Phase 2 task 7: C13, C14, C21, C43, C44 for the read-only API; C61, C62 added; 5 Dec 2026, ADR 0013: C54 to C60 added as planned; 4 Dec 2026, Phase 1 task 9: C40 status after the Batfish image bump in PR #48 and one scoped Trivy exception; 1 Dec 2026: C40 to C42 updated and C52, C53 added for ADR 0010; Phase 0: C45 to C51 added for ADRs 0006 to 0009) · **Decision record:** ADR 0003 (local-only, single-user tool)

This document describes what ChangeTwin protects, where untrusted data enters, who we defend against, and which
controls we will build. Each row in the control table shows its status ("planned", "in progress" or
"implemented"). The status changes only when the control and its test are merged.

## 1. System summary
ChangeTwin runs on one user's machine. The user gives it the old and new configs of a fictional lab network,
an inventory, a rules file and (for dataset work) a case spec. ChangeTwin sends the configs to a local Batfish
container, applies the coverage gate, ranks confirmed FAILs with a Random Forest model, and shows a report
through a FastAPI back end and a React web app served by nginx. It never connects to real devices and never
deploys a change.

Components: the `changetwin` Python package and CLI, the FastAPI app (`api/`), the React app (`web/`) behind
nginx, the Batfish container, and the files in the repository (`networks/`, `cases/`, `results/`, `evidence/`,
`ml/model.joblib`).

## 2. Assets
| Asset | Why it matters |
|---|---|
| Correct verdicts (PASS / FAIL / UNKNOWN) and their reasons | The whole point of the tool. A wrong PASS is the worst outcome. |
| The user's machine and files outside the working folders | Must not be read, overwritten or filled up by a hostile input. |
| Repository data: networks, cases, golden files, `results/`, `evidence/` | The project's evidence; the report's numbers must be reproducible from it. |
| `ml/model.joblib` | Loading a tampered joblib file can run arbitrary code. |
| Passwords and community strings inside configs | Must not leak into evidence or report copies that are shared. |
| The build and supply chain (dependencies, images, GitHub Actions) | A compromised dependency runs with the user's rights. |

## 3. Trust boundary
The **user** and the **code in this repository** are trusted. Everything that crosses into the tool from a file
or a request is **untrusted** until it has been validated at the boundary:

```
 [ user ] ──(browser, 127.0.0.1)──> [ nginx ] ──> [ FastAPI ] ──> [ changetwin ] ──> [ Batfish ]
                                         ▲               ▲               ▲
                                 untrusted input crosses here: uploads, JSON bodies, path
                                 parameters, YAML and JSON files, config files, zips
```

The boundary is the first point where ChangeTwin code touches the data: the API request handlers and the
upload extractor, and the file loaders used by the CLI. Inside the boundary, data is a validated Pydantic object
or a file in a fresh, checked folder.

## 4. Untrusted inputs
| Input | Where it enters | Main risks |
|---|---|---|
| Uploaded config files (`.cfg`, `.txt`) | API upload, CLI paths | huge files (disk or memory exhaustion), wrong file types, embedded secrets |
| Uploaded zips | API upload | zip slip (`../` or absolute paths), symlinks, zip bombs, too many entries, duplicate names |
| YAML (`rules.yaml`, `case.yaml`) | API upload, CLI, repository | unsafe YAML tags that build arbitrary objects, malformed or out-of-range values |
| JSON (`inventory*.json`, request bodies, `result.json`) | API, CLI, repository | malformed or oversized data, unknown fields, values that break later logic |
| Path parameters (group, case id) | API routes, CLI arguments | path traversal outside the base folder |
| `ml/model.joblib` | loaded at run time | arbitrary code execution through unpickling |
| Batfish answers used by the enhancements (traces, `testFilters`, `differentialReachability`) | M2, from the local Batfish container | very large answers or slow queries from a hostile config; names inside the answers reaching the UI |
| Third-party code (Python and npm packages, container images, GitHub Actions) | install, build and CI | known vulnerabilities, tampered or moved tags |

## 5. Attacker model
ChangeTwin is a single-user local tool (ADR 0003). The attacker we defend against is **someone who controls
the content of a file the user opens**: for example a config, zip, YAML or JSON file shared by a classmate,
downloaded, or produced by a buggy script. The attacker cannot log in, cannot reach the services over the
network (they listen on `127.0.0.1` only) and cannot change the repository's code.

We also defend against **supply-chain risk**: a vulnerable or tampered dependency, image or GitHub Action.

The attacker's goals would be to write or read files outside the working folder, run code, exhaust disk or
memory, hide a problem so a risky change gets PASS, or leak secrets from configs into shared evidence.

## 6. Out of scope
- Attackers on the network. Services are not exposed beyond `127.0.0.1`.
- Multiple users, user accounts, authentication and authorisation. There are none.
- Other processes or users on the same machine that can already reach `127.0.0.1` or read the user's files.
  Accepted residual risk (ADR 0003).
- A compromised host operating system, Docker engine or browser.
- Real or live network devices. ChangeTwin never connects to them and never deploys changes.
- Cloud hosting and TLS. Hosting the tool anywhere but the local machine needs a new ADR and a new threat
  model. Rate limiting against network clients is out of scope for the same reason; the local request limits in
  control C44 protect the tool from hostile or runaway input, not from network attackers.
- Correctness bugs inside Batfish itself. We record Batfish behaviour in `docs/batfish_notes.md` and never edit
  its output, but we do not audit Batfish's code.

## 7. Controls
One row per control in the "Security rules" section of `CLAUDE.md`. "Phase" follows `docs/PHASES.md`: the phase
in which the control is built and tested. Phase 0 controls come from the tasks in `docs/phases/PHASE-0.md`.

| # | Control | Threat it addresses | Phase that implements it | Status |
|---|---|---|---|---|
| C01 | Validate every input at the boundary with Pydantic | Malformed or hostile data reaching the engine | 0 (formats: `changetwin/schema.py`, task 6); 2 (API request models); 3 (upload handling) | in progress: the four file formats done and tested (task 6; loaders cap files at 1 MiB, 100,000 values and 32 levels); API and upload models later |
| C02 | YAML only through `yaml.safe_load` | Unsafe YAML tags building arbitrary Python objects (code execution) | 0 (`schema.py` loaders, task 6) | implemented (task 6): loaders use only `yaml.safe_load`; tests reject `!!python/...` tags; `tests/unit/test_architecture.py` fails on any `yaml.load(` in `changetwin/` or `api/` |
| C03 | Uploads: at most 20 MB per file | Disk or memory exhaustion | 3 (upload with all security limits) | planned |
| C04 | Uploads: at most 200 zip entries | Resource exhaustion from zips with very many entries | 3 | planned |
| C05 | Uploads: at most 100 MB uncompressed in total | Zip bombs (small archive, huge extracted size) | 3 | planned |
| C06 | Only `.cfg`/`.txt` files under `configs/` are accepted | Unexpected file types or files written to unexpected places | 3 | planned |
| C07 | Reject absolute paths in uploads | Writing files anywhere on the disk | 3 | planned |
| C08 | Reject `..` in upload paths | Path traversal out of the target folder | 3 | planned |
| C09 | Reject symlinks in uploads | Reading or writing files outside the target folder through a link | 3 | planned |
| C10 | Reject duplicate names in uploads | One entry silently overwriting another, so the checked file is not the one the user meant | 3 | planned |
| C11 | Check every resolved path stays inside the target folder (zip slip) | Zip slip: extraction writing outside the target folder | 3 | planned |
| C12 | Extract into a fresh folder | Old or planted files mixing with the new upload | 3 | planned |
| C13 | Path parameters (group, case id) must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` | Path traversal and injection through route parameters | 2 (FastAPI routes) | implemented for the read-only API (PR #72, Phase 2 task 7): the FastAPI path parameter carries the pattern and `api/store.py` checks it again with `is_valid_identifier` before any file access; 400 with a fixed message that never echoes the input. Tests: 25 traversal and bad-id variants (encoded `..`, `%2f`, `%5c`, double encoding, overlong UTF-8, fullwidth dots, NUL, newline, 65 characters) and a Hypothesis property over any text in tests `tests/unit/test_api_app.py`, `tests/unit/test_api_store.py`, `tests/unit/test_api_middleware.py` |
| C14 | Path parameters must resolve inside the base folder | Path traversal that passes the pattern check | 2 | implemented for the read-only API (PR #72, Phase 2 task 7): the case folder and `result.json` must not be symlinks or junctions, and the resolved file must sit directly in `<results_dir>/<case_id>/`; a symlinked results folder is not read. Tests: real symlinks (folder, file, results folder) and a simulated link the symlink check misses, in `tests/unit/test_api_store.py` and `tests/unit/test_api_app.py` |
| C15 | No `shell=True` | Command injection | 0 (ruff `S` rules and bandit in `nox -s lint` and `nox -s security`, tasks 3 to 5); applies in every later phase | planned |
| C16 | No `eval`/`exec` | Code execution from data | 0 (ruff `S` rules and bandit, tasks 3 to 5); applies in every later phase | planned |
| C17 | No unpickling of untrusted data | Code execution through pickle or joblib | 0 (ruff `S` rules and bandit, tasks 3 to 5); 4 (model loading) | planned |
| C18 | `model.joblib` is loaded only from the repository | Loading a tampered model from an untrusted place | 4 (`model.joblib` saved and loaded) | planned |
| C19 | `model.joblib` SHA-256, recorded at training time, is checked before loading | Loading a tampered or replaced model | 4 (exit gate: "the model hash is checked when it loads") | planned |
| C20 | Docker Compose binds every port to `127.0.0.1` | Exposing services to the network | 0 (Batfish compose, task 7); 3 (full compose) | implemented (PR #116, Phase 3 task 5): `docker-compose.yml` publishes only Batfish (`127.0.0.1:9996`) and the web app (`127.0.0.1:5173`); the API has no published port and is reached through nginx's `/api/` proxy; the web app is on the `edge` network only, so it cannot reach Batfish. Tests: `tests/unit/test_containers.py` checks every published port, in short and long syntax, and that the API is not published; the CI `compose` job (`.github/workflows/compose.yml`) checks the running containers' published addresses |
| C21 | CORS allows only the local web origin | Other websites in the user's browser calling the local API | 2 (FastAPI app) | implemented (PR #72, Phase 2 task 7): one origin (`http://127.0.0.1:5173` by default; settings accept only a loopback origin), GET only, no credentials. Tests: other origins (other host, port, scheme, `null`) get no `Access-Control-Allow-Origin` and a refused preflight; a DELETE preflight is refused (`tests/unit/test_api_app.py`) |
| C22 | Container images pinned by digest | Moved or tampered image tags | 0 (Batfish image, task 7); 3 (app Dockerfiles and full compose) | implemented (PR #116, Phase 3 task 5): Batfish by digest in `docker-compose.yml`; the api and web images are built from `docker/api.Dockerfile` and `docker/web.Dockerfile`, whose every `FROM` (python 3.12.16-slim-trixie, uv 0.13.10, node 26.15.1-alpine3.25, nginx 1.31.11-alpine3.24) is `tag@sha256:<digest>`, read with `docker buildx imagetools inspect` on 22 Dec 2026; Dependabot watches `docker/`. Tests: `tests/unit/test_containers.py` fails on a service image or a Dockerfile base that is not pinned by digest |
| C23 | Containers run as a non-root user | Container escape or damage with root rights | 3 (Dockerfiles); 0 (whether the Batfish image can run as non-root is tested and recorded, task 7) | implemented (PR #116, Phase 3 task 5): api runs as uid 10001 (a user that owns no file in the image), web as uid 101 (the nginx image's `nginx` user; nginx.conf listens on 8080 and writes only to `/tmp`), Batfish as uid 1000; compose sets the same users. Tests: `tests/unit/test_containers.py` checks that every compose service has a non-root user and that each Dockerfile's last stage ends with a numeric non-zero `USER` equal to compose's |
| C24 | Containers use `no-new-privileges` | Privilege escalation inside a container | 0 (Batfish compose, task 7); 3 (full compose) | implemented (PR #116, Phase 3 task 5): every service has `no-new-privileges:true` and `cap_drop: [ALL]`, no `cap_add`, no `privileged`. Tests: `tests/unit/test_containers.py` |
| C25 | Containers are `read_only` where possible | A compromised process changing the container's files | 3 (full compose); 0 (tested and recorded for Batfish, task 7) | implemented (PR #116, Phase 3 task 5): all three services run with `read_only: true`; writable space is a size-capped tmpfs only (`/tmp` 64 MB for api and web; Batfish `/data` and `/tmp`); the API image is installed from `uv.lock` with no dev tools and no uv in the final stage; the web image holds only the built files and nginx. Tests: `tests/unit/test_containers.py` |
| C26 | Containers have healthchecks | Silent failures; the app using a service that is not ready | 0 (Batfish compose, task 7); 3 (full compose) | implemented (PR #116, Phase 3 task 5): healthchecks for all three services (API: `GET /api/health` answers status ok; web: nginx serves `/`; Batfish unchanged), also as `HEALTHCHECK` in both Dockerfiles; `depends_on` waits for `service_healthy` (web after api after Batfish). Tests: `tests/unit/test_containers.py`; the CI `compose` job runs `docker compose up --wait` on a fresh runner |
| C27 | nginx sends CSP `default-src 'self'` | Cross-site scripting and loading of outside content | 3 (nginx security headers) | implemented (PR #116, Phase 3 task 5): `docker/nginx.conf` sends `Content-Security-Policy: default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` with `always` (error pages too), no `unsafe-inline` or `unsafe-eval`; `/api/` responses carry the API's own `default-src 'none'` policy once (C61). Tests: `tests/unit/test_containers.py` checks the exact values and that no other location drops the inherited headers; the CI `compose` job checks each header appears exactly once with the exact value on the live web root and on `/api/health` |
| C28 | nginx sends `X-Content-Type-Options: nosniff` | MIME-type sniffing that turns data into script | 3 | implemented (PR #116, Phase 3 task 5): `X-Content-Type-Options: nosniff` on every nginx response. Tests: as C27 |
| C29 | nginx sends `Referrer-Policy: no-referrer` | Leaking local URLs to other sites | 3 | implemented (PR #116, Phase 3 task 5): `Referrer-Policy: no-referrer` on every nginx response. Tests: as C27 |
| C30 | nginx sends CSP `frame-ancestors 'none'` | Clickjacking by framing the app | 3 | implemented (PR #116, Phase 3 task 5): `frame-ancestors 'none'` in both policies, plus `X-Frame-Options: DENY` for older browsers. Tests: as C27 |
| C31 | No secrets are needed | Credentials leaking from the repository or images | 0 (design choice, ADR 0003; no `.env.example`, task 3) | planned |
| C32 | `.env` is never committed | Accidental commit of local settings or secrets | 0 (`.gitignore`, task 3) | planned |
| C33 | `gitleaks` runs in pre-commit and CI | Secrets committed by mistake | 0 (pre-commit, task 4; CI, task 5) | planned |
| C34 | Mask passwords and community strings in evidence and report copies only | Secrets from configs leaking into shared evidence or the report | 1 (`tools/evidence.py`); 2 (`secrets.py`, M1) | planned |
| C35 | Never mask files given to Batfish | A masked line creating its own parse warning and changing the verdict | 1 (`tools/evidence.py`); 2 (`secrets.py` and the pipeline) | planned |
| C36 | Supply chain: lockfiles (`uv.lock`, `package-lock.json`) | Unpinned or changed dependencies | 0 (`uv.lock`, task 3; `package-lock.json`, task 5) | planned |
| C37 | Supply chain: `pip-audit` | Known vulnerabilities in Python dependencies | 0 (`nox -s security`, task 3) | planned |
| C38 | Supply chain: `npm audit --audit-level=high` | Known vulnerabilities in npm dependencies | 0 (task 5) | planned |
| C39 | Supply chain: Dependabot | Outdated dependencies, images and Actions with known issues | 0 (`.github/dependabot.yml`, task 5) | planned |
| C40 | Supply chain: Trivy image scan | Vulnerable packages inside container images | 1 (Phase 1 task 9, ADR 0010); 3 (exit gate: no high or critical issues; the app images join the same scan) | implemented (PR #35, CI job `image-scan`: pinned Trivy 0.76.2 scans every digest in `docker-compose.yml`, read by `.github/scripts/compose-images.sh`, and fails on fixable HIGH/CRITICAL; the job self-tests that a tag-only image is rejected; local negative test on `alpine:3.10.0` exits 1). The release image's 1,290 fixable findings are gone after PR #48 moved compose to `batfish/allinone@sha256:a399e6db...` (test-2026.12.02.3951); after the 9 Dec 2026 Trivy DB update that image showed 9 fixable HIGH findings (dbus, libc), and PR #83 moved compose to `sha256:0d0fa270...` (test-2026.12.08.3965), on which the unchanged gate exits 0 (10 Dec 2026). On 21 Dec 2026 new HIGH findings in that image (shadow-utils; Go stdlib in `usr/bin/pebble`) led PR #104 to move compose to `sha256:d4e9691b...` (test-2026.12.20.3993), which fixes the ubuntu finding; the 5 Go stdlib findings in `pebble` (CVE-2026-97044, -97048, -97049, -97050, -97053) are accepted exceptions, approved by the lead, Huzaifa, in the Claude Code session on 21 Dec 2026, scoped to `pkg:golang/stdlib@v1.27.3` in `usr/bin/pebble` and expiring 2027-01-31. **One accepted exception, approved by the lead, Huzaifa, 4 Dec 2026:** CVE-2025-47273 in `.trivyignore.yaml`, scoped to `pkg:pypi/setuptools@70.3.0` only (named only in pip's vendored SBOM; installed setuptools is 84.2.1; no `package_index.py` in the image), `expired_at` 2027-01-31; rules tested by `tests/unit/test_trivyignore.py`. With it the unchanged gate exits 0 locally; without it, 1 (ADR 0010, "Findings at adoption"). **App images (PR #116, Phase 3 task 5):** the api and web images are built, not pulled, so they have no `image:` line; the CI `compose` job builds them and scans them with the same Trivy binary, flags and `.trivyignore.yaml` (`--image-src docker`). The api image (debian 13.8) had 0 findings in run 50886122308; the web image failed on busybox, busybox-binsh and ssl_client 1.37.0-r31 (9 fixable HIGH) in the newest official nginx alpine build, so `docker/web.Dockerfile` upgrades exactly those three packages with the floor `>=1.37.0-r35` (checked by a unit test) until the base image ships the fix; no ignore entry was added |
| C41 | GitHub Actions pinned to full commit SHAs | A moved or hijacked Action tag running in CI | 0 (`.github/workflows/ci.yml`, task 5); 1 (`scorecard.yml` and the new CI jobs, task 9) | implemented (PR #35: all 32 `uses:` in `.github/workflows/` are 40-hex SHAs with a version comment, checked with a grep and actionlint 1.7.12; Trivy is a binary pinned by SHA-256, not an action) |
| C42 | Least-privilege `permissions:` in GitHub Actions | A compromised CI step using broad repository rights | 0 (`permissions: contents: read`, task 5); 1 (`scorecard.yml`, task 9) | implemented for `scorecard.yml` (PR #35: `read-all` at the top level; only the Scorecard job has `security-events: write` and `id-token: write`, as the action's README requires); `ci.yml` keeps `contents: read` |
| C43 | API errors give a helpful message and never a stack trace; details go to the server log | Leaking internal paths and code details; confusing users | 2 (FastAPI app); 5 (error handling hardening) | in progress: implemented for the read-only API (PR #72, Phase 2 task 7): one JSON error shape `{"error": {"code", "message"}}` for 400, 404, 405, 413, 429, 500, 504; `ErrorShieldMiddleware` turns any unexpected exception into a 500 and logs the traceback; interactive docs (`/docs`, `/redoc`) are off. Tests: a forced error whose response has no traceback, exception name, path or file name, while the log has them (`tests/unit/test_api_app.py`, `tests/unit/test_api_middleware.py`). Phase 5 hardening still to do |
| C44 | API request limits: rate limiting per client, a maximum request body size, request timeouts, and timeouts on every Batfish call | Resource exhaustion and a hung UI from a huge or hostile request, a runaway script or browser tab calling the local API in a loop, or a Batfish analysis that never returns | 2 (FastAPI app and the Batfish client); 5 (hardening: limits tuned and tested under load) | in progress: the API part is implemented (PR #72, Phase 2 task 7, `api/middleware.py`): **rate limit** 120 requests per 60 s per client address, in-process sliding window (no extra dependency), 429 with `Retry-After`, the health check exempt; **body size** 16 KiB (declared `Content-Length` checked first, streamed bodies counted), 413, an invalid `Content-Length` 400; **request time limit** 10 s, 504. All three are typed settings (`api/settings.py`). Tests: 429 after the limit and the window sliding, 413 declared and streamed, 504 on a slow route (tests `tests/unit/test_api_app.py`, `tests/unit/test_api_store.py`, `tests/unit/test_api_middleware.py`). The Batfish-call timeouts (M2) and the Phase 5 tuning under load are still to do |
| C45 | Patched snapshot copies (fix verification, ADR 0006) are built only in a fresh folder from `tempfile.mkdtemp` under the run's work folder; every written path is resolved and checked to stay inside it; the user's files are opened read-only; the folder is deleted in a `finally` block and the Batfish snapshot is deleted after the run | Writing to or overwriting the user's configs; path traversal through device or file names; leftover copies filling the disk or Batfish's 1 GiB tmpfs | 2 (M1 patched copy, M2 verification run) | planned |
| C46 | A fix is advice only: no API endpoint, CLI command or UI action applies or deploys it, and it never changes a verdict, a gate check or a priority (ADR 0006) | A suggested edit reaching a real config or device; a fix hiding a FAIL | 2 (engine), 3 (API and web) | planned |
| C47 | Fix lines are built only from lines M1 parsed from the user's old or new config and a fixed set of edit actions; no free text, no evaluation, no shell (ADR 0006) | Injecting unexpected commands into the patched copy through crafted config text | 2 (M1, M2) | planned |
| C48 | `differentialReachability` impact query is bounded: start locations and addresses limited to the inventory's zone subnets, at most 50 listed flows, `maxTraces` once its effect is confirmed, and a cap on the answer size read from Batfish (ADR 0007) | Resource exhaustion and a huge `result.json` from a hostile or very large change | 2 (M2) | planned |
| C49 | Every extra Batfish run (fix verification, impact query) has a client-side time limit; a timeout is recorded as `not_verified` or `timed_out`, never as a pass and never as a changed verdict (ADRs 0006, 0007; extends C44) | A hung analysis blocking the tool; a timeout read as "no problem" | 2 (M2); 5 (limits tuned) | planned |
| C50 | The topology and path SVG is built from React elements only: names are React text nodes or escaped attribute values, never `innerHTML`/`dangerouslySetInnerHTML`, no `href`, `xlink:href`, `<foreignObject>` or event attributes from data, DOM ids from list indexes, styling by CSS classes so it works under CSP `default-src 'self'` (ADR 0009) | Script injection (XSS) through device, interface, zone or ACL names in an uploaded inventory or config | 3 (path view), 4 (contribution chart) | planned |
| C51 | Ranking explanations use fixed templates and the enum of the eight feature names; no config text and no model-generated free text (ADR 0009) | Untrusted text reaching the page through the explanation; misleading generated text | 4 (M4 explanation, M5 view) | planned |
| C52 | CycloneDX SBOMs of the Python and npm dependencies, checked against the lockfiles and kept as a CI artifact | Not knowing which package versions a build used when a new vulnerability is announced; an incomplete inventory | 1 (Phase 1 task 9, ADR 0010) | implemented (PR #35, CI job `sbom`; test `tests/unit/test_check_sboms.py`; artifact `sbom-cyclonedx`) |
| C53 | OpenSSF Scorecard checks the repository's security practices weekly and on every push to `main` | Repository settings drifting (branch protection, token permissions, unpinned dependencies) unnoticed | 1 (Phase 1 task 9, ADR 0010) | implemented (PR #35, `.github/workflows/scorecard.yml`; it runs only on `main`, so its first run is after merge) |
| C54 | Change-record export (ADR 0013 item 1): in Markdown, untrusted text goes in fenced code blocks whose fence is longer than any backtick run in it, other text is escaped, and no raw HTML, link or image is built from data; the HTML print view uses React text nodes only; config text comes only from masked copies (C34) | Script or link injection when a ticket system renders the record; secrets leaking into a shared ticket | 3 (M5) | planned |
| C55 | JUnit and SARIF outputs (ADR 0013 item 3) are written by serializers, never string concatenation; XML-invalid control characters are removed; SARIF paths are relative to the case folder; files are written only inside the result folder; any XML parsing uses `defusedxml` | Broken or injected XML; local absolute paths leaking into CI logs; writing outside the result folder | 3 (M3 writers, M5 mappings) | planned |
| C56 | Evidence hash chain (ADR 0013 item 6): every manifest records the result's SHA-256 and the previous manifest's SHA-256 over a canonical form; `verify` recomputes all of them, reports each mismatch and exits non-zero, and never repairs; manifest paths are resolved inside the case's evidence folder. It detects edits and does not prevent them; no keys or secrets are used | Silent edits to stored evidence after the fact | 2 (M2) | planned |
| C57 | Rollout search (ADR 0013 item 7) is bounded by a snapshot cap and a time limit; intermediate snapshots are built as in C45 and deleted after the run; `capped`, `timed_out` and `incomplete_input` never read as "safe order found" | Resource exhaustion from a change touching many devices; a partial search read as safe | 3 (M3); 5 (limits tuned on T4) | planned |
| C58 | Rollback verdicts, dependency coverage, lint findings and the impact summary (ADR 0013 items 4, 8, 9, 10) are evidence or advice only and never change a verdict, a gate check or a priority; lint and summary text use fixed templates | An advisory output hiding or overriding a FAIL or UNKNOWN; untrusted text in generated sentences | 2 (items 4, 8, 9); 3 (item 10) | planned |
| C59 | The trend dashboard (ADR 0013 item 11) reads only the local runs folder, with path checks (C14) and caps on the number and size of files read; names are rendered as text; the API stays bound to `127.0.0.1` | Path traversal or resource exhaustion through the runs index; script injection through names in saved results | 5 (M4 metrics, M5 web) | planned |
| C60 | Practitioner study (ADR 0013 item 5): the repository holds only participant id, role and experience band; consent forms with names stay on paper outside the repository; participants never bring real configurations; a test scans `docs/evaluation/` for e-mail addresses and phone numbers | Personal data or a participant's employer's network details leaking through the repository | 5 (M4, M5) | planned |
| C61 | API responses carry security headers: `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, CSP `default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`, `X-Frame-Options: DENY`, `Cache-Control: no-store` (the API returns JSON only; nginx's headers, C27 to C30, cover the web app) | MIME sniffing of API answers, framing, results cached on disk by the browser | 2 (Phase 2 task 7) | implemented (PR #72, `SecurityHeadersMiddleware`, outermost, so 413, 429, 500 and 504 carry them too). Tests: every endpoint, a 404, a 429 and a forced 500 (`tests/unit/test_api_app.py`); earlier values are replaced (`tests/unit/test_api_middleware.py`) |
| C62 | The API answers only when the `Host` header names an allowed host (`127.0.0.1`, `localhost`, `api` by default) | DNS rebinding: a web page whose domain is made to resolve to 127.0.0.1 reading the local API as its own origin, which CORS does not stop | 2 (Phase 2 task 7) | implemented (PR #72, `HostCheckMiddleware`, 400 `bad_host`; one Host header only). Tests: other hosts, look-alike hosts, no Host, two Host headers (`tests/unit/test_api_middleware.py`, `tests/unit/test_api_app.py`) |

## 8. Keeping this document current
- When a control is merged with its test, change its status to "implemented (PR #n, test `<name>`)".
- A new rule in the `CLAUDE.md` "Security rules" section needs a new row here.
- Any change to the attacker model or the out-of-scope list needs an ADR that supersedes ADR 0003.
