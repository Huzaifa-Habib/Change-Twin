"""Unit tests for ``api/middleware.py``, driving each middleware with raw ASGI messages."""

import asyncio
import json
import logging
from http import HTTPStatus

import pytest
from starlette.types import Message, Receive, Scope, Send

from api.middleware import (
    SECURITY_HEADERS,
    BodySizeLimitMiddleware,
    ErrorShieldMiddleware,
    HostCheckMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    TimeoutMiddleware,
)

MAX_CLIENTS = 2


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def http_scope(
    headers: list[tuple[bytes, bytes]] | None = None, path: str = "/api/results"
) -> Scope:
    return {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [(b"host", b"127.0.0.1:8000")] if headers is None else headers,
        "client": ("127.0.0.1", 50000),
    }


async def _call(
    app: object,
    scope: Scope,
    body_chunks: tuple[bytes, ...] = (b"",),
) -> list[Message]:
    """Run an ASGI app with the given body chunks; return every message it sent."""
    sent: list[Message] = []
    chunks = list(body_chunks)

    async def receive() -> Message:
        chunk = chunks.pop(0) if chunks else b""
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message: Message) -> None:
        sent.append(message)

    assert callable(app)
    await app(scope, receive, send)
    return sent


def call(app: object, scope: Scope, body_chunks: tuple[bytes, ...] = (b"",)) -> list[Message]:
    """Run :func:`_call` on a fresh event loop."""
    return asyncio.run(_call(app, scope, body_chunks))


async def ok_app(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def reading_app(scope: Scope, receive: Receive, send: Send) -> None:
    while True:
        message = await receive()
        if not message.get("more_body"):
            break
    await ok_app(scope, receive, send)


async def lifespan_app(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "lifespan.startup.complete"})


def status(messages: list[Message]) -> int:
    return int(messages[0]["status"])


def body_json(messages: list[Message]) -> dict[str, dict[str, str]]:
    data: dict[str, dict[str, str]] = json.loads(messages[1]["body"])
    return data


# ---------------------------------------------------------------- rate limiter


def test_rate_limiter_allows_up_to_the_limit_then_reports_the_wait() -> None:
    clock = FakeClock()
    limiter = RateLimiter(3, 10.0, clock=clock)
    assert [limiter.check("a") for _ in range(3)] == [None, None, None]
    clock.now += 4
    assert limiter.check("a") == pytest.approx(6.0)
    assert limiter.check("b") is None, "each client has its own window"


def test_rate_limiter_window_slides() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 10.0, clock=clock)
    limiter.check("a")
    clock.now += 5
    limiter.check("a")
    assert limiter.check("a") is not None
    clock.now += 5
    assert limiter.check("a") is None, "the first hit left the window"
    assert limiter.check("a") is not None


def test_rate_limiter_bounds_the_number_of_clients() -> None:
    limiter = RateLimiter(1, 10.0, clock=FakeClock(), max_clients=MAX_CLIENTS)
    for key in ("a", "b", "c"):
        limiter.check(key)
    assert limiter.tracked_clients == MAX_CLIENTS
    assert limiter.check("a") is None, "the oldest client was dropped"


