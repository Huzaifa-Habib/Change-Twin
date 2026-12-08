"""ChangeTwin local web API (FastAPI).

Phase 2 (task 7) adds the read-only endpoints that the web app calls: a health check, the list of
stored results and one stored ``result.json``. Uploads arrive in Phase 3. Build the app with
:func:`api.app.create_app`; see ``api/README.md``.
"""

API_VERSION = "1"
"""Version of the HTTP API. "1" is the first set of routes (Phase 2, read-only)."""

__all__ = ["API_VERSION"]
