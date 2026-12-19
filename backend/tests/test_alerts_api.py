from datetime import datetime, timedelta
from typing import Any

from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, RiskScore
from app.services.ingestion.mock import MockAdapter
from app.workers.cycle import run_cycle


def _scores(session: Session, at: datetime) -> dict[int, RiskScore]:
    run_cycle(
        session,
        [MockAdapter(clock=lambda: at)],
        now=at,
        stale_after=timedelta(minutes=60),
    )
    rows = session.scalars(select(RiskScore).where(RiskScore.computed_at == at)).all()
    return {row.area_id: row for row in rows}


def _alert(
    session: Session, score: RiskScore, status: str, sent_at: datetime | None, tier: str = "high"
) -> Alert:
    alert = Alert(
        area_id=score.area_id,
        risk_score_id=score.id,
        tier=tier,
        message_th="ทดสอบ",
        status=status,
        sent_at=sent_at,
    )
    session.add(alert)
    session.commit()
    return alert


def _get(client: TestClient, path: str) -> Any:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def test_no_alerts_gives_an_empty_list(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/alerts/active")
    assert body == {
        "checked_at": _iso(API_NOW),
        "computed_at": _iso(API_NOW),
        "is_simulated": False,
        "items": [],
    }


def test_only_sent_alerts_are_active_newest_first(client: TestClient, seeded: Session) -> None:
    at = API_NOW - timedelta(minutes=5)
    scores = _scores(seeded, at)
    older = _alert(seeded, scores[990101], "sent", API_NOW - timedelta(minutes=30))
    newer = _alert(seeded, scores[990102], "sent", API_NOW - timedelta(minutes=2), tier="medium")
    for status in ("pending_review", "cancelled", "expired"):
        _alert(seeded, scores[990101], status, None)
    body = _get(client, "/api/v1/alerts/active")
    items = body["items"]
    assert body["computed_at"] == _iso(at)
    assert body["is_simulated"] is True
    assert [item["id"] for item in items] == [newer.id, older.id]
    first = items[0]
    assert first["area_id"] == 990102
    assert first["name_th"] == "พื้นที่ทดสอบ 2 (ใกล้โรงเรียนโชคชัยรังสิต)"
    assert first["tier"] == "medium"
    assert first["message_th"] == "ทดสอบ"
    assert first["sent_at"] == _iso(API_NOW - timedelta(minutes=2))
    assert first["risk_score_id"] == scores[990102].id
    # From the score the alert was raised on (iron rules 2 and 3).
    assert first["computed_at"] == _iso(at)
    assert first["is_simulated"] is True
    assert first["is_stale"] is False


def test_alerts_can_be_filtered_by_area(client: TestClient, seeded: Session) -> None:
    scores = _scores(seeded, API_NOW - timedelta(minutes=5))
    _alert(seeded, scores[990101], "sent", API_NOW)
    _alert(seeded, scores[990102], "sent", API_NOW)
    items = _get(client, "/api/v1/alerts/active?area_id=990102")["items"]
    assert [item["area_id"] for item in items] == [990102]
    assert _get(client, "/api/v1/alerts/active?area_id=1")["items"] == []


def test_an_alert_on_an_old_score_is_marked_stale(client: TestClient, seeded: Session) -> None:
    scores = _scores(seeded, API_NOW - timedelta(hours=3))
    _alert(seeded, scores[990101], "sent", API_NOW - timedelta(hours=3))
    (item,) = _get(client, "/api/v1/alerts/active")["items"]
    assert item["is_stale"] is True
