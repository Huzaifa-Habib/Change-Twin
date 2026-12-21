"""The ChangeTwin FastAPI app (Phase 2 task 7; uploads and runs from Phase 3 task 9).

Endpoints:

- ``GET /api/health``: the API is up.
- ``GET /api/results``: the case ids that have a stored ``result.json``.
- ``GET /api/results/{case_id}``: one stored result, validated by :mod:`changetwin.schema`.
- ``GET /api/networks``: the lab networks an upload can be checked against.
- ``POST /api/uploads/{network}``: an ``old`` and a ``new`` zip (multipart form); the case is
  checked at the boundary (upload rules, out-of-scope changes), then run in the background, one run
  at a time (decision D2). Answers 202 with a run id.
- ``GET /api/runs/{run_id}``: the run's state and, when done, its results.

No endpoint applies a fix or changes a config file: every fix in a result is advice only.

Run it locally (bound to ``127.0.0.1`` only)::

    uv run uvicorn --factory api.app:create_app --host 127.0.0.1 --port 8000

The middleware order, outermost first, is: security headers, error shield, Host check, CORS,
rate limit, body size limit, time limit. So every response, including 413, 429, 504 and 500,
carries the security headers, and the web app can read 429 messages through CORS.
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path as FilePath
from typing import Annotated, Any, Final

from fastapi import FastAPI, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from api import API_VERSION
from api.jobs import RunJob, RunManager, Runner
from api.middleware import (
    BodySizeLimitMiddleware,
    ErrorShieldMiddleware,
    HostCheckMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    TimeoutMiddleware,
)
from api.responses import (
    ErrorCode,
    ErrorResponse,
    HealthResponse,
    NetworkList,
    ResultList,
    RunAccepted,
    RunStatus,
    error_bytes,
)
from api.runner import (
    ProcessRunner,
    list_networks,
    network_dir,
    prepare_job,
    resolve_commit,
    resolve_image,
    safe_message,
)
from api.settings import DEFAULT_RESULTS_DIR, Settings
from api.store import InvalidCaseIdError, ResultNotFoundError, ResultStore, StoredResultError
from api.upload import MAX_UPLOAD_BYTES
from changetwin.errors import ChangeTwinError, OutOfScopeChangeError, UploadRejectedError
from changetwin.schema import ID_PATTERN, Result

__all__ = ["HEALTH_PATH", "UPLOAD_PREFIX", "create_app"]

logger = logging.getLogger(__name__)

HEALTH_PATH: Final = "/api/health"
"""Path of the health check; it is exempt from the rate limit so container checks keep working."""

BAD_CASE_ID_MESSAGE: Final = (
    "The case id must be 1 to 64 letters, digits, '-' or '_', starting with a letter or digit."
)

BAD_ID_MESSAGE: Final = (
    "The id in the address must be 1 to 64 letters, digits, '-' or '_', starting with a letter "
    "or digit."
)

UPLOAD_PREFIX: Final = "/api/uploads/"
"""Path prefix of the upload endpoint, which gets the larger body and time limits."""

UPLOAD_FIELDS: Final = ("old", "new")
"""The two multipart file fields of an upload."""

UPLOAD_MAX_BODY_BYTES: Final = 2 * MAX_UPLOAD_BYTES + 1024 * 1024
"""Largest upload request: two 20 MiB zips plus 1 MiB of multipart framing (nginx allows 41 MiB)."""

BUSY_MESSAGE: Final = (
    "Another check is running. Only one runs at a time because Batfish needs most of the "
    "memory. Wait for it to finish, then upload again."
)

BUSY_RETRY_SECONDS: Final = 30
"""``Retry-After`` of a busy answer."""

FORM_MESSAGE: Final = (
    "Send a multipart form with exactly two zip files, named 'old' and 'new', and nothing else."
)

NO_RUN_MESSAGE: Final = (
    "there is no run with this id. Runs are kept in memory only, the last 20, until the API "
    "restarts"
)
"""Message of a 404 for an unknown run id (the handler adds the capital letter and full stop)."""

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
        path = request.url.path
        message = BAD_CASE_ID_MESSAGE if path.startswith("/api/results/") else BAD_ID_MESSAGE
        return _error(400, "bad_request", message)

    async def on_http_error(request: Request, exc: Exception) -> Response:
        status = exc.status_code if isinstance(exc, StarletteHTTPException) else 500
        code = _STATUS_CODES.get(status, "bad_request")
        messages = {
            "not_found": "There is nothing at this address. See api/README.md for the endpoints.",
            "method_not_allowed": (
                "This address does not accept that method. See api/README.md for the endpoints."
            ),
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


_UPLOAD_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    400: {"model": ErrorResponse, "description": "A zip breaks an upload rule, or a bad id."},
    404: {"model": ErrorResponse, "description": "No such lab network."},
    409: {"model": ErrorResponse, "description": "Another check is running."},
    413: {"model": ErrorResponse, "description": "A zip or the request is too large."},
    422: {"model": ErrorResponse, "description": "The change cannot be checked."},
    429: {"model": ErrorResponse, "description": "Too many requests."},
    503: {"model": ErrorResponse, "description": "The API cannot run checks (no image digest)."},
}

_UPLOAD_BODY: Final[dict[str, Any]] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": list(UPLOAD_FIELDS),
                    "properties": {
                        name: {"type": "string", "format": "binary"} for name in UPLOAD_FIELDS
                    },
                }
            }
        },
    }
}


async def _read_upload_form(request: Request) -> FormData:
    """Parse the multipart body with tight limits: two files and no other field.

    Raises:
        UploadRejectedError: If the body is not such a form.
    """
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        raise UploadRejectedError(FORM_MESSAGE)
    try:
        form = await request.form(max_files=len(UPLOAD_FIELDS), max_fields=0, max_part_size=1024)
    except StarletteHTTPException as exc:
        raise UploadRejectedError(FORM_MESSAGE) from exc
    names = sorted(name for name, _ in form.multi_items())
    if names != sorted(UPLOAD_FIELDS):
        await form.close()
        raise UploadRejectedError(FORM_MESSAGE)
    return form


def _upload_files(form: FormData) -> tuple[UploadFile, UploadFile]:
    """Return the ``old`` and ``new`` files of a form :func:`_read_upload_form` checked.

    Raises:
        UploadRejectedError: If either field is not a file.
    """
    old, new = form["old"], form["new"]
    if not isinstance(old, UploadFile) or not isinstance(new, UploadFile):
        raise UploadRejectedError(FORM_MESSAGE)
    return old, new


def _too_large(files: tuple[UploadFile, UploadFile]) -> str | None:
    """Name the first file over the per-file limit, if any."""
    for label, upload in zip(UPLOAD_FIELDS, files, strict=True):
        if upload.size is None or upload.size > MAX_UPLOAD_BYTES:
            return label
    return None


def _refusal(exc: ChangeTwinError) -> Response:
    """Map an error raised while an upload is checked to a helpful 400 or 422 answer."""
    if isinstance(exc, UploadRejectedError):
        return _error(400, "upload_rejected", safe_message(exc))
    if isinstance(exc, OutOfScopeChangeError):
        return _error(422, "out_of_scope", safe_message(exc))
    logger.info("upload refused: %s", exc)
    wrapped = ChangeTwinError(f"The upload cannot be checked: {exc}")
    return _error(422, "invalid_upload", safe_message(wrapped))


def _accepted(run_id: str, network: str) -> Response:
    """The 202 answer of an accepted upload."""
    body = RunAccepted(
        run_id=run_id, network=network, state="running", status_url=f"/api/runs/{run_id}"
    )
    return Response(content=body.model_dump_json(), status_code=202, media_type="application/json")


async def _prepare(
    request: Request, run_id: str, folder: FilePath, runs_root: FilePath
) -> RunJob | Response:
    """Read the form and build the checked job, or the error answer."""
    try:
        form = await _read_upload_form(request)
        try:
            files = _upload_files(form)
            label = _too_large(files)
            if label is not None:
                limit = MAX_UPLOAD_BYTES // (1024 * 1024)
                return _error(413, "file_too_large", f"The {label} zip is larger than {limit} MiB.")
            job: RunJob = await run_in_threadpool(
                prepare_job, run_id, folder, runs_root, (files[0].file, files[1].file)
            )
            return job
        finally:
            await form.close()
    except ChangeTwinError as exc:
        return _refusal(exc)


def _add_run_routes(
    app: FastAPI, settings: Settings, manager: RunManager, image: str | None
) -> None:
    """Register the networks, upload and run endpoints (Phase 3 task 9)."""
    made: list[FilePath] = []

    def runs_root() -> FilePath:
        """The runs folder: the configured one, or a temporary one made on first use."""
        if settings.runs_dir is not None:
            return settings.runs_dir
        if not made:
            made.append(FilePath(tempfile.mkdtemp(prefix="changetwin-runs-")))
        return made[0]

    @app.get("/api/networks", response_model=NetworkList, responses={429: _ERROR_RESPONSES[429]})
    def get_networks() -> NetworkList:
        """List the lab networks an upload can be checked against."""
        return NetworkList(networks=list_networks(settings.networks_dir))

    @app.post(
        UPLOAD_PREFIX + "{network}",
        status_code=202,
        response_model=RunAccepted,
        responses=_UPLOAD_RESPONSES,
        openapi_extra=_UPLOAD_BODY,
    )
    async def upload(network: CaseId, request: Request) -> Response:
        """Accept an old/new zip pair, check it, and start the run in the background."""
        if not image:
            return _error(
                503,
                "not_configured",
                "The API cannot run checks: set CHANGETWIN_API_BATFISH_IMAGE to the Batfish image "
                "digest (sha256:...).",
            )
        folder = network_dir(settings.networks_dir, network)
        if folder is None:
            return _error(404, "not_found", "There is no lab network with this name.")
        run_id = manager.reserve()
        if run_id is None:
            response = _error(409, "busy", BUSY_MESSAGE)
            response.headers["Retry-After"] = str(BUSY_RETRY_SECONDS)
            return response
        outcome: RunJob | Response | None = None
        try:
            outcome = await _prepare(request, run_id, folder, runs_root())
        finally:
            if not isinstance(outcome, RunJob):
                manager.release(run_id)
        if not isinstance(outcome, RunJob):
            return outcome
        manager.start(outcome)
        logger.info("run %s started for network %s", run_id, network)
        return _accepted(run_id, network)

    @app.get("/api/runs/{run_id}", response_model=RunStatus, responses=_ERROR_RESPONSES)
    def get_run(run_id: CaseId) -> RunStatus:
        """Return a run's state and, when it is done, its results."""
        record = manager.get(run_id)
        if record is None:
            raise ResultNotFoundError(NO_RUN_MESSAGE)
        return RunStatus(
            run_id=record.run_id,
            network=record.network,
            state=record.state.value,
            message=record.message,
            results=dict(record.results) or None,
        )


