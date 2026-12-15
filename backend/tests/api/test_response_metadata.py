from datetime import datetime, timedelta
from typing import Any

from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, RiskScore
from app.services.ingestion.mock import MockAdapter
from app.workers.cycle import run_cycle


def _assert_metadata(body: dict[str, Any], computed_at: str | None = None) -> None:
    assert "computed_at" in body
    assert isinstance(body["computed_at"], str)
    assert isinstance(body["is_simulated"], bool)
    if computed_at is not None:
        assert body["computed_at"] == computed_at
    timestamp = datetime.fromisoformat(body["computed_at"].replace("Z", "+00:00"))
    assert timestamp.tzinfo is not None
    assert timestamp.utcoffset() == timedelta(0)


def test_phase_four_endpoints_return_utc_metadata_from_their_records(
    client: TestClient, seeded: Session
) -> None:
    score_at = API_NOW - timedelta(minutes=10)
    run_cycle(
        seeded,
        [MockAdapter(clock=lambda: score_at)],
        now=score_at,
        stale_after=timedelta(minutes=60),
    )
    score = seeded.scalars(select(RiskScore).where(RiskScore.area_id == 990101)).one()
    alert = Alert(
        area_id=score.area_id,
        risk_score_id=score.id,
        tier="medium",
        message_th="test",
        status="sent",
        created_at=API_NOW,
        sent_at=API_NOW,
    )
    seeded.add(alert)
    seeded.commit()
    expected_score_time = score_at.isoformat().replace("+00:00", "Z")
    expected_request_time = API_NOW.isoformat().replace("+00:00", "Z")

    area_list = client.get("/api/v1/areas").json()
    _assert_metadata(area_list, expected_request_time)
    _assert_metadata(area_list["features"][0], expected_request_time)
    _assert_metadata(area_list["features"][0]["properties"], expected_request_time)
    area_detail = client.get("/api/v1/areas/990101").json()
    _assert_metadata(area_detail, expected_request_time)
    _assert_metadata(area_detail["properties"], expected_request_time)

    latest = client.get("/api/v1/risk/latest").json()
    _assert_metadata(latest, expected_score_time)
    _assert_metadata(latest["items"][0], expected_score_time)
    _assert_metadata(client.get("/api/v1/risk/990101").json(), expected_score_time)
    history = client.get("/api/v1/risk/990101/history").json()
    _assert_metadata(history, expected_score_time)
    _assert_metadata(history["items"][0], expected_score_time)

    alerts = client.get("/api/v1/alerts/active").json()
    _assert_metadata(alerts, expected_score_time)
    _assert_metadata(alerts["items"][0], expected_score_time)
    ack = client.post(f"/api/v1/alerts/{alert.id}/ack", json={}).json()
    _assert_metadata(ack, expected_score_time)

    status = client.get("/api/v1/status").json()
    _assert_metadata(status, expected_score_time)
    _assert_metadata(status["sources"][0], "2026-12-09T09:00:00Z")
    _assert_metadata(status["areas"][0], expected_score_time)
    assert status["is_simulated"] is True
