"""The Phase 6 drill, end to end against the test database, with a fake push sender:

rain_bomb -> urgent alerts waiting for review -> approved from the command line -> pushed
to the subscriptions that follow that tambon -> resent every ACK_RESEND_MINUTES while not
acknowledged, at most MAX_RESENDS times -> an acknowledgement stops the resends -> when the
rain is over the alert expires and nothing more is pushed.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from alert_builders import AUTH, P256DH, FakeSender, delivery_settings, endpoint, policy_settings
from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.main import app
from app.models import Alert, PushSubscription
from app.scripts import alerts as cli
from app.services.alerts.dispatcher import dispatch
from app.services.alerts.templates_th import get_templates
from app.services.ingestion.mock import MockAdapter
from app.workers.cycle import run_cycle

START = API_NOW
STALE = timedelta(minutes=60)
POLICY = policy_settings(
    urgent_requires_approval=True, ack_resend=timedelta(minutes=10), max_resends=3
)


class Borrowed:
    def __init__(self, session: Session) -> None:
        self.session = session

    def __enter__(self) -> Session:
        return self.session

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def drill(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Session]]:
    monkeypatch.setattr(cli, "get_sessionmaker", lambda: lambda: Borrowed(seeded))
    yield client, seeded


def subscribe(client: TestClient, name: str, area_ids: list[int]) -> None:
    response = client.post(
        "/api/v1/push/subscribe",
        json={
            "endpoint": endpoint(name),
            "keys": {"p256dh": P256DH, "auth": AUTH},
            "area_ids": area_ids,
        },
    )
    assert response.status_code == 200, response.text


def at(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


def push_round(session: Session, sender: FakeSender, minutes: float) -> None:
    dispatch(
        session,
        sender,
        now=START + timedelta(minutes=minutes),
        settings=delivery_settings(policy=POLICY),
        templates=get_templates(),
    )


def test_rain_bomb_drill(drill: tuple[TestClient, Session]) -> None:
    client, session = drill
    sender = FakeSender()
    subscribe(client, "never-acks", [990101])
    subscribe(client, "acks", [990101])
    subscribe(client, "other-tambon", [990102])

    # 1. The worker scores a rain bomb: urgent alerts, waiting for a person.
    report = run_cycle(
        session,
        [MockAdapter("rain_bomb", clock=lambda: START)],
        now=START,
        stale_after=STALE,
        alert_policy=POLICY,
    )
    assert report.alerts_raised == 2
    alerts = {a.area_id: a for a in session.scalars(select(Alert))}
    assert {a.status for a in alerts.values()} == {"pending_review"}
    push_round(session, sender, 0)
    assert sender.calls == []  # nothing goes out before approval
    assert client.get("/api/v1/alerts/active").json()["items"] == []

    # 2. Approved from the command line (until the admin dashboard exists).
    alert_id = alerts[990101].id
    assert cli.main(["approve", str(alert_id)]) == 0

    # 3. The next dispatch pushes it to the two subscriptions that follow 990101.
    push_round(session, sender, 1)
    assert sorted(sender.endpoints()) == sorted([endpoint("never-acks"), endpoint("acks")])
    for push in sender.calls:
        assert push.urgency == "high"
        assert push.payload["require_interaction"] is True
        assert push.payload["is_simulated"] is True
        assert push.payload["title"].startswith(get_templates().simulated_prefix)
        assert push.payload["alert_id"] == alert_id
    (active,) = client.get("/api/v1/alerts/active").json()["items"]
    assert active["id"] == alert_id and active["is_simulated"] is True

    # 4. One device acknowledges.
    app.dependency_overrides[get_now] = lambda: at(3)
    ack = client.post(f"/api/v1/alerts/{alert_id}/ack", json={"endpoint": endpoint("acks")})
    assert ack.json()["recorded"] is True

    # 5. The other one is resent every 10 minutes, three times, then no more.
    for minute in (5, 10, 11, 15, 21, 25, 31, 41, 51):
        push_round(session, sender, minute)
    assert sender.endpoints().count(endpoint("acks")) == 1
    resends = [c for c in sender.calls if c.endpoint == endpoint("never-acks")]
    assert [c.payload["attempt"] for c in resends] == [1, 2, 3, 4]
    assert endpoint("other-tambon") not in sender.endpoints()

    # 6. The rain is over: the alert expires and leaves /alerts/active.
    later = START + timedelta(minutes=60)
    run_cycle(
        session,
        [MockAdapter("normal", clock=lambda: later)],
        now=later,
        stale_after=STALE,
        alert_policy=POLICY,
    )
    session.expire_all()
    assert session.get(Alert, alert_id).status == "expired"  # type: ignore[union-attr]
    app.dependency_overrides[get_now] = lambda: later
    assert client.get("/api/v1/alerts/active").json()["items"] == []
    count = len(sender.calls)
    push_round(session, sender, 70)
    assert len(sender.calls) == count


def test_an_unacknowledged_device_that_unsubscribed_gets_nothing_more(
    drill: tuple[TestClient, Session],
) -> None:
    client, session = drill
    sender = FakeSender()
    subscribe(client, "phone", [990101])
    run_cycle(
        session,
        [MockAdapter("rain_bomb", clock=lambda: START)],
        now=START,
        stale_after=STALE,
        alert_policy=policy_settings(urgent_requires_approval=False),
    )
    push_round(session, sender, 0)
    assert len(sender.calls) == 1  # sent directly: approval not required
    client.request("DELETE", "/api/v1/push/subscribe", json={"endpoint": endpoint("phone")})
    push_round(session, sender, 10)
    assert len(sender.calls) == 1


def test_a_subscription_the_push_service_dropped_is_removed_during_the_drill(
    drill: tuple[TestClient, Session],
) -> None:
    client, session = drill
    subscribe(client, "expired-phone", [990101])
    sender = FakeSender(outcomes={endpoint("expired-phone"): "gone"})
    run_cycle(
        session,
        [MockAdapter("rain_bomb", clock=lambda: START)],
        now=START,
        stale_after=STALE,
        alert_policy=policy_settings(urgent_requires_approval=False),
    )
    push_round(session, sender, 0)
    assert session.scalars(select(PushSubscription)).all() == []
    # The page finds out when it unsubscribes or tests: it must subscribe again.
    gone = client.request(
        "DELETE", "/api/v1/push/subscribe", json={"endpoint": endpoint("expired-phone")}
    )
    assert gone.json() == {
        "deleted": False,
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
    }
