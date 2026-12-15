"""/api/v1/push: the VAPID public key, subscribe / unsubscribe and the test notification.
No login (CLAUDE.md iron rule 8): a subscription stores only the browser's push endpoint,
its keys and the tambons it follows."""

from collections.abc import Iterator
from typing import Any

import pytest
from alert_builders import AUTH, P256DH, FakeSender, add_subscription, endpoint
from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.push import get_push_sender, get_vapid_keys
from app.main import app
from app.models import PushSubscription
from app.services.alerts.templates_th import get_templates
from app.services.alerts.webpush import VapidKeys, generate_vapid_keys


@pytest.fixture
def sender() -> Iterator[FakeSender]:
    fake = FakeSender()
    app.dependency_overrides[get_push_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_push_sender, None)


def body(name: str = "phone", area_ids: list[int] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "endpoint": endpoint(name),
        "keys": {"p256dh": P256DH, "auth": AUTH},
        "area_ids": [990101] if area_ids is None else area_ids,
        **extra,
    }


def subscriptions(session: Session) -> list[PushSubscription]:
    return list(session.scalars(select(PushSubscription).order_by(PushSubscription.id)))


# --- VAPID public key ---------------------------------------------------------------------------


def test_the_public_key_is_served_when_push_is_configured(client: TestClient) -> None:
    public, private = generate_vapid_keys()
    from pydantic import SecretStr

    keys = VapidKeys(public_key=public, private_key=SecretStr(private), subject="mailto:a@b.test")
    app.dependency_overrides[get_vapid_keys] = lambda: keys
    response = client.get("/api/v1/push/vapid-public-key")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "public_key": public,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
    assert private not in response.text


def test_without_vapid_keys_the_public_key_is_503(client: TestClient) -> None:
    app.dependency_overrides[get_vapid_keys] = lambda: None
    response = client.get("/api/v1/push/vapid-public-key")
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


# --- subscribe -----------------------------------------------------------------------------------


def test_subscribing_stores_the_endpoint_keys_and_areas(
    client: TestClient, seeded: Session
) -> None:
    # PushSubscription.toJSON() also has expirationTime: it is ignored.
    response = client.post(
        "/api/v1/push/subscribe", json=body(area_ids=[990102, 990101, 990102], expirationTime=None)
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "area_ids": [990101, 990102],
        "created": True,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
    (row,) = subscriptions(seeded)
    assert (row.endpoint, row.p256dh, row.auth) == (endpoint("phone"), P256DH, AUTH)
    assert row.area_ids == [990101, 990102]
    assert row.created_at == API_NOW


def test_subscribing_again_updates_the_same_subscription(
    client: TestClient, seeded: Session
) -> None:
    client.post("/api/v1/push/subscribe", json=body(area_ids=[990101]))
    response = client.post("/api/v1/push/subscribe", json=body(area_ids=[990102]))
    assert response.json() == {
        "area_ids": [990102],
        "created": False,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
    (row,) = subscriptions(seeded)
    assert row.area_ids == [990102]


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"endpoint": "https://evil.example.com/push"}, "not allowed"),
        ({"endpoint": "http://fcm.googleapis.com/fcm/send/x"}, "https"),
        ({"endpoint": "https://169.254.169.254/latest"}, "not allowed"),
        ({"keys": {"p256dh": "abc", "auth": AUTH}}, "p256dh"),
        ({"keys": {"p256dh": P256DH, "auth": "abc"}}, "auth"),
        ({"area_ids": []}, "area_ids"),
        ({"area_ids": [0]}, "area_ids"),
        ({"area_ids": [1]}, "unknown area"),
    ],
)
def test_bad_subscriptions_are_refused_with_422(
    client: TestClient, seeded: Session, change: dict[str, Any], fragment: str
) -> None:
    response = client.post("/api/v1/push/subscribe", json={**body(), **change})
    assert response.status_code == 422
    assert fragment in response.text
    assert subscriptions(seeded) == []


# --- unsubscribe ---------------------------------------------------------------------------------


def test_unsubscribing_deletes_the_subscription_and_is_idempotent(
    client: TestClient, seeded: Session
) -> None:
    add_subscription(seeded, "phone", [990101])
    response = client.request(
        "DELETE", "/api/v1/push/subscribe", json={"endpoint": endpoint("phone")}
    )
    assert response.status_code == 200
    assert response.json() == {
        "deleted": True,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
    assert subscriptions(seeded) == []
    again = client.request("DELETE", "/api/v1/push/subscribe", json={"endpoint": endpoint("phone")})
    assert again.json() == {
        "deleted": False,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }


# --- test notification ---------------------------------------------------------------------------


def test_a_test_push_goes_to_that_subscription_only(
    client: TestClient, seeded: Session, sender: FakeSender
) -> None:
    add_subscription(seeded, "phone", [990101])
    add_subscription(seeded, "other", [990101])
    response = client.post("/api/v1/push/test", json={"endpoint": endpoint("phone")})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "sent_at": "2026-12-09T10:07:00Z",
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
    (push,) = sender.calls
    assert push.endpoint == endpoint("phone")
    assert push.payload["type"] == "test"
    # Thai text from the templates, not from code.
    assert push.payload["title"] == get_templates().test_notification.title
    seeded.expire_all()
    rows = {row.endpoint: row.last_success_at for row in subscriptions(seeded)}
    assert rows == {endpoint("phone"): API_NOW, endpoint("other"): None}


def test_a_test_push_to_an_unknown_subscription_is_404(
    client: TestClient, seeded: Session, sender: FakeSender
) -> None:
    response = client.post("/api/v1/push/test", json={"endpoint": endpoint("nobody")})
    assert response.status_code == 404
    assert sender.calls == []


def test_a_test_push_to_a_subscription_that_is_gone_removes_it_with_410(
    client: TestClient, seeded: Session, sender: FakeSender
) -> None:
    add_subscription(seeded, "phone", [990101])
    sender.outcomes[endpoint("phone")] = "gone"
    response = client.post("/api/v1/push/test", json={"endpoint": endpoint("phone")})
    assert response.status_code == 410
    assert "subscribe again" in response.json()["detail"]
    assert subscriptions(seeded) == []


def test_a_refused_test_push_is_502(
    client: TestClient, seeded: Session, sender: FakeSender
) -> None:
    add_subscription(seeded, "phone", [990101])
    sender.outcomes[endpoint("phone")] = "failed"
    response = client.post("/api/v1/push/test", json={"endpoint": endpoint("phone")})
    assert response.status_code == 502
    assert "500" in response.json()["detail"]


def test_a_test_push_while_push_is_off_is_503(client: TestClient, seeded: Session) -> None:
    add_subscription(seeded, "phone", [990101])
    app.dependency_overrides[get_push_sender] = lambda: None
    response = client.post("/api/v1/push/test", json={"endpoint": endpoint("phone")})
    assert response.status_code == 503
