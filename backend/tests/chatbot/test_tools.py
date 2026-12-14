from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Observation, RiskScore
from app.services.chatbot.tools import execute_tool

NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)


def _add_score(session: Session, *, computed_at: datetime = NOW) -> RiskScore:
    score = RiskScore(
        area_id=990101,
        computed_at=computed_at,
        valid_for=computed_at,
        score=87,
        tier="high",
        components={"missing_inputs": [], "input_sources": {}},
        compound_flag=False,
        engine_version="test",
        data_version="risk-data-1",
        is_simulated=True,
    )
    session.add(score)
    session.commit()
    return score


def _add_observation(
    session: Session,
    *,
    variable: str,
    value: float,
    observed_at: datetime = NOW,
    is_forecast: bool = False,
    valid_for: datetime | None = None,
) -> None:
    session.add(
        Observation(
            area_id=990101,
            source="mock",
            variable=variable,
            value=value,
            observed_at=observed_at,
            is_forecast=is_forecast,
            valid_for=valid_for,
            is_simulated=True,
        )
    )
    session.commit()


def test_get_risk_returns_stored_engine_score_and_metadata(seeded: Session) -> None:
    _add_score(seeded)

    result = execute_tool("get_risk", {"area_id": 990101}, db=seeded, now=NOW)

    assert result["score"] == 87
    assert result["tier"] == "high"
    assert result["computed_at"] == "2026-12-09T10:07:00Z"
    assert result["updated_at_time"] == "17:07"
    assert result["is_simulated"] is True
    assert result["is_stale"] is False
    assert result["data_version"] == "risk-data-1"


def test_get_risk_reports_stale_scores(seeded: Session) -> None:
    _add_score(seeded, computed_at=NOW - timedelta(hours=2))

    result = execute_tool("get_risk", {"area_id": 990101}, db=seeded, now=NOW)

    assert result["is_stale"] is True
    assert result["computed_at"] == "2026-12-09T08:07:00Z"


def test_forecast_and_canal_tools_return_stored_observation_times(seeded: Session) -> None:
    valid_for = NOW + timedelta(hours=1)
    _add_observation(
        seeded,
        variable="rain_mm",
        value=12.5,
        is_forecast=True,
        valid_for=valid_for,
    )
    _add_observation(seeded, variable="canal_level_m", value=1.2)

    forecast = execute_tool("get_forecast", {"area_id": 990101}, db=seeded, now=NOW)
    canal = execute_tool("get_canal_level", {"area_id": 990101}, db=seeded, now=NOW)

    assert forecast["items"][0]["value"] == 12.5
    assert forecast["items"][0]["valid_for"] == "2026-12-09T11:07:00Z"
    assert forecast["items"][0]["valid_for_time"] == "18:07"
    assert canal["value"] == 1.2
    assert canal["observed_at"] == "2026-12-09T10:07:00Z"
    assert canal["updated_at_time"] == "17:07"
    assert forecast["is_simulated"] is True
    assert canal["is_simulated"] is True


def test_action_template_uses_existing_reviewed_template(seeded: Session) -> None:
    result = execute_tool(
        "get_action_template",
        {"tier": "high", "user_type": "general"},
        db=seeded,
        now=NOW,
    )

    assert result["status"] == "ok"
    assert result["actions"]


def test_shelter_tool_reports_missing_dataset_without_inventing_a_location(
    seeded: Session,
) -> None:
    result = execute_tool(
        "find_shelter",
        {"lat": 13.7, "lon": 100.5},
        db=seeded,
        now=NOW,
    )

    assert result["status"] == "unavailable"
    assert result["items"] == []


def test_empty_knowledge_corpus_does_not_load_embedding_model(seeded: Session, monkeypatch) -> None:
    from app.services.chatbot.rag import retriever

    def fail_if_loaded():
        raise AssertionError("empty corpus must not load a local embedding model")

    monkeypatch.setattr(retriever, "embed_texts", fail_if_loaded)
    result = execute_tool(
        "search_knowledge",
        {"query": "คำแนะนำทางการ"},
        db=seeded,
        now=NOW,
    )

    assert result["status"] == "unavailable"
    assert result["items"] == []
