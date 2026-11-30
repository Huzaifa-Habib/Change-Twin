"""ChangeTwin local web API (FastAPI).

Phase 0 ships only this package stub so that mypy and coverage have a real target from the
start. The FastAPI application, its upload checks and its routes arrive in Phase 2 (module M5,
owner Huzaifa).
"""

API_VERSION = "0"
"""Version of the HTTP API. It stays "0" until the first routes exist in Phase 2."""

__all__ = ["API_VERSION"]
