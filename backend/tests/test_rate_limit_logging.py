"""Tests for Phase 9 readiness helpers: rate limiting, structured logging, error tracking,
and graceful degradation of /api/v1/status."""

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor

import fakeredis
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.deps import get_db
from app.core.errors import RequestContextMiddleware, capture_exception
from app.core.logging import JsonFormatter
from app.core.rate_limit import RedisSlidingWindowRateLimiter, enforce_rate_limit
from app.main import app


def test_sliding_window_rate_limiter_enforces_limit_and_recovers() -> None:
    server = fakeredis.FakeServer()
    redis_a = fakeredis.FakeRedis(server=server, decode_responses=True)
    redis_b = fakeredis.FakeRedis(server=server, decode_responses=True)
    limiter = RedisSlidingWindowRateLimiter(
        redis_a, name="chat", max_requests=2, window_seconds=10
    )
    second_worker = RedisSlidingWindowRateLimiter(
        redis_b, name="chat", max_requests=2, window_seconds=10
    )
    key = f"rainburst:rate-limit:chat:{hashlib.sha256(b'client-a').hexdigest()}"
    assert limiter.check("client-a", now_ms=100_000).allowed is True
    assert redis_a.pttl(key) > 0
    assert second_worker.check("client-a", now_ms=102_000).allowed is True
    blocked = limiter.check("client-a", now_ms=103_000)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds == 7
    assert redis_a.pttl(key) > 0
    # Another client has its own bucket.
    assert limiter.check("client-b", now_ms=103_000).allowed is True
    # After the first request expires, a new request is allowed.
    assert limiter.check("client-a", now_ms=110_001).allowed is True


def test_rate_limit_repairs_a_key_without_ttl_and_limits_concurrent_requests() -> None:
    server = fakeredis.FakeServer()
    redis_client = fakeredis.FakeRedis(server=server, decode_responses=True)
    limiter = RedisSlidingWindowRateLimiter(
        redis_client, name="reports", max_requests=5, window_seconds=10
    )
    client_id = "concurrent-client"
    key = f"rainburst:rate-limit:reports:{hashlib.sha256(client_id.encode()).hexdigest()}"
    redis_client.zadd(key, {"legacy": 100_000})
    redis_client.persist(key)
    assert redis_client.pttl(key) == -1

    assert limiter.check(client_id, now_ms=100_001).allowed
    assert redis_client.pttl(key) > 0

    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(
            pool.map(lambda _: limiter.check("burst", now_ms=100_000), range(50))
        )
    assert sum(result.allowed for result in results) == 5


def test_rate_limit_fails_closed_when_redis_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import rate_limit

    class UnavailableRedis:
        def eval(self, *_args: object) -> None:
            raise RedisError("connection refused")

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/chat",
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 1234),
        }
    )
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: UnavailableRedis())

    with pytest.raises(HTTPException) as error:
        enforce_rate_limit("chat", request, max_requests=1, window_seconds=60)

    assert error.value.status_code == 503
    assert error.value.headers["Retry-After"] == "1"


def test_forwarded_client_ip_is_trusted_only_from_configured_proxy() -> None:
    probe = FastAPI()

    @probe.get("/client")
    def get_client_ip(request: Request) -> dict[str, str]:
        return {"ip": request.client.host if request.client else "unknown"}

    app_with_proxy = ProxyHeadersMiddleware(probe, trusted_hosts="192.0.2.10/32")
    trusted_client = TestClient(app_with_proxy, client=("192.0.2.10", 1234))
    untrusted_client = TestClient(app_with_proxy, client=("203.0.113.20", 1234))

    trusted = trusted_client.get("/client", headers={"X-Forwarded-For": "198.51.100.5"})
    untrusted = untrusted_client.get(
        "/client", headers={"X-Forwarded-For": "198.51.100.6"}
    )

    assert trusted.json()["ip"] == "198.51.100.5"
    assert untrusted.json()["ip"] == "203.0.113.20"


