"""Request tracing, structured access logs and optional webhook error tracking (stdlib only)."""

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any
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


def _post_webhook(url: str, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=_WEBHOOK_TIMEOUT_SECONDS):
            pass
    except (urllib.error.URLError, TimeoutError, OSError):
        logger.warning("error tracking webhook delivery failed", extra={"event": "webhook_error"})


def capture_exception(
    error: BaseException,
    *,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    """Emit a structured error event and forward it to the configured webhook (if any).

    Never logs request bodies, headers or secrets.
    """
    rid = request_id or request_id_var.get()
    event: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "event": "unhandled_exception",
        "request_id": rid,
        "method": method,
        "path": path,
        "error_type": type(error).__name__,
    }
    logger.error(
        "unhandled %s on %s %s",
        type(error).__name__,
        method or "-",
        path or "-",
        exc_info=(type(error), error, error.__traceback__),
        extra={
            "event": "unhandled_exception",
            "request_id": rid,
            "method": method,
            "path": path,
        },
    )
    webhook_url = get_settings().error_tracking_webhook_url.strip()
    if webhook_url.startswith(("https://", "http://")):
        thread = threading.Thread(target=_post_webhook, args=(webhook_url, event), daemon=True)
        thread.start()
    return event


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-ID and emit a structured access log line for every HTTP request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_id = request.headers.get("x-request-id", "").strip()
        request_id = incoming_id[:64] if incoming_id else uuid4().hex
        token = request_id_var.set(request_id)
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as error:
            duration_ms = round((time.monotonic() - started) * 1000, 2)
            capture_exception(
                error,
                request_id=request_id,
                method=request.method,
                path=request.url.path,
            )
            access_logger.error(
                "%s %s -> 500 (%.2f ms)",
                request.method,
                request.url.path,
                duration_ms,
                extra={
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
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
