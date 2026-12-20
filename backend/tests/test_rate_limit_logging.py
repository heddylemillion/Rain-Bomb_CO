"""Tests for Phase 9 readiness helpers: rate limiting, structured logging, error tracking,
and graceful degradation of /api/v1/status."""

import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.errors import RequestContextMiddleware, capture_exception
from app.core.logging import JsonFormatter
from app.core.rate_limit import SlidingWindowRateLimiter
from app.main import app


def test_sliding_window_rate_limiter_enforces_limit_and_recovers() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10)
    assert limiter.check("client-a", now=100.0).allowed is True
    assert limiter.check("client-a", now=102.0).allowed is True
    blocked = limiter.check("client-a", now=103.0)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds == 7
    # Another client has its own bucket.
    assert limiter.check("client-b", now=103.0).allowed is True
    # After the first request expires, a new request is allowed.
    assert limiter.check("client-a", now=110.1).allowed is True


def test_chat_rate_limit_blocks_normal_but_never_emergency(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import chat
    from app.core.config import get_settings

    monkeypatch.setenv("CHAT_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("CHAT_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setattr(chat, "_chat_available", lambda: False)
    get_settings.cache_clear()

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

    @probe.get("/boom")
    def boom() -> dict[str, str]:
        raise RuntimeError("secret-internal-detail")

    client = TestClient(probe, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR):
        response = client.get("/boom", headers={"X-Request-ID": "trace-abc"})
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-abc"
    body = response.json()
    assert body == {"detail": "Internal server error", "request_id": "trace-abc"}
    assert "secret-internal-detail" not in response.text
    assert "unhandled RuntimeError" in caplog.text


def test_error_tracking_event_does_not_include_exception_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings
    from app.core.logging import request_id_var

    monkeypatch.delenv("ERROR_TRACKING_WEBHOOK_URL", raising=False)
    get_settings.cache_clear()
    request_id_var.set("request-123")
    try:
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
    assert "traceback" not in event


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
    assert response.status_code == 200
    body = response.json()
    assert body["areas"] == []
    assert isinstance(body["sources"], list)
    assert all(src["is_stale"] is True for src in body["sources"])
