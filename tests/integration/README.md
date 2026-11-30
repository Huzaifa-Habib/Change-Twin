# tests/integration

**Purpose.** Tests marked `@pytest.mark.integration` that need a running local Batfish (`docker compose up -d`).

**What lands here.** The Batfish smoke test (Phase 0 task 7, owner Hasan), then pipeline tests in Phase 2.
`nox -s integration` fails clearly while no integration test exists.
