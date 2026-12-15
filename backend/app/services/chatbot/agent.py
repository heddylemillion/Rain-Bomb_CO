"""Anthropic tool-use loop and streaming response tokens."""

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from anthropic import AsyncAnthropic
from anthropic.types import (
    ContentBlockParam,
    MessageParam,
    ToolResultBlockParam,
    ToolUnionParam,
)
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import ChatLog
from app.schemas.chat import ChatRequest
from app.services.alerts.templates_th import TemplateError
from app.services.chatbot.rag.embeddings import EmbeddingError
from app.services.chatbot.tools import execute_tool

logger = logging.getLogger(__name__)
SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system_th.md"
MAX_TOOL_ROUNDS = 5
MAX_TOKENS = 1200
MAX_HISTORY_TURNS = 6

TOOLS: list[ToolUnionParam] = [
    {
        "name": "get_risk",
        "description": "อ่านคะแนนความเสี่ยงล่าสุดจาก Risk Engine ของตำบล",
        "input_schema": {
            "type": "object",
            "properties": {"area_id": {"type": "integer"}},
            "required": ["area_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_forecast",
        "description": "อ่านข้อมูลพยากรณ์ฝนที่จัดเก็บไว้ของตำบล",
        "input_schema": {
            "type": "object",
            "properties": {"area_id": {"type": "integer"}},
            "required": ["area_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_canal_level",
        "description": "อ่านระดับน้ำคลองล่าสุดที่จัดเก็บไว้ของตำบล",
        "input_schema": {
            "type": "object",
            "properties": {"area_id": {"type": "integer"}},
            "required": ["area_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_action_template",
        "description": "อ่านรายการเตรียมตัวที่มีอยู่ตามระดับความเสี่ยงและประเภทผู้ใช้",
        "input_schema": {
            "type": "object",
            "properties": {
                "tier": {"type": "string", "enum": ["medium", "high"]},
                "user_type": {"type": "string"},
            },
            "required": ["tier"],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_shelter",
        "description": "ตรวจว่ามีชุดข้อมูลศูนย์พักพิงใกล้พิกัดที่ให้มาหรือไม่",
        "input_schema": {
            "type": "object",
            "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}},
            "required": ["lat", "lon"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_knowledge",
        "description": "ค้นเอกสารความรู้ที่นำเข้าไว้ในระบบ พร้อมแหล่งที่มา",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]


class ChatbotError(RuntimeError):
    """A chatbot request cannot complete with the available configuration or tools."""


@dataclass
class ChatRun:
    """Metadata collected for ChatLog while the response is streamed."""

    tools_called: list[dict[str, Any]] = field(default_factory=list)
    data_version: str | None = None


def _system_prompt() -> str:
    try:
        return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    except OSError as error:
        raise ChatbotError(f"cannot read chatbot system prompt: {error}") from error


def _client(settings: Settings) -> AsyncAnthropic:
    api_key = settings.openrouter_api_key.get_secret_value()
    if not api_key or not settings.openrouter_model.strip():
        raise ChatbotError("OPENROUTER_API_KEY and OPENROUTER_MODEL must be configured")
    return AsyncAnthropic(auth_token=api_key, base_url=settings.openrouter_base_url)


def _assistant_content(content: list[Any]) -> list[ContentBlockParam]:
    blocks: list[ContentBlockParam] = []
    for block in content:
        if block.type == "text":
            blocks.append({"type": "text", "text": block.text})
        elif block.type == "tool_use":
            blocks.append(
                {
                    "type": "tool_use",
                    "id": block.id,
                    "name": block.name,
                    "input": block.input,
                }
            )
    return blocks


async def stream_answer(
    request: ChatRequest,
    db: Session,
    now: datetime,
    run: ChatRun,
) -> AsyncIterator[str]:
    """Stream model text and execute bounded read-only tools until the answer is complete."""
    settings = get_settings()
    context = (
        f"\n\n[รหัสตำบลที่ผู้ใช้เลือก: {request.area_id}]"
        if request.area_id is not None
        else ""
    )
    try:
        history = db.scalars(
            select(ChatLog)
            .where(ChatLog.session_id == str(request.session_id))
            .order_by(ChatLog.created_at.desc(), ChatLog.id.desc())
            .limit(MAX_HISTORY_TURNS)
        ).all()
    except SQLAlchemyError as error:
        logger.exception("Could not load chatbot conversation history")
        raise ChatbotError("conversation history could not be loaded") from error
    messages: list[MessageParam] = []
    for turn in reversed(history):
        messages.extend(
            [
                {"role": "user", "content": turn.question},
                {"role": "assistant", "content": turn.answer},
            ]
        )
    messages.append({"role": "user", "content": request.message + context})

    async with _client(settings) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            async with client.messages.stream(
                model=settings.openrouter_model,
                max_tokens=MAX_TOKENS,
                system=_system_prompt(),
                tools=TOOLS,
                messages=messages,
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                response = await stream.get_final_message()

            tool_blocks = [block for block in response.content if block.type == "tool_use"]
            if not tool_blocks:
                return
            messages.append({"role": "assistant", "content": _assistant_content(response.content)})
            results: list[ToolResultBlockParam] = []
            for block in tool_blocks:
                try:
                    result = execute_tool(block.name, block.input, db=db, now=now)
                except (SQLAlchemyError, EmbeddingError, TemplateError) as error:
                    logger.exception("Chatbot tool failed: %s", block.name)
                    result = {
                        "status": "error",
                        "message": "เครื่องมืออ่านข้อมูลไม่สำเร็จ โปรดแจ้งว่าข้อมูลส่วนนี้ยังตรวจสอบไม่ได้",
                    }
                    if isinstance(error, EmbeddingError):
                        result["message"] = "ค้นเอกสารความรู้ไม่สำเร็จ จึงยังยืนยันแหล่งอ้างอิงไม่ได้"
                run.tools_called.append({"name": block.name, "result": result})
                data_version = result.get("data_version")
                if isinstance(data_version, str):
                    run.data_version = data_version
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result, ensure_ascii=False),
                        "is_error": result.get("status") == "error",
                    }
                )
            messages.append({"role": "user", "content": results})
    raise ChatbotError(f"model exceeded the {MAX_TOOL_ROUNDS}-round tool limit")
