"""The ChangeTwin FastAPI app: read-only endpoints for stored results (Phase 2 task 7).

Endpoints:

- ``GET /api/health``: the API is up.
- ``GET /api/results``: the case ids that have a stored ``result.json``.
- ``GET /api/results/{case_id}``: one stored result, validated by :mod:`changetwin.schema`.

Run it locally (bound to ``127.0.0.1`` only)::

    uv run uvicorn --factory api.app:create_app --host 127.0.0.1 --port 8000

The middleware order, outermost first, is: security headers, error shield, Host check, CORS,
rate limit, body size limit, time limit. So every response, including 413, 429, 504 and 500,
carries the security headers, and the web app can read 429 messages through CORS.
"""

from __future__ import annotations

import logging
import os
from typing import Annotated, Any, Final

from fastapi import FastAPI, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from api import API_VERSION
from api.middleware import (
    BodySizeLimitMiddleware,
    ErrorShieldMiddleware,
    HostCheckMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    TimeoutMiddleware,
)
from api.responses import ErrorCode, ErrorResponse, HealthResponse, ResultList, error_bytes
from api.settings import DEFAULT_RESULTS_DIR, Settings
from api.store import InvalidCaseIdError, ResultNotFoundError, ResultStore, StoredResultError
from changetwin.schema import ID_PATTERN, Result

__all__ = ["HEALTH_PATH", "create_app"]

logger = logging.getLogger(__name__)

HEALTH_PATH: Final = "/api/health"
"""Path of the health check; it is exempt from the rate limit so container checks keep working."""

BAD_CASE_ID_MESSAGE: Final = (
    "The case id must be 1 to 64 letters, digits, '-' or '_', starting with a letter or digit."
)

_STATUS_CODES: Final[dict[int, ErrorCode]] = {
    400: "bad_request",
    404: "not_found",
    405: "method_not_allowed",
}

_ERROR_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    400: {"model": ErrorResponse, "description": "The case id is not valid."},
    404: {"model": ErrorResponse, "description": "No stored result for the case."},
    429: {"model": ErrorResponse, "description": "Too many requests."},
    500: {"model": ErrorResponse, "description": "The stored result is not valid."},
}

CaseId = Annotated[str, Path(pattern=ID_PATTERN, min_length=1, max_length=64)]


def _sentence(text: str) -> str:
    """Upper-case the first letter only (``str.capitalize`` would lower-case a case id)."""
    return text[:1].upper() + text[1:]


def _error(status: int, code: ErrorCode, message: str) -> Response:
    """Build a JSON error response with the shared error shape."""
    return Response(
        content=error_bytes(code, message), status_code=status, media_type="application/json"
    )


def _add_exception_handlers(app: FastAPI) -> None:
    """Map expected errors to JSON error responses with helpful messages."""

    async def on_validation_error(request: Request, exc: Exception) -> Response:
        logger.info("rejected request parameters on %s %r", request.method, request.url.path)
        return _error(400, "bad_request", BAD_CASE_ID_MESSAGE)

    async def on_http_error(request: Request, exc: Exception) -> Response:
        status = exc.status_code if isinstance(exc, StarletteHTTPException) else 500
        code = _STATUS_CODES.get(status, "bad_request")
        messages = {
            "not_found": "There is nothing at this address. See api/README.md for the endpoints.",
            "method_not_allowed": "This API is read-only: only GET requests are accepted.",
        }
        message = messages.get(code, "The request could not be handled.")
        return _error(status, code, message)

    async def on_invalid_id(request: Request, exc: Exception) -> Response:
        return _error(400, "bad_request", BAD_CASE_ID_MESSAGE)

    async def on_not_found(request: Request, exc: Exception) -> Response:
        return _error(404, "not_found", _sentence(str(exc)) + ".")

    async def on_stored_result(request: Request, exc: Exception) -> Response:
        logger.error("stored result refused: %s", exc, exc_info=exc.__cause__ or exc)
        return _error(
            500,
            "invalid_stored_result",
            _sentence(str(exc)) + ". The details are in the server log.",
        )

    app.add_exception_handler(RequestValidationError, on_validation_error)
    app.add_exception_handler(StarletteHTTPException, on_http_error)
    app.add_exception_handler(InvalidCaseIdError, on_invalid_id)
    app.add_exception_handler(ResultNotFoundError, on_not_found)
    app.add_exception_handler(StoredResultError, on_stored_result)


def _add_routes(app: FastAPI, store: ResultStore, mock_data: bool) -> None:
    """Register the three read-only endpoints."""

    @app.get(HEALTH_PATH, response_model=HealthResponse)
    def health() -> HealthResponse:
        """Tell that the API is up."""
        return HealthResponse(status="ok", api_version=API_VERSION)

    @app.get("/api/results", response_model=ResultList, responses={429: _ERROR_RESPONSES[429]})
    def list_results() -> ResultList:
        """List the case ids that have a stored result."""
        return ResultList(case_ids=store.list_case_ids(), mock_data=mock_data)

    @app.get("/api/results/{case_id}", response_model=Result, responses=_ERROR_RESPONSES)
    def get_result(case_id: CaseId) -> Result:
        """Return one stored result, validated against the result format (ADR 0004)."""
        return store.load(case_id)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API app.

    Args:
        settings: The settings to use; ``None`` reads ``CHANGETWIN_API_*`` from the environment.

    Returns:
        The configured FastAPI app (use ``uvicorn --factory api.app:create_app``).

    Raises:
        SettingsError: If an environment setting is invalid.
    """
    if settings is None:
        settings = Settings.from_env(os.environ)
    store = ResultStore(settings.results_dir, max_listed=settings.max_listed_cases)
    mock_data = settings.results_dir.resolve() == DEFAULT_RESULTS_DIR.resolve()
    app = FastAPI(
        title="ChangeTwin API",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        redirect_slashes=False,
    )
    _add_exception_handlers(app)
    _add_routes(app, store, mock_data)
    limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds)
    # add_middleware puts each new layer outside the earlier ones: add innermost first.
    app.add_middleware(TimeoutMiddleware, seconds=settings.request_timeout_seconds)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RateLimitMiddleware, limiter=limiter, exempt_paths=(HEALTH_PATH,))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=(settings.web_origin,),
        allow_methods=("GET",),
        allow_headers=("Accept",),
        allow_credentials=False,
        max_age=600,
    )
    app.add_middleware(HostCheckMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(ErrorShieldMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    logger.info(
        "ChangeTwin API %s: results from %s (mock data: %s), web origin %s",
        API_VERSION,
        settings.results_dir,
        mock_data,
        settings.web_origin,
    )
    return app
