import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ChatLog
from app.schemas.chat import ChatRequest
from app.services.chatbot import agent
from app.services.chatbot.agent import ChatRun


class FakeStream:
    def __init__(self, chunks: list[str], final_message: Any) -> None:
        self.text_stream = self._chunks(chunks)
        self.final_message = final_message

    @staticmethod
    async def _chunks(chunks: list[str]) -> AsyncIterator[str]:
        for chunk in chunks:
            yield chunk

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def get_final_message(self) -> Any:
        return self.final_message


class FakeMessages:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.responses = [
            (
                ["กำลังอ่านข้อมูล "],
                SimpleNamespace(
                    content=[
                        SimpleNamespace(
                            type="tool_use",
                            id="risk-1",
                            name="get_risk",
                            input={"area_id": 990101},
                        )
                    ]
                ),
            ),
            (
                ["คะแนนจากระบบ"],
                SimpleNamespace(content=[SimpleNamespace(type="text", text="done")]),
            ),
        ]

    def stream(self, **request: Any) -> FakeStream:
        self.requests.append(request)
        chunks, response = self.responses.pop(0)
        return FakeStream(chunks, response)


class FakeClient:
    def __init__(self) -> None:
        self.messages = FakeMessages()

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


def test_agent_executes_tool_calls_without_loading_legacy_chat_history(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_client = FakeClient()
    settings = get_settings().model_copy(
        update={"openrouter_api_key": SecretStr("test-key"), "openrouter_model": "test-model"}
    )
    run = ChatRun()
    session_id = "00000000-0000-4000-8000-000000000004"
    db_session.add(
        ChatLog(
            session_id=session_id,
            question="คำถามก่อนหน้า",
            answer="คำตอบก่อนหน้า",
            tools_called=[],
            data_version=None,
        )
    )
    db_session.commit()
    monkeypatch.setattr(agent, "get_settings", lambda: settings)
    monkeypatch.setattr(agent, "_client", lambda _settings: fake_client)
    monkeypatch.setattr(
        agent,
        "execute_tool",
        lambda *_args, **_kwargs: {"status": "ok", "score": 87, "data_version": "risk-v1"},
    )
    async def collect() -> list[str]:
        return [
            chunk
            async for chunk in agent.stream_answer(
                ChatRequest(
                    session_id=session_id,
                    message="ขอคะแนน",
                    area_id=990101,
                ),
                db_session,
                datetime.now(UTC),
                run,
            )
        ]

    chunks = asyncio.run(collect())

    assert chunks == ["กำลังอ่านข้อมูล ", "คะแนนจากระบบ"]
    assert len(fake_client.messages.requests) == 2
    assert fake_client.messages.requests[0]["model"] == "test-model"
    assert fake_client.messages.requests[0]["messages"][0] == {
        "role": "user",
        "content": "ขอคะแนน\n\n[รหัสตำบลที่ผู้ใช้เลือก: 990101]",
    }
    assert "คำถามก่อนหน้า" not in str(fake_client.messages.requests[0]["messages"])
    assert run.data_version == "risk-v1"
    assert run.tools_called[0]["result"]["score"] == 87


def test_agent_surfaces_tool_failures_in_tool_results(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_client = FakeClient()
    settings = get_settings().model_copy(
        update={"openrouter_api_key": SecretStr("test-key"), "openrouter_model": "test-model"}
    )
    run = ChatRun()
    monkeypatch.setattr(agent, "get_settings", lambda: settings)
    monkeypatch.setattr(agent, "_client", lambda _settings: fake_client)

    def fail_tool(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(agent, "execute_tool", fail_tool)
    async def collect() -> list[str]:
        return [
            chunk
            async for chunk in agent.stream_answer(
                ChatRequest(
                    session_id="00000000-0000-4000-8000-000000000005",
                    message="ขอคะแนน",
                    area_id=990101,
                ),
                db_session,
                datetime.now(UTC),
                run,
            )
        ]

    chunks = asyncio.run(collect())

    assert chunks == ["กำลังอ่านข้อมูล ", "คะแนนจากระบบ"]
    assert run.tools_called[0]["result"]["status"] == "error"
    tool_results = fake_client.messages.requests[1]["messages"][2]["content"]
    assert "ข้อมูลส่วนนี้ยังตรวจสอบไม่ได้" in tool_results[0]["content"]


def test_client_uses_openrouter_bearer_auth_and_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings().model_copy(
        update={
            "openrouter_api_key": SecretStr("test-key"),
            "openrouter_model": "nvidia/nemotron-3.5-lightning:free",
            "openrouter_base_url": "https://openrouter.ai/api",
        }
    )
    captured: dict[str, str] = {}

    def fake_client(**kwargs: str) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(agent, "AsyncAnthropic", fake_client)

    agent._client(settings)

    assert captured == {
        "auth_token": "test-key",
        "base_url": "https://openrouter.ai/api",
    }


def test_client_requires_openrouter_key_and_model() -> None:
    settings = get_settings().model_copy(
        update={"openrouter_api_key": SecretStr(""), "openrouter_model": ""}
    )

    with pytest.raises(agent.ChatbotError, match="OPENROUTER_API_KEY and OPENROUTER_MODEL"):
        agent._client(settings)