def test_chat_rate_limit_blocks_normal_but_never_emergency(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import chat
    from app.core.config import get_settings

    monkeypatch.setenv("CHAT_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("CHAT_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setattr(chat, "_chat_available", lambda: False)
    get_settings.cache_clear()
    original_enforce_rate_limit = chat.enforce_rate_limit
    rate_limit_calls = 0

    def count_rate_limit(
        name: str,
        request: Request,
        *,
        max_requests: int,
        window_seconds: int,
    ) -> None:
        nonlocal rate_limit_calls
        rate_limit_calls += 1
        original_enforce_rate_limit(
            name, request, max_requests=max_requests, window_seconds=window_seconds
        )

    monkeypatch.setattr(chat, "enforce_rate_limit", count_rate_limit)

    sid = "00000000-0000-4000-8000-000000000099"
    first = client.post("/api/v1/chat", json={"session_id": sid, "message": "ฝนจะตกไหม"})
    assert first.status_code == 503  # passed rate limit, hit "not configured"
    second = client.post("/api/v1/chat", json={"session_id": sid, "message": "ฝนจะตกไหม"})
    assert second.status_code == 429
    assert int(second.headers["Retry-After"]) >= 1

    # Emergency messages bypass rate limiting (CLAUDE.md iron rule 5).
    emergency = client.post(
        "/api/v1/chat", json={"session_id": sid, "message": "ช่วยด้วย น้ำท่วมถึงคอ"}
    )
    assert emergency.status_code == 200
    assert "191" in emergency.text
    assert rate_limit_calls == 2


def test_reports_rate_limit_returns_429(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    del seeded
    monkeypatch.setenv("REPORT_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("REPORT_RATE_LIMIT_WINDOW_SECONDS", "60")
    from app.core.config import get_settings

    get_settings.cache_clear()

    first = client.post("/api/v1/reports", data={"area_id": "990101", "flooded": "true"})
    assert first.status_code == 200
    second = client.post("/api/v1/reports", data={"area_id": "990101", "flooded": "false"})
    assert second.status_code == 429
    assert int(second.headers["Retry-After"]) >= 1


def test_json_formatter_emits_valid_single_line_json() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    record.request_id = "req-123"
    record.status_code = 200
    rendered = formatter.format(record)
    assert "\n" not in rendered
    parsed = json.loads(rendered)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "app.test"
    assert parsed["message"] == "hello world"
    assert parsed["request_id"] == "req-123"
    assert parsed["status_code"] == 200


def test_request_context_middleware_sets_request_id_and_sanitizes_500(
    caplog: pytest.LogCaptureFixture,
) -> None:
    probe = FastAPI()
    probe.add_middleware(RequestContextMiddleware)

    @probe.get("/boom/{private}")
    def boom(private: str) -> dict[str, str]:
        raise RuntimeError(private)

    client = TestClient(probe, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR):
        response = client.get(
            "/boom/secret-internal-detail", headers={"X-Request-ID": "trace-abc"}
        )
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-abc"
    body = response.json()
    assert body == {"detail": "Internal server error", "request_id": "trace-abc"}
    assert "secret-internal-detail" not in response.text
    assert "secret-internal-detail" not in caplog.text
    assert "unhandled exception" in caplog.text


def test_error_tracking_event_does_not_include_exception_details(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.core.config import get_settings
    from app.core.logging import request_id_var

    monkeypatch.delenv("ERROR_TRACKING_WEBHOOK_URL", raising=False)
    get_settings.cache_clear()
    request_id_var.set("request-123")
    try:
        with caplog.at_level(logging.ERROR):
            event = capture_exception(
                RuntimeError("secret-internal-detail"),
                method="GET",
                path="/example",
            )
    finally:
        request_id_var.set(None)

    assert event["request_id"] == "request-123"
    assert event["error_type"] == "RuntimeError"
    assert "secret-internal-detail" not in str(event)
    assert "secret-internal-detail" not in caplog.text
    assert set(event) == {
        "timestamp",
        "event",
        "request_id",
        "method",
        "path",
        "error_type",
        "frames",
    }


def test_error_webhook_retries_and_flushes_without_leaking_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import errors

    calls = 0

    def flaky_post(url: str, payload: dict[str, object]) -> None:
        nonlocal calls
        calls += 1
        assert url == "https://errors.example/ingest"
        assert "secret" not in str(payload)
        if calls < 3:
            raise OSError("secret connection detail")

    monkeypatch.setattr(errors, "_post_webhook", flaky_post)
    monkeypatch.setattr(errors.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(errors.random, "uniform", lambda _a, _b: 0.1)

    assert errors._deliver_with_retries(
        "https://errors.example/ingest", {"error_type": "RuntimeError"}
    )
    assert calls == 3


def test_error_webhook_queue_flushes_using_one_background_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading

    from app.core import errors

    delivered = threading.Event()
    monkeypatch.setattr(errors, "_post_webhook", lambda _url, _payload: delivered.set())

    errors._enqueue_webhook(
        "https://errors.example/ingest", {"event": "unhandled_exception"}
    )

    assert errors.flush_error_events(timeout=1)
    assert delivered.is_set()


def test_error_webhook_requires_https_and_bounds_queue(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import queue

    from app.core import errors
    from app.core.config import get_settings

    test_queue: queue.Queue[tuple[str, dict[str, object]]] = queue.Queue(maxsize=1)
    test_queue.put_nowait(("https://errors.example/ingest", {}))
    monkeypatch.setattr(errors, "_delivery_queue", test_queue)
    monkeypatch.setenv("ERROR_TRACKING_WEBHOOK_URL", "http://errors.example/ingest")
    get_settings.cache_clear()
    before = errors.get_dropped_delivery_count()
    with caplog.at_level(logging.ERROR):
        event = capture_exception(RuntimeError("secret"), method="POST", path="/example")
    assert "secret" not in caplog.text
    assert event["error_type"] == "RuntimeError"
    assert errors.get_dropped_delivery_count() == before + 1

    monkeypatch.setenv("ERROR_TRACKING_WEBHOOK_URL", "https://errors.example/ingest")
    get_settings.cache_clear()
    capture_exception(RuntimeError("secret"), method="POST", path="/example")
    assert errors.get_dropped_delivery_count() == before + 2

    monkeypatch.setenv("ERROR_TRACKING_WEBHOOK_URL", "https://[invalid")
    get_settings.cache_clear()
    capture_exception(RuntimeError("secret"), method="POST", path="/example")
    assert errors.get_dropped_delivery_count() == before + 3


def test_status_degrades_gracefully_when_db_queries_fail() -> None:
    class BrokenSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("db down"))

        def rollback(self) -> None:
            pass

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        client = TestClient(app)
        response = client.get("/api/v1/status")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    body = response.json()
    assert body["mode"] == "down"
    assert body["areas"] == []
    assert isinstance(body["sources"], list)
    assert body["components"]["database"]["status"] == "down"
