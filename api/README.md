# api (FastAPI)

**Purpose.** The local HTTP API that the web app calls: upload a case, run the check, return the report.

**What lands here.** The FastAPI app, upload checks (size and entry limits, zip slip, symlinks, path
parameters), CORS limited to the local web origin, and error handling without stack traces. **Phase 2**
(module M5, owner Huzaifa).

**Phase 0.** Only `__init__.py` (a package stub with `API_VERSION`), so mypy strict and the 80% coverage gate
for `api/` have a real target.
