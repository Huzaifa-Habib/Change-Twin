# ChangeTwin

ChangeTwin is a local tool that checks a proposed Cisco IOS change before it is deployed. For each of six named
rules (R1 to R6) it answers PASS, FAIL or UNKNOWN with the reason. It uses Batfish for the analysis and a
coverage gate that refuses to say PASS when an input the rule depends on is missing or not understood. A small
Random Forest ranks confirmed FAILs High, Medium or Low.

Final-year design project, SSUET, group CNS-14. See `docs/PROJECT_SPEC.md` for what is built and
`docs/progress.md` for the current phase.

## Quick start (Phase 0)
Needs uv, nox, Python 3.12 (`uv python install 3.12`), Node.js 26 LTS and gitleaks (ADR 0002).

```
uv sync --locked        # create .venv from uv.lock
nox -l                  # list the sessions
nox -s verify           # lint, typecheck, tests, security, regression, web
```

## Run the app with Docker (Phase 3)
Needs Docker with Compose v2 and at least 2 GiB of free memory for Docker (`docs/batfish_notes.md`, "Memory";
Batfish uses most of it). Nothing is reachable from other machines: every port is bound to `127.0.0.1`.

```
docker compose up -d --build --wait   # build the api and web images, start Batfish, the API and the web app
                                      # and wait until all three healthchecks pass
docker compose ps                     # each service should show "healthy"
```

Then open http://127.0.0.1:5173 in a browser. The API answers under the same address
(http://127.0.0.1:5173/api/health); it has no port of its own. Batfish listens on `127.0.0.1:9996` for
pybatfish and `nox -s integration`.

```
docker compose logs api web           # the logs if something is not healthy
docker compose down -v                # stop everything and delete its data (results live in memory only)
```

The images run as non-root users on read-only file systems; the container settings and the security
headers are described in `docs/threat_model.md` (C20 to C30). Uploading a case from the web app arrives
with Phase 3 task 9; until then the app shows the example results shipped with the API.

## Layout
| Folder | Purpose |
|---|---|
| `changetwin/` | Python package (engine modules M1 to M4 from Phase 2) |
| `api/` | FastAPI app (Phase 2; package stub in Phase 0) |
| `web/` | React + Vite + TypeScript app (Phase 0 task 5) |
| `docker/` | Dockerfiles of the api and web images and the nginx configuration (Phase 3 task 5) |
| `networks/T1`, `T2`, `T3` | the three fictional lab networks |
| `cases/` | demo, pilot, spec and generated cases |
| `ml/` | severity rubric, features, training and evaluation |
| `tools/` | helper scripts (Batfish smoke test, evidence, generators) |
| `results/`, `evidence/` | outputs of later phases |
| `tests/` | unit, integration and golden regression tests |
| `docs/` | spec, phase plans, ADRs, threat model, schemas |
