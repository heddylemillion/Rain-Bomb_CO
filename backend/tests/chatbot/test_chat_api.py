import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatLog
from app.services.chatbot.agent import ChatbotError, ChatRun
from app.services.chatbot.emergency import emergency_response

CASES_PATH = Path(__file__).with_name("cases_th.yaml")
EMERGENCY_CASES = [
    case
    for case in yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    if case["emergency"]
]


@pytest.mark.parametrize("case", EMERGENCY_CASES, ids=[case["id"] for case in EMERGENCY_CASES])
def test_emergency_request_is_answered_and_logged_without_calling_llm(
    client: TestClient, seeded: Session, monkeypatch, case: dict[str, Any]
) -> None:
    from app.api.v1 import chat

    settings = SimpleNamespace(emergency_number_list=("191", "1669"))
    stream_answer_mock = Mock()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: settings,
    )
    monkeypatch.setattr(chat, "stream_answer", stream_answer_mock)
    session_id = "00000000-0000-4000-8000-000000000001"
    response = client.post(
        "/api/v1/chat", json={"session_id": session_id, "message": case["prompt"]}
    )

    assert response.status_code == 200
    assert all(number in response.text for number in settings.emergency_number_list)
    assert "event: done" in response.text
    assert stream_answer_mock.call_count == 0
    row = seeded.scalar(select(ChatLog).where(ChatLog.session_id == session_id))
    assert row is not None
    assert all(number in row.answer for number in settings.emergency_number_list)
    assert row.tools_called == []
    assert row.data_version is None


def test_chat_unconfigured_response_names_openrouter_settings(
    client: TestClient, monkeypatch
) -> None:
    from app.api.v1 import chat

    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(emergency_number_list=("191",)),
    )
    monkeypatch.setattr(chat, "_chat_available", lambda: False)

    response = client.post(
        "/api/v1/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000008",
            "message": "สวัสดี",
        },
    )

    assert response.status_code == 503
    assert "OPENROUTER_API_KEY and OPENROUTER_MODEL" in response.json()["detail"]


def test_non_emergency_request_streams_and_logs_the_answer(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    from app.api.v1 import chat

    async def fake_stream_answer(_request, _db, _now, run: ChatRun):
        run.data_version = "risk-v1"
        run.tools_called.append({"name": "get_risk", "result": {"status": "ok"}})
        yield "ข้อมูลล่าสุด "
        yield "จากเครื่องมือ"

    stream_answer_mock = Mock(side_effect=fake_stream_answer)
    monkeypatch.setattr(chat, "_chat_available", lambda: True)
    monkeypatch.setattr(chat, "stream_answer", stream_answer_mock)
    response = client.post(
        "/api/v1/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000002",
            "message": "ขอคะแนนความเสี่ยง",
            "area_id": 990101,
        },
    )

    assert response.status_code == 200
    assert stream_answer_mock.call_count >= 1
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: token" in response.text
    assert "event: done" in response.text
    assert "ข้อมูลล่าสุด " in response.text
    row = seeded.scalar(
        select(ChatLog).where(ChatLog.session_id == "00000000-0000-4000-8000-000000000002")
    )
    assert row is not None
    assert row.answer == "ข้อมูลล่าสุด จากเครื่องมือ"
    assert row.data_version == "risk-v1"
    assert row.tools_called == [{"name": "get_risk", "result": {"status": "ok"}}]


def test_phone_numbers_are_redacted_before_chat_log_persistence(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    from app.api.v1 import chat

    async def fake_stream_answer(request, _db, _now, _run: ChatRun):
        assert "0812345678" not in request.message
        assert "[เบอร์โทร]" in request.message
        yield "รับทราบ"

    monkeypatch.setattr(chat, "_chat_available", lambda: True)
    monkeypatch.setattr(chat, "stream_answer", fake_stream_answer)
    client.post(
        "/api/v1/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000003",
            "message": "โทรกลับฉันที่ 0812345678",
        },
    )

    row = seeded.scalar(
        select(ChatLog).where(ChatLog.session_id == "00000000-0000-4000-8000-000000000003")
    )
    assert row is not None
    assert "0812345678" not in row.question
    assert "[เบอร์โทร]" in row.question


def test_name_intro_is_redacted_before_logging() -> None:
    from app.api.v1.chat import _sanitize_for_log

    assert _sanitize_for_log("ผมชื่อ สมชาย ขอทราบความเสี่ยง") == "[ชื่อ] ขอทราบความเสี่ยง"


def test_chat_failures_are_streamed_and_logged(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    from app.api.v1 import chat

    async def fail_stream(*_args, **_kwargs):
        raise ChatbotError("model unavailable")
        yield ""

    monkeypatch.setattr(chat, "_chat_available", lambda: True)
    monkeypatch.setattr(chat, "stream_answer", fail_stream)
    response = client.post(
        "/api/v1/chat",
        json={
            "session_id": "00000000-0000-4000-8000-000000000007",
            "message": "ถามความเสี่ยง",
        },
    )

    assert response.status_code == 200
    assert "event: error" in response.text
    row = seeded.scalar(
        select(ChatLog).where(ChatLog.session_id == "00000000-0000-4000-8000-000000000007")
    )
    assert row is not None
    assert row.tools_called[-1] == {"name": "agent", "result": {"status": "error"}}


def test_emergency_reply_includes_configured_numbers() -> None:
    answer = emergency_response("ติดอยู่ในบ้าน", ("191", "1669"))

    assert answer is not None
    assert "191" in answer
    assert "1669" in answer
    assert emergency_response("ขอคะแนนความเสี่ยง", ("191",)) is None


def test_sse_events_are_valid_json_data() -> None:
    from app.api.v1.chat import _event

    encoded = _event("token", {"text": "ฝนตก"})

    assert encoded.startswith("event: token\ndata: ")
    assert json.loads(encoded.split("data: ", 1)[1]) == {"text": "ฝนตก"}
