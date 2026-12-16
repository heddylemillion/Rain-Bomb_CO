import logging
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatLog
from app.services.chatbot.agent import ChatRun
from app.services.chatbot.grounding import (
    ToolFacts,
    collect_tool_facts,
    extract_numbers,
    validate_answer,
)


def test_extract_numbers_handles_thai_digits_decimals_commas_and_percentages() -> None:
    assert extract_numbers("๙๙.๕% และ 1,234 โทร 191") == frozenset({"99.5", "1234", "191"})
    assert extract_numbers("1. รายการแรก\n2) รายการสอง\nคะแนน 1.5") == frozenset({"1.5"})


def test_answer_with_tool_number_and_timestamp_passes() -> None:
    facts = collect_tool_facts(
        [{"name": "get_risk", "result": {"score": 87, "updated_at_time": "17:07"}}]
    )

    result = validate_answer("คะแนน 87 อัปเดตเมื่อ 17:07", facts)

    assert result.valid
    assert result.unsupported_numbers == ()
    assert not result.missing_timestamp


def test_unsupported_number_is_reported_without_logging_answer_content(caplog) -> None:
    facts = collect_tool_facts(
        [{"name": "get_risk", "result": {"score": 87, "updated_at_time": "17:07"}}]
    )

    with caplog.at_level(logging.WARNING, logger="app.services.chatbot.grounding"):
        result = validate_answer("คะแนน 92 อัปเดตเมื่อ 17:07", facts)

    assert not result.valid
    assert result.unsupported_numbers == ("92",)
    assert "count=1" in caplog.text
    assert "92" not in caplog.text


def test_missing_timestamp_returns_tool_timestamp_for_append() -> None:
    facts = collect_tool_facts(
        [{"name": "get_risk", "result": {"score": 87, "updated_at_time": "17:07"}}]
    )

    result = validate_answer("คะแนน 87", facts)

    assert not result.valid
    assert result.missing_timestamp
    assert result.timestamp_to_append == "17:07"


def test_answer_without_numbers_passes_and_emergency_number_is_whitelisted() -> None:
    facts = collect_tool_facts(
        [{"name": "get_risk", "result": {"score": 87, "updated_at_time": "17:07"}}]
    )

    assert validate_answer("โปรดติดตามประกาศทางการ", facts).valid
    assert validate_answer("โทร ๑๙๑", ToolFacts(frozenset(), (), None), ("191",)).valid


def test_chat_api_blocks_unsupported_numbers_before_sending_answer(
    client: TestClient, seeded: Session, monkeypatch, caplog
) -> None:
    from app.api.v1 import chat

    session_id = "00000000-0000-4000-8000-000000000009"

    async def fake_stream_answer(_request, _db, _now, run: ChatRun):
        run.tools_called.append(
            {
                "name": "get_risk",
                "result": {"score": 87, "updated_at_time": "17:07"},
            }
        )
        yield "คะแนน 92 อัปเดตเมื่อ 17:07"

    validator_spy = Mock(wraps=validate_answer)
    monkeypatch.setattr(chat, "_chat_available", lambda: True)
    monkeypatch.setattr(chat, "stream_answer", fake_stream_answer)
    monkeypatch.setattr(chat, "validate_answer", validator_spy)

    with caplog.at_level(logging.WARNING, logger="app.services.chatbot.grounding"):
        response = client.post(
            "/api/v1/chat",
            json={"session_id": session_id, "message": "คะแนนความเสี่ยง"},
        )

    assert response.status_code == 200
    assert validator_spy.call_count == 1
    assert "92" not in response.text
    assert "ยังยืนยันข้อมูลนี้ไม่ได้" in response.text
    assert "92" not in caplog.text
    row = seeded.scalar(select(ChatLog).where(ChatLog.session_id == session_id))
    assert row is not None
    assert "92" not in row.answer


def test_chat_api_appends_missing_timestamp_from_tool(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    from app.api.v1 import chat

    session_id = "00000000-0000-4000-8000-000000000010"

    async def fake_stream_answer(_request, _db, _now, run: ChatRun):
        run.tools_called.append(
            {
                "name": "get_risk",
                "result": {"score": 87, "updated_at_time": "17:07"},
            }
        )
        yield "คะแนน 87"

    monkeypatch.setattr(chat, "_chat_available", lambda: True)
    monkeypatch.setattr(chat, "stream_answer", fake_stream_answer)

    response = client.post(
        "/api/v1/chat",
        json={"session_id": session_id, "message": "คะแนนความเสี่ยง"},
    )

    assert response.status_code == 200
    assert "คะแนน 87 อัปเดตเมื่อ 17:07" in response.text
    row = seeded.scalar(select(ChatLog).where(ChatLog.session_id == session_id))
    assert row is not None
    assert row.answer == "คะแนน 87 อัปเดตเมื่อ 17:07"
