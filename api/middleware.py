"""ASGI middleware for the API's request limits and security controls.

All of these are small, pure ASGI classes, so they also act on the error responses that other
middleware produce, and each one is unit tested on its own.

- :class:`SecurityHeadersMiddleware`: security headers on every response (threat model C61).
- :class:`ErrorShieldMiddleware`: an unexpected exception becomes a JSON 500 without a stack
  trace; the details go to the server log (C43).
- :class:`HostCheckMiddleware`: answers only to the configured Host names (C62, DNS rebinding).
- :class:`RateLimitMiddleware` with :class:`RateLimiter`: per-client rate limit, 429 (C44).
- :class:`BodySizeLimitMiddleware`: request body size limit, 413 (C44).
- :class:`TimeoutMiddleware`: request time limit, 504 (C44).

Why an in-process rate limiter and not a library: the API is a single process bound to
``127.0.0.1`` (ADR 0003) with one user, so a sliding window kept in memory is enough. The common
library (``slowapi``) adds two more dependencies (``slowapi`` and ``limits``) to audit and pin for
about forty lines of logic that are easier to test directly here.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from typing import Final

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.responses import send_error

__all__ = [
    "SECURITY_HEADERS",
    "BodySizeLimitMiddleware",
    "ErrorShieldMiddleware",
    "HostCheckMiddleware",
    "RateLimitMiddleware",
    "RateLimiter",
    "SecurityHeadersMiddleware",
    "TimeoutMiddleware",
]

logger = logging.getLogger(__name__)

SECURITY_HEADERS: Final[tuple[tuple[bytes, bytes], ...]] = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (
        b"content-security-policy",
        b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    ),
    (b"x-frame-options", b"DENY"),
    (b"cache-control", b"no-store"),
)
"""Headers added to every API response. The API returns JSON only, so its CSP allows nothing."""

_MAX_TRACKED_CLIENTS: Final = 1024


class _ResponseTracker:
    """Wraps ``send`` and remembers whether the response has started."""

    def __init__(self, send: Send) -> None:
        self._send = send
        self.started = False

    async def __call__(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.started = True
        await self._send(message)


def _for_path(scope: Scope, default: float, overrides: Sequence[tuple[str, float]]) -> float:
    """Return the limit of the first override whose path prefix matches, else ``default``."""
    path = str(scope.get("path", ""))
    for prefix, value in overrides:
        if path.startswith(prefix):
            return value
    return default


def _describe(scope: Scope) -> str:
    """Return ``METHOD 'path'`` for log lines; the path is untrusted, so it is quoted with repr."""
    return f"{scope.get('method', '?')} {scope.get('path', '')!r}"


class SecurityHeadersMiddleware:
    """Add :data:`SECURITY_HEADERS` to every HTTP response, replacing any earlier value.

    Args:
        app: The wrapped ASGI app.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Run the wrapped app and add the headers to its response start message."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        names = {name for name, _ in SECURITY_HEADERS}

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message = {**message, "headers": [*kept, *SECURITY_HEADERS]}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ErrorShieldMiddleware:
    """Turn an unexpected exception into a JSON 500 with no stack trace, and log the details.

    Args:
        app: The wrapped ASGI app.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Run the wrapped app; on an exception, log it and answer 500 if nothing was sent yet."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tracker = _ResponseTracker(send)
        try:
            await self.app(scope, receive, tracker)
        except Exception:
            logger.exception("unexpected error while handling %s", _describe(scope))
            if tracker.started:
                return
            await send_error(
                send,
                500,
                "internal_error",
                "The server hit an unexpected error. The details are in the server log.",
            )


def _host_name(raw: str) -> str:
    """Return the host part of a Host header value, lower case, without the port."""
    value = raw.strip().lower()
    if value.startswith("["):
        return value.split("]", maxsplit=1)[0] + "]"
    return value.split(":", maxsplit=1)[0]


class HostCheckMiddleware:
    """Answer 400 unless the Host header names an allowed host (defends against DNS rebinding).

    Args:
        app: The wrapped ASGI app.
        allowed_hosts: Host names (without port) the API answers to.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self._allowed = frozenset(host.lower() for host in allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Check the Host header, then run the wrapped app."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        hosts = [value for name, value in scope["headers"] if name == b"host"]
        host = _host_name(hosts[0].decode("latin-1")) if len(hosts) == 1 else ""
        if host not in self._allowed:
            logger.warning("refused Host header on %s", _describe(scope))
            await send_error(
                send, 400, "bad_host", "This API answers only on its local address (127.0.0.1)."
            )
            return
        await self.app(scope, receive, send)


class RateLimiter:
    """A sliding-window rate limiter kept in memory, one window per client key.

    Args:
        limit: Requests allowed per window.
        window_seconds: Window length in seconds.
        clock: Monotonic clock in seconds (tests pass a fake one).
        max_clients: Most client keys kept; the oldest key is dropped beyond that.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = _MAX_TRACKED_CLIENTS,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._max_clients = max_clients
        self._hits: dict[str, deque[float]] = {}

    @property
    def tracked_clients(self) -> int:
        """Number of client keys currently kept."""
        return len(self._hits)

    def check(self, key: str) -> float | None:
        """Record one request for ``key`` if allowed.

        The check never awaits, so it is atomic on the event loop.

        Args:
            key: The client key (its IP address).

        Returns:
            ``None`` if the request is allowed, else the seconds until the next one is.
        """
        now = self._clock()
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self._max_clients:
                del self._hits[next(iter(self._hits))]
            hits = self._hits[key] = deque()
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return max(hits[0] + self._window - now, 0.0)
        hits.append(now)
        return None


class RateLimitMiddleware:
    """Answer 429 with ``Retry-After`` when a client goes over the rate limit.

    Args:
        app: The wrapped ASGI app.
        limiter: The shared limiter of this app instance.
        exempt_paths: Paths that are never limited (the health check).
    """

    def __init__(self, app: ASGIApp, limiter: RateLimiter, exempt_paths: Iterable[str]) -> None:
        self.app = app
        self._limiter = limiter
        self._exempt = frozenset(exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Check the client's rate, then run the wrapped app."""
        if scope["type"] != "http" or scope.get("path") in self._exempt:
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        key = str(client[0]) if client else "unknown"
        retry_after = self._limiter.check(key)
        if retry_after is not None:
            logger.warning("rate limit reached for client %s on %s", key, _describe(scope))
            seconds = max(math.ceil(retry_after), 1)
            await send_error(
                send,
                429,
                "rate_limited",
                f"Too many requests. Wait {seconds} seconds and try again.",
                ((b"retry-after", str(seconds).encode("ascii")),),
            )
            return
        await self.app(scope, receive, send)


class _BodyTooLargeError(Exception):
    """Raised inside ``receive`` when the streamed body goes over the limit."""


class BodySizeLimitMiddleware:
    """Answer 413 when a request body is larger than ``max_bytes``.

    A declared ``Content-Length`` is checked before the app runs; a streamed body is counted
    while it is read.

    Args:
        app: The wrapped ASGI app.
        max_bytes: Largest accepted body in bytes.
        overrides: ``(path prefix, max bytes)`` pairs; the first matching prefix wins (the upload
            endpoint accepts two zips of up to 20 MiB each).
    """

    def __init__(
        self, app: ASGIApp, max_bytes: int, overrides: Sequence[tuple[str, int]] = ()
    ) -> None:
        self.app = app
        self._max = max_bytes
        self._overrides = tuple(overrides)

    @staticmethod
    def _too_large_message(limit: int) -> str:
        return f"The request body is larger than the limit of {limit} bytes."

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Check the declared and the streamed body size, then run the wrapped app."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = int(_for_path(scope, self._max, self._overrides))
        lengths = [value for name, value in scope["headers"] if name == b"content-length"]
        if lengths:
            text = lengths[0].decode("latin-1").strip()
            if len(lengths) > 1 or not text.isdigit():
                await send_error(send, 400, "bad_request", "The Content-Length header is invalid.")
                return
            if int(text) > limit:
                await send_error(send, 413, "body_too_large", self._too_large_message(limit))
                return
        received = 0

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLargeError
            return message

        tracker = _ResponseTracker(send)
        try:
            await self.app(scope, counting_receive, tracker)
        except _BodyTooLargeError:
            logger.warning("request body over %d bytes on %s", limit, _describe(scope))
            if not tracker.started:
                await send_error(send, 413, "body_too_large", self._too_large_message(limit))


class TimeoutMiddleware:
    """Answer 504 when a request takes longer than ``seconds``.

    Args:
        app: The wrapped ASGI app.
        seconds: The time limit per request.
        overrides: ``(path prefix, seconds)`` pairs; the first matching prefix wins.
    """

    def __init__(
        self, app: ASGIApp, seconds: float, overrides: Sequence[tuple[str, float]] = ()
    ) -> None:
        self.app = app
        self._seconds = seconds
        self._overrides = tuple(overrides)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Run the wrapped app under a time limit."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tracker = _ResponseTracker(send)
        seconds = _for_path(scope, self._seconds, self._overrides)
        limit = asyncio.timeout(seconds)
        try:
            async with limit:
                await self.app(scope, receive, tracker)
        except TimeoutError:
            if not limit.expired():
                raise
            logger.warning("request over %.1f s on %s", seconds, _describe(scope))
            if not tracker.started:
                await send_error(
                    send, 504, "timeout", "The request took too long and was stopped. Try again."
                )
