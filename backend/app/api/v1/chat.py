"""POST /api/v1/chat: emergency-first Thai chatbot response as server-sent events."""

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import uuid4

from anthropic import APIError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.config import get_settings
from app.core.pii import redact_pii
from app.core.rate_limit import enforce_rate_limit
from app.models import ChatAudit
from app.schemas.chat import ChatRequest
from app.schemas.common import ErrorResponse
from app.services.chatbot.agent import ChatbotError, ChatRun, stream_answer
from app.services.chatbot.emergency import emergency_response
from app.services.chatbot.grounding import collect_tool_facts, validate_answer
from app.services.system_health import record_component_health

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/chat", tags=["chat"])
_UNGROUNDED_ANSWER = (
    "ขออภัย ระบบตรวจสอบตัวเลขในคำตอบกับข้อมูลต้นทางไม่ได้ จึงยังยืนยันข้อมูลนี้ไม่ได้ โปรดปฏิบัติตามประกาศทางการ"
)


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chat_available() -> bool:
    settings = get_settings()
    return bool(
        settings.openrouter_api_key.get_secret_value() and settings.openrouter_model.strip()
    )


async def _response_stream(
    request: ChatRequest, db: Session, now: datetime, emergency: str | None
) -> AsyncIterator[str]:
    if emergency is not None:
        yield _event("token", {"text": emergency})
        yield _event("done", {"session_id": str(request.session_id)})
        return

    run = ChatRun()
    answer: list[str] = []
    settings = get_settings()
    model_request = request.model_copy(
        update={"message": redact_pii(request.message, settings.emergency_number_list)}
    )
    try:
        async for token in stream_answer(model_request, db, now, run):
            answer.append(token)
    except (APIError, ChatbotError) as error:
        logger.error("Chatbot response failed: %s", type(error).__name__)
        db.rollback()
        record_component_health(
            db,
            "llm",
            "down" if isinstance(error, APIError) else "degraded",
            "provider_error" if isinstance(error, APIError) else "failed",
            now,
        )
        db.commit()
        failure_message = "ขณะนี้แชทตอบไม่ได้ โปรดลองอีกครั้งภายหลัง"
        yield _event(
            "error",
            {"message": failure_message},
        )
        return

    answer_text = "".join(answer)
    record_component_health(db, "llm", "ok", "healthy", now)
    db.commit()
    validation = validate_answer(
        answer_text,
        collect_tool_facts(run.tools_called),
        allowed_numbers=get_settings().emergency_number_list,
    )
    if validation.unsupported_numbers or (
        validation.missing_timestamp and validation.timestamp_to_append is None
    ):
        answer_text = _UNGROUNDED_ANSWER
    elif validation.missing_timestamp:
        answer_text = f"{answer_text.rstrip()} อัปเดตเมื่อ {validation.timestamp_to_append}"

    yield _event("token", {"text": answer_text})
    yield _event("done", {"session_id": str(request.session_id)})


@router.post(
    "",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-sent events: token, done, or error",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    summary="Stream a Thai chatbot response",
)
def chat(
    request: ChatRequest,
    http_request: Request,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> StreamingResponse:
    """Emergency phrases are answered from config before an LLM request can be made."""
    settings = get_settings()
    emergency = emergency_response(request.message, settings.emergency_number_list)
    if emergency is None:
        # Never rate-limit emergency responses (CLAUDE.md iron rule 5).
        enforce_rate_limit(
            "chat",
            http_request,
            max_requests=getattr(settings, "chat_rate_limit_requests", 20),
            window_seconds=getattr(settings, "chat_rate_limit_window_seconds", 60),
        )
        if not _chat_available():
            raise HTTPException(
                status_code=503,
                detail="Chatbot is not configured; set OPENROUTER_API_KEY and OPENROUTER_MODEL",
            )
    try:
        db.add(
            ChatAudit(
                request_id=uuid4().hex,
                category="emergency" if emergency is not None else "normal",
            )
        )
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.error("Could not record chatbot request metadata: %s", type(error).__name__)
        raise HTTPException(
            status_code=503, detail="Chat request could not be recorded"
        ) from error
    return StreamingResponse(
        _response_stream(request, db, now, emergency),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
