"""Request tracing, structured access logs and optional webhook error tracking (stdlib only)."""

import atexit
import json
import logging
import queue
import random
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import get_settings
from app.core.logging import request_id_var

logger = logging.getLogger("app.errors")
access_logger = logging.getLogger("app.access")
_WEBHOOK_TIMEOUT_SECONDS = 3.0
_WEBHOOK_QUEUE_SIZE = 1000
_WEBHOOK_ATTEMPTS = 3
_delivery_queue: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(
    maxsize=_WEBHOOK_QUEUE_SIZE
)
_delivery_condition = threading.Condition()
_pending_deliveries = 0
_dropped_deliveries = 0
_worker_lock = threading.Lock()
_worker_started = False


class _HTTPSOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if urlsplit(newurl).scheme.lower() != "https":
            raise urllib.error.URLError("non-HTTPS redirect rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _is_https_webhook(url: str) -> bool:
    try:
        parsed_url = urlsplit(url)
    except ValueError:
        return False
    return (
        parsed_url.scheme.lower() == "https"
        and bool(parsed_url.hostname)
        and parsed_url.username is None
        and parsed_url.password is None
    )


def _post_webhook(url: str, payload: dict[str, Any]) -> None:
    if not _is_https_webhook(url):
        raise ValueError("error tracking webhook must be an HTTPS URL")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(_HTTPSOnlyRedirectHandler())
    with opener.open(req, timeout=_WEBHOOK_TIMEOUT_SECONDS):
        pass


def _record_dropped_delivery(error_type: str) -> None:
    global _dropped_deliveries
    with _delivery_condition:
        _dropped_deliveries += 1
        dropped = _dropped_deliveries
    logger.error(
        "error tracking event dropped",
        extra={
            "event": "error_tracking_dropped",
            "error_type": error_type,
            "dropped_count": dropped,
        },
    )


def _deliver_with_retries(url: str, payload: dict[str, Any]) -> bool:
    for attempt in range(_WEBHOOK_ATTEMPTS):
        try:
            _post_webhook(url, payload)
            return True
        except Exception as error:
            if attempt + 1 == _WEBHOOK_ATTEMPTS:
                _record_dropped_delivery(type(error).__name__)
                return False
            time.sleep((2**attempt * 0.25) + random.uniform(0, 0.25))
    return False


def _delivery_worker() -> None:
    global _pending_deliveries
    while True:
        url, event = _delivery_queue.get()
        try:
            _deliver_with_retries(url, event)
        finally:
            _delivery_queue.task_done()
            with _delivery_condition:
                _pending_deliveries -= 1
                _delivery_condition.notify_all()


def _ensure_delivery_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        worker = threading.Thread(
            target=_delivery_worker, name="error-tracking-webhook", daemon=True
        )
        worker.start()
        _worker_started = True


def _enqueue_webhook(url: str, event: dict[str, Any]) -> None:
    global _pending_deliveries
    with _delivery_condition:
        try:
            _delivery_queue.put_nowait((url, event))
        except queue.Full:
            dropped = True
        else:
            _pending_deliveries += 1
            dropped = False
    if dropped:
        _record_dropped_delivery("QueueFull")
        return
    _ensure_delivery_worker()


def _safe_frames(error: BaseException) -> list[dict[str, str | int]]:
    frames = traceback.extract_tb(error.__traceback__)[-8:]
    return [
        {
            "file": frame.filename.rsplit("/", 1)[-1][:100],
            "function": frame.name[:100],
            "line": frame.lineno or 0,
        }
        for frame in frames
    ]


def _safe_method(method: str | None) -> str | None:
    if method is None:
        return None
    normalized = method.upper()
    return normalized if re.fullmatch(r"[A-Z]{1,16}", normalized) else "OTHER"


def _safe_path(path: str | None) -> str | None:
    if (
        path is None
        or len(path) > 160
        or not path.startswith("/")
        or "?" in path
        or "#" in path
        or not re.fullmatch(r"/[A-Za-z0-9_./{}-]*", path)
    ):
        return None
    return path


def capture_exception(
    error: BaseException,
    *,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    """Emit a structured error event and forward it to the configured webhook (if any).

    Event fields are allow-listed; exception text, arguments, locals and request data are omitted.
    """
    rid = request_id or request_id_var.get()
    event: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "event": "unhandled_exception",
        "request_id": rid,
        "method": _safe_method(method),
        "path": _safe_path(path),
        "error_type": type(error).__name__,
        "frames": _safe_frames(error),
    }
    logger.error(
        "unhandled exception",
        extra={
            "event": "unhandled_exception",
            "request_id": rid,
            "method": event["method"],
            "path": event["path"],
            "error_type": event["error_type"],
        },
    )
    webhook_url = get_settings().error_tracking_webhook_url.strip()
    if webhook_url:
        if not _is_https_webhook(webhook_url):
            _record_dropped_delivery("InvalidWebhookURL")
        else:
            _enqueue_webhook(webhook_url, event)
    return event


def get_dropped_delivery_count() -> int:
    """Return the number of error events rejected or exhausted by webhook delivery."""
    with _delivery_condition:
        return _dropped_deliveries


def flush_error_events(timeout: float = 15.0) -> bool:
    """Wait for queued webhook deliveries to finish, up to timeout seconds."""
    deadline = time.monotonic() + timeout
    with _delivery_condition:
        while _pending_deliveries:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            _delivery_condition.wait(remaining)
    return True


def _shutdown_error_tracker() -> None:
    if flush_error_events():
        return
    with _delivery_condition:
        pending = _pending_deliveries
    logger.error(
        "error tracking queue did not drain before shutdown",
        extra={"event": "error_tracking_shutdown_timeout", "pending_count": pending},
    )


atexit.register(_shutdown_error_tracker)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-ID and emit a structured access log line for every HTTP request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_id = request.headers.get("x-request-id", "").strip()
        request_id = (
            incoming_id
            if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", incoming_id)
            else uuid4().hex
        )
        token = request_id_var.set(request_id)
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as error:
            duration_ms = round((time.monotonic() - started) * 1000, 2)
            route = request.scope.get("route")
            route_path = getattr(route, "path", None)
            capture_exception(
                error,
                request_id=request_id,
                method=request.method,
                path=route_path if isinstance(route_path, str) else None,
            )
            access_logger.error(
                "%s %s -> 500 (%.2f ms)",
                request.method,
                route_path if isinstance(route_path, str) else "<unmatched>",
                duration_ms,
                extra={
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": route_path if isinstance(route_path, str) else "<unmatched>",
                    "status_code": 500,
                    "duration_ms": duration_ms,
                },
            )
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error", "request_id": request_id},
                headers={"X-Request-ID": request_id},
            )
        finally:
            request_id_var.reset(token)

        duration_ms = round((time.monotonic() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        access_logger.info(
            "%s %s -> %d (%.2f ms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            extra={
                "event": "http_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response
