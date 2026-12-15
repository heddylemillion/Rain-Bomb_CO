"""POST /api/v1/alerts/{id}/ack: a device acknowledges an alert (stops the resends to it)."""

import pytest
from alert_builders import add_alert, add_score, add_subscription, endpoint
from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AlertAck
from app.services.alerts.templates_th import get_templates


def acks(session: Session) -> list[AlertAck]:
    return list(session.scalars(select(AlertAck).order_by(AlertAck.id)))


def test_an_ack_from_a_subscribed_device_is_recorded_once(
    client: TestClient, seeded: Session
) -> None:
    sub = add_subscription(seeded, "phone", [990101])
    alert = add_alert(seeded, add_score(seeded, 990101))
    url = f"/api/v1/alerts/{alert.id}/ack"
    first = client.post(url, json={"endpoint": endpoint("phone")})
    assert first.status_code == 200, first.text
    assert first.json() == {
        "alert_id": alert.id,
        "recorded": True,
        "acked_at": "2026-12-09T10:07:00Z",
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": True,
    }
    again = client.post(url, json={"endpoint": endpoint("phone")})
    assert again.json() == first.json()  # idempotent
    (row,) = acks(seeded)
    assert (row.alert_id, row.subscription_id, row.acked_at) == (alert.id, sub.id, API_NOW)


def test_an_ack_without_a_known_subscription_is_accepted_but_not_recorded(
    client: TestClient, seeded: Session
) -> None:
    alert = add_alert(seeded, add_score(seeded, 990101))
    for payload in (None, {}, {"endpoint": None}, {"endpoint": endpoint("stranger")}):
        response = client.post(f"/api/v1/alerts/{alert.id}/ack", json=payload)
        assert response.status_code == 200, response.text
        assert response.json() == {
            "alert_id": alert.id,
            "recorded": False,
            "acked_at": None,
            "computed_at": "2026-12-09T10:07:00Z",
            "is_simulated": True,
        }
    assert acks(seeded) == []


def test_an_ack_for_an_unknown_or_inactive_alert_is_404(
    client: TestClient, seeded: Session
) -> None:
    score = add_score(seeded, 990101)
    for status in ("pending_review", "cancelled", "expired"):
        alert = add_alert(seeded, score, status=status)
        response = client.post(f"/api/v1/alerts/{alert.id}/ack", json={})
        assert response.status_code == 404
        assert "not active" in response.json()["detail"]
    assert client.post("/api/v1/alerts/987654321/ack", json={}).status_code == 404
    assert client.post("/api/v1/alerts/0/ack", json={}).status_code == 422


def test_active_alerts_carry_the_preparation_checklist(client: TestClient, seeded: Session) -> None:
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    (item,) = client.get("/api/v1/alerts/active").json()["items"]
    assert item["actions_th"] == list(get_templates().actions("medium"))
    assert item["actions_th"]


def test_active_alerts_are_still_listed_when_the_templates_are_broken(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import alerts as alerts_api
    from app.services.alerts.templates_th import TemplateError

    def broken() -> None:
        raise TemplateError("action_templates_th.yaml: broken")

    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    monkeypatch.setattr(alerts_api, "get_templates", broken)
    response = client.get("/api/v1/alerts/active")
    assert response.status_code == 200
    (item,) = response.json()["items"]
    assert item["actions_th"] == []
