"""POST /api/v1/chat: emergency-first Thai chatbot response as server-sent events."""

import json
import logging
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from anthropic import APIError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.config import get_settings
from app.core.rate_limit import enforce_rate_limit
from app.models import ChatLog
from app.schemas.chat import ChatRequest
from app.schemas.common import ErrorResponse
from app.services.chatbot.agent import ChatbotError, ChatRun, stream_answer
from app.services.chatbot.emergency import emergency_response
from app.services.chatbot.grounding import collect_tool_facts, validate_answer

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/chat", tags=["chat"])
_PHONE_NUMBER = re.compile(r"(?<!\d)(?:\+?66[- ]?|0)[0-9][0-9 -]{7,10}[0-9](?!\d)")
_NAME_INTRO = re.compile(
    r"(?:ฉันชื่อ|ผมชื่อ|ดิฉันชื่อ|ชื่อของฉันคือ)\s*[\u0E00-\u0E7F]{2,20}"
    r"|my name is\s+[a-z][a-z'-]{1,30}",
    re.IGNORECASE,
)
_UNGROUNDED_ANSWER = (
    "ขออภัย ระบบตรวจสอบตัวเลขในคำตอบกับข้อมูลต้นทางไม่ได้ จึงยังยืนยันข้อมูลนี้ไม่ได้ โปรดปฏิบัติตามประกาศทางการ"
)


def _sanitize_for_log(value: str) -> str:
    value = _PHONE_NUMBER.sub("[เบอร์โทร]", value)
    return _NAME_INTRO.sub("[ชื่อ]", value)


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
        db.add(
            ChatLog(
                session_id=str(request.session_id),
                question=_sanitize_for_log(request.message),
                answer=_sanitize_for_log(emergency),
                tools_called=[],
                data_version=None,
            )
        )
        db.commit()
        yield _event("token", {"text": emergency})
        yield _event("done", {"session_id": str(request.session_id)})
        return

    run = ChatRun()
    answer: list[str] = []
    model_request = request.model_copy(update={"message": _sanitize_for_log(request.message)})
    try:
        async for token in stream_answer(model_request, db, now, run):
            answer.append(token)
    except (APIError, ChatbotError):
        logger.exception("Chatbot response failed")
        db.rollback()
        failure_message = "ขณะนี้แชทตอบไม่ได้ โปรดลองอีกครั้งภายหลัง"
        failed_tools = [*run.tools_called, {"name": "agent", "result": {"status": "error"}}]
        db.add(
            ChatLog(
                session_id=str(request.session_id),
                question=_sanitize_for_log(request.message),
                answer=failure_message,
                tools_called=failed_tools,
                data_version=run.data_version,
            )
        )
        db.commit()
        yield _event(
            "error",
            {"message": failure_message},
        )
        return

    answer_text = "".join(answer)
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

    db.add(
        ChatLog(
            session_id=str(request.session_id),
            question=_sanitize_for_log(request.message),
            answer=_sanitize_for_log(answer_text),
            tools_called=run.tools_called,
            data_version=run.data_version,
        )
    )
    db.commit()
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
    return StreamingResponse(
        _response_stream(request, db, now, emergency),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