def create_app(settings: Settings | None = None, runner: Runner | None = None) -> FastAPI:
    """Build the API app.

    Args:
        settings: The settings to use; ``None`` reads ``CHANGETWIN_API_*`` from the environment.
        runner: Runs an accepted upload; ``None`` uses :class:`api.runner.ProcessRunner` against the
            configured Batfish service (tests give a fake).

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
    image = resolve_image(settings.batfish_image)
    if runner is None:
        runner = ProcessRunner(
            host=settings.batfish_host,
            port=settings.batfish_port,
            image=image or "",
            git_commit=resolve_commit(settings.git_commit, FilePath.cwd()),
            timeout=settings.run_timeout_seconds,
        )
    manager = RunManager(runner)
    app.state.run_manager = manager
    _add_exception_handlers(app)
    _add_routes(app, store, mock_data)
    _add_run_routes(app, settings, manager, image)
    limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds)
    # add_middleware puts each new layer outside the earlier ones: add innermost first.
    app.add_middleware(
        TimeoutMiddleware,
        seconds=settings.request_timeout_seconds,
        overrides=((UPLOAD_PREFIX, settings.upload_timeout_seconds),),
    )
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_body_bytes,
        overrides=((UPLOAD_PREFIX, UPLOAD_MAX_BODY_BYTES),),
    )
    app.add_middleware(RateLimitMiddleware, limiter=limiter, exempt_paths=(HEALTH_PATH,))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=(settings.web_origin,),
        allow_methods=("GET", "POST"),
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