def test_rate_limit_middleware_answers_429_with_retry_after(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    app = RateLimitMiddleware(ok_app, RateLimiter(1, 30.0, clock=clock), ("/api/health",))
    assert status(call(app, http_scope())) == HTTPStatus.OK
    messages = call(app, http_scope())
    assert status(messages) == HTTPStatus.TOO_MANY_REQUESTS
    assert (b"retry-after", b"30") in messages[0]["headers"]
    assert body_json(messages)["error"]["code"] == "rate_limited"
    assert "rate limit reached for client 127.0.0.1" in caplog.text
    assert status(call(app, http_scope(path="/api/health"))) == HTTPStatus.OK


def test_rate_limit_without_client_address_uses_one_shared_key() -> None:
    app = RateLimitMiddleware(ok_app, RateLimiter(1, 30.0, clock=FakeClock()), ())
    scope = {**http_scope(), "client": None}
    assert status(call(app, scope)) == HTTPStatus.OK
    assert status(call(app, scope)) == HTTPStatus.TOO_MANY_REQUESTS


# ---------------------------------------------------------------- body size limit


def test_declared_body_over_the_limit_is_refused_before_the_app_runs() -> None:
    app = BodySizeLimitMiddleware(reading_app, 10)
    scope = http_scope([(b"host", b"127.0.0.1"), (b"content-length", b"11")])
    messages = call(app, scope, (b"x" * 11,))
    assert status(messages) == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert body_json(messages)["error"]["code"] == "body_too_large"


@pytest.mark.parametrize("lengths", [[b"abc"], [b"-1"], [b"1", b"1"], [b"1e3"], [b" "]], ids=repr)
def test_invalid_content_length_is_refused(lengths: list[bytes]) -> None:
    headers = [(b"host", b"127.0.0.1"), *((b"content-length", v) for v in lengths)]
    messages = call(BodySizeLimitMiddleware(reading_app, 10), http_scope(headers))
    assert status(messages) == HTTPStatus.BAD_REQUEST


def test_streamed_body_over_the_limit_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    app = BodySizeLimitMiddleware(reading_app, 10)
    messages = call(app, http_scope(), (b"x" * 6, b"x" * 6))
    assert status(messages) == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert "request body over 10 bytes" in caplog.text


def test_body_within_the_limit_passes() -> None:
    app = BodySizeLimitMiddleware(reading_app, 10)
    scope = http_scope([(b"host", b"127.0.0.1"), (b"content-length", b"10")])
    assert status(call(app, scope, (b"x" * 5, b"x" * 5))) == HTTPStatus.OK


def test_streamed_body_over_the_limit_after_the_response_started() -> None:
    async def answers_then_reads(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await receive()

    messages = call(BodySizeLimitMiddleware(answers_then_reads, 1), http_scope(), (b"xx",))
    assert [message["type"] for message in messages] == ["http.response.start"]


# ---------------------------------------------------------------- time limit


def test_slow_request_gets_504(caplog: pytest.LogCaptureFixture) -> None:
    async def slow(scope: Scope, receive: Receive, send: Send) -> None:
        await asyncio.sleep(5)

    messages = call(TimeoutMiddleware(slow, 0.05), http_scope())
    assert status(messages) == HTTPStatus.GATEWAY_TIMEOUT
    assert body_json(messages)["error"]["code"] == "timeout"
    assert "request over 0.1 s" in caplog.text


def test_body_limit_override_applies_to_its_prefix_only() -> None:
    app = BodySizeLimitMiddleware(reading_app, 10, overrides=(("/api/uploads/", 100),))
    upload = http_scope([(b"host", b"127.0.0.1"), (b"content-length", b"50")], "/api/uploads/T1")
    other = http_scope([(b"host", b"127.0.0.1"), (b"content-length", b"50")], "/api/results")
    assert status(call(app, upload, (b"x" * 50,))) == HTTPStatus.OK
    assert status(call(app, other, (b"x" * 50,))) == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    too_big = http_scope([(b"host", b"127.0.0.1"), (b"content-length", b"101")], "/api/uploads/T1")
    messages = call(app, too_big, (b"x" * 101,))
    assert status(messages) == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert "100 bytes" in body_json(messages)["error"]["message"]


def test_streamed_body_over_the_override_is_refused() -> None:
    app = BodySizeLimitMiddleware(reading_app, 10, overrides=(("/api/uploads/", 20),))
    messages = call(app, http_scope(path="/api/uploads/T1"), (b"x" * 15, b"x" * 15))
    assert status(messages) == HTTPStatus.REQUEST_ENTITY_TOO_LARGE


def test_timeout_override_gives_its_prefix_more_time() -> None:
    async def a_bit_slow(scope: Scope, receive: Receive, send: Send) -> None:
        await asyncio.sleep(0.2)
        await ok_app(scope, receive, send)

    app = TimeoutMiddleware(a_bit_slow, 0.05, overrides=(("/api/uploads/", 5.0),))
    assert status(call(app, http_scope(path="/api/uploads/T1"))) == HTTPStatus.OK
    assert status(call(app, http_scope(path="/api/results"))) == HTTPStatus.GATEWAY_TIMEOUT


def test_timeout_after_the_response_started_sends_nothing_more() -> None:
    async def starts_then_hangs(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await asyncio.sleep(5)

    messages = call(TimeoutMiddleware(starts_then_hangs, 0.05), http_scope())
    assert [message["type"] for message in messages] == ["http.response.start"]


def test_timeout_error_raised_by_the_app_itself_is_not_a_504() -> None:
    async def raises(scope: Scope, receive: Receive, send: Send) -> None:
        raise TimeoutError

    with pytest.raises(TimeoutError):
        call(TimeoutMiddleware(raises, 5), http_scope())


# ---------------------------------------------------------------- host check


@pytest.mark.parametrize(
    "host",
    [b"127.0.0.1", b"127.0.0.1:8000", b"LOCALHOST:5173", b"api:8000"],
)
def test_allowed_hosts_pass(host: bytes) -> None:
    app = HostCheckMiddleware(ok_app, ("127.0.0.1", "localhost", "api"))
    assert status(call(app, http_scope([(b"host", host)]))) == HTTPStatus.OK


@pytest.mark.parametrize(
    "headers",
    [
        [(b"host", b"evil.example")],
        [(b"host", b"127.0.0.1.evil.example")],
        [(b"host", b"[::1]:8000")],
        [(b"host", b"")],
        [],
        [(b"host", b"127.0.0.1"), (b"host", b"evil.example")],
    ],
    ids=repr,
)
def test_other_hosts_are_refused(headers: list[tuple[bytes, bytes]]) -> None:
    app = HostCheckMiddleware(ok_app, ("127.0.0.1", "localhost"))
    messages = call(app, http_scope(headers))
    assert status(messages) == HTTPStatus.BAD_REQUEST
    assert body_json(messages)["error"]["code"] == "bad_host"


# ---------------------------------------------------------------- headers and error shield


def test_security_headers_replace_earlier_values() -> None:
    async def weak(scope: Scope, receive: Receive, send: Send) -> None:
        headers = [(b"X-Frame-Options", b"ALLOWALL"), (b"x-custom", b"1")]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    messages = call(SecurityHeadersMiddleware(weak), http_scope())
    headers = messages[0]["headers"]
    assert (b"X-Frame-Options", b"ALLOWALL") not in headers
    assert (b"x-custom", b"1") in headers
    for header in SECURITY_HEADERS:
        assert header in headers


def test_error_shield_hides_the_exception_and_logs_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def broken(scope: Scope, receive: Receive, send: Send) -> None:
        raise RuntimeError("secret detail /srv/changetwin/api/store.py")

    with caplog.at_level(logging.ERROR):
        messages = call(ErrorShieldMiddleware(broken), http_scope())
    assert status(messages) == HTTPStatus.INTERNAL_SERVER_ERROR
    body = messages[1]["body"].decode()
    assert "secret" not in body
    assert "Traceback" not in body
    assert body_json(messages)["error"]["code"] == "internal_error"
    assert "secret detail" in caplog.text
    assert "Traceback" in caplog.text


def test_error_shield_after_the_response_started_only_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def breaks_late(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("late")

    messages = call(ErrorShieldMiddleware(breaks_late), http_scope())
    assert [message["type"] for message in messages] == ["http.response.start"]
    assert "late" in caplog.text


@pytest.mark.parametrize(
    "factory",
    [
        SecurityHeadersMiddleware,
        ErrorShieldMiddleware,
        lambda app: HostCheckMiddleware(app, ()),
        lambda app: RateLimitMiddleware(app, RateLimiter(1, 1.0), ()),
        lambda app: BodySizeLimitMiddleware(app, 0),
        lambda app: TimeoutMiddleware(app, 1.0),
    ],
)
def test_non_http_scopes_pass_through(factory: object) -> None:
    assert callable(factory)
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(factory(lifespan_app)({"type": "lifespan"}, receive, send))
    assert sent == [{"type": "lifespan.startup.complete"}]
