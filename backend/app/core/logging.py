import contextvars
import json
import logging
from datetime import UTC, datetime
from typing import Any

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
HANDLER_NAME = "rainburst-stderr"

# Bound per HTTP request by the error/request middleware.
request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "rainburst_request_id", default=None
)

_EXTRA_FIELDS = (
    "request_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "event",
    "error_type",
    "dropped_count",
    "pending_count",
)


class JsonFormatter(logging.Formatter):
    """Render every log record as one single-line UTF-8 JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None) or request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        for field in _EXTRA_FIELDS:
            if field == "request_id":
                continue
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _build_formatter(log_format: str) -> logging.Formatter:
    if log_format == "json":
        return JsonFormatter()
    return logging.Formatter(LOG_FORMAT)


def configure_logging(level: str, log_format: str = "text") -> None:
    """Send every log record to stderr at the given level ("text" or "json").

    Safe to call more than once. Handlers installed by others (pytest's log capture,
    for example) are left in place.
    """
    root = logging.getLogger()
    root.setLevel(level)
    existing = next((h for h in root.handlers if h.get_name() == HANDLER_NAME), None)
    if existing is not None:
        existing.setFormatter(_build_formatter(log_format))
        return
    handler = logging.StreamHandler()
    handler.set_name(HANDLER_NAME)
    handler.setFormatter(_build_formatter(log_format))
    root.addHandler(handler)
