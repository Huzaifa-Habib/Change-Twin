"""Response models of the API and the one JSON error shape every error uses.

Every error body is ``{"error": {"code": "<code>", "message": "<text>"}}``. The message is
written for the user and never holds a stack trace, a file system path or the raw request input;
the details go to the server log (threat model C43).
"""

from __future__ import annotations

import json
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict
from starlette.types import Send

__all__ = [
    "ErrorBody",
    "ErrorCode",
    "ErrorResponse",
    "HealthResponse",
    "ResultList",
    "error_bytes",
    "send_error",
]

ErrorCode = Literal[
    "bad_request",
    "bad_host",
    "not_found",
    "method_not_allowed",
    "body_too_large",
    "rate_limited",
    "timeout",
    "invalid_stored_result",
    "internal_error",
]
"""Every error code the API can return."""

_JSON: Final = b"application/json"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HealthResponse(_Model):
    """Body of ``GET /api/health``.

    Attributes:
        status: Always ``"ok"`` when the API answers.
        api_version: The HTTP API version (:data:`api.API_VERSION`).
    """

    status: Literal["ok"]
    api_version: str


class ResultList(_Model):
    """Body of ``GET /api/results``.

    Attributes:
        case_ids: Case ids that have a stored result, sorted.
        mock_data: ``True`` while the API serves the bundled example data, not real runs.
    """

    case_ids: tuple[str, ...]
    mock_data: bool


class ErrorBody(_Model):
    """The inner object of an error response.

    Attributes:
        code: A stable, machine-readable error code.
        message: A helpful message for the user, without a stack trace.
    """

    code: ErrorCode
    message: str


class ErrorResponse(_Model):
    """An error response: ``{"error": {...}}``.

    Attributes:
        error: The error code and message.
    """

    error: ErrorBody


def error_bytes(code: ErrorCode, message: str) -> bytes:
    """Serialise an error body.

    Args:
        code: The error code.
        message: The user-facing message.

    Returns:
        The UTF-8 JSON body.
    """
    body = ErrorResponse(error=ErrorBody(code=code, message=message))
    return json.dumps(body.model_dump(mode="json"), separators=(",", ":")).encode("utf-8")


async def send_error(
    send: Send,
    status: int,
    code: ErrorCode,
    message: str,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    """Send a complete JSON error response from ASGI middleware.

    Args:
        send: The ASGI ``send`` callable.
        status: The HTTP status code.
        code: The error code.
        message: The user-facing message.
        extra_headers: More headers, e.g. ``Retry-After``.
    """
    body = error_bytes(code, message)
    headers = [
        (b"content-type", _JSON),
        (b"content-length", str(len(body)).encode("ascii")),
        *extra_headers,
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
