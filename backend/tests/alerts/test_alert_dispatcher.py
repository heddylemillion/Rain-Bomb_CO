"""The dispatcher: who gets a push, with what urgency, and what happens after (resend,
retry, removing subscriptions that are gone). A fake sender stands in for the network."""

import logging
from datetime import timedelta

import pytest
from alert_builders import (
    NOW,
    FakeSender,
    add_alert,
    add_score,
    add_subscription,
    delivery_settings,
    policy_settings,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AlertAck, AlertDelivery, PushSubscription
from app.services.alerts.dispatcher import (
    MAX_PAYLOAD_BYTES,
    alert_payload,
    dispatch,
    send_test,
)
from app.services.alerts.templates_th import get_templates

LABEL = get_templates().simulated_prefix


def run(session: Session, sender: FakeSender | None, minutes: float = 0, **settings: object):  # type: ignore[no-untyped-def]
    return dispatch(
        session,
        sender,
        now=NOW + timedelta(minutes=minutes),
        settings=delivery_settings(**settings),
        templates=get_templates(),
    )


def deliveries(session: Session) -> list[AlertDelivery]:
    return list(session.scalars(select(AlertDelivery).order_by(AlertDelivery.id)))


# --- who gets it ------------------------------------------------------------------------------


def test_a_sent_alert_goes_to_every_subscription_following_its_area_and_no_other(
    seeded: Session,
) -> None:
    one = add_subscription(seeded, "one", [990101])
    both = add_subscription(seeded, "both", [990102, 990101])
    add_subscription(seeded, "other", [990102])
    alert = add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender()

    report = run(seeded, sender)

    assert sorted(sender.endpoints()) == sorted([one.endpoint, both.endpoint])
    assert report.sent == 2
    rows = deliveries(seeded)
    assert {(d.alert_id, d.attempts, d.last_status, d.last_sent_at) for d in rows} == {
        (alert.id, 1, "sent", NOW)
    }
    assert {d.subscription_id for d in rows} == {one.id, both.id}
    seeded.refresh(one)
    assert one.last_success_at == NOW


def test_scoped_dispatch_only_uses_the_selected_alert_and_subscriptions(seeded: Session) -> None:
    selected_subscription = add_subscription(seeded, "selected", [990101])
    add_subscription(seeded, "not-selected", [990101])
    selected_alert = add_alert(seeded, add_score(seeded, 990101))
    add_alert(seeded, add_score(seeded, 990102))
    sender = FakeSender()

    report = dispatch(
        seeded,
        sender,
        now=NOW,
        settings=delivery_settings(),
        templates=get_templates(),
        alert_ids={selected_alert.id},
        subscription_ids={selected_subscription.id},
    )

    assert report.alerts == 1
    assert report.sent == 1
    assert sender.endpoints() == [selected_subscription.endpoint]


@pytest.mark.parametrize("status", ["pending_review", "cancelled", "expired"])
def test_only_sent_alerts_are_pushed(seeded: Session, status: str) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101), status=status)
    sender = FakeSender()
    assert run(seeded, sender).sent == 0
    assert sender.calls == []


# --- what it says -----------------------------------------------------------------------------


def test_an_urgent_push_is_high_urgency_needs_interaction_and_is_labelled_simulated(
    seeded: Session,
) -> None:
    add_subscription(seeded, "one", [990101])
    score = add_score(seeded, 990101, score=87)
    alert = add_alert(seeded, score, message="ย้ายของขึ้นที่สูง")
    sender = FakeSender()
    run(seeded, sender)
    (push,) = sender.calls
    assert push.urgency == "high"
    assert push.ttl == 3600
    assert push.topic == f"alert-{alert.id}"
    payload = push.payload
    assert payload["type"] == "alert"
    assert payload["alert_id"] == alert.id
    assert payload["area_id"] == 990101
    assert payload["tier"] == "high"
    assert payload["require_interaction"] is True
    assert payload["renotify"] is False
    assert payload["attempt"] == 1
    assert payload["tag"] == f"alert-{alert.id}"
    assert payload["url"] == f"/alerts?alert={alert.id}"
    assert payload["is_simulated"] is True
    assert payload["computed_at"] == "2026-12-09T10:07:00Z"
    # Iron rule 2: the simulated label is on the notification itself.
    assert payload["title"].startswith(LABEL)
    assert "พื้นที่ทดสอบ 1 (ใกล้วัดบางเตยใน)" in payload["title"]
    assert payload["body"] == LABEL + "ย้ายของขึ้นที่สูง"


def test_an_advance_push_is_normal_urgency_and_does_not_need_interaction(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    sender = FakeSender()
    run(seeded, sender)
    (push,) = sender.calls
    assert push.urgency == "normal"
    assert push.payload["tier"] == "medium"
    assert push.payload["require_interaction"] is False


def test_a_real_score_carries_no_simulated_label(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101, is_simulated=False), message="body")
    sender = FakeSender()
    run(seeded, sender)
    (push,) = sender.calls
    assert push.payload["is_simulated"] is False
    assert not push.payload["title"].startswith(LABEL)
    assert push.payload["body"] == "body"


def test_a_payload_always_fits_in_a_push_message(seeded: Session) -> None:
    score = add_score(seeded, 990101)
    alert = add_alert(seeded, score, message="ฝน" * 2000)
    payload = alert_payload(alert, "ตำบล" * 500, score, attempt=1, templates=get_templates())
    assert len(payload.encode("utf-8")) <= MAX_PAYLOAD_BYTES


# --- resend until acknowledged ------------------------------------------------------------------


def test_an_unacknowledged_urgent_alert_is_resent_every_ack_resend_minutes_up_to_max_resends(
    seeded: Session,
) -> None:
    sub = add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender()
    for minute in (0, 5, 9, 10, 15, 20, 30, 40, 50, 60):
        run(seeded, sender, minutes=minute)
    assert len(sender.calls) == 4  # the first push and MAX_RESENDS (3) resends
    assert [c.payload["attempt"] for c in sender.calls] == [1, 2, 3, 4]
    assert [c.payload["renotify"] for c in sender.calls] == [False, True, True, True]
    (row,) = deliveries(seeded)
    assert (row.subscription_id, row.attempts, row.last_sent_at) == (
        sub.id,
        4,
        NOW + timedelta(minutes=30),
    )


def test_an_acknowledged_alert_is_not_resent(seeded: Session) -> None:
    acked = add_subscription(seeded, "acked", [990101])
    silent = add_subscription(seeded, "silent", [990101])
    alert = add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender()
    run(seeded, sender)
    seeded.add(AlertAck(alert_id=alert.id, subscription_id=acked.id, acked_at=NOW))
    seeded.commit()
    run(seeded, sender, minutes=10)
    assert sender.endpoints().count(acked.endpoint) == 1
    assert sender.endpoints().count(silent.endpoint) == 2


def test_an_alert_acknowledged_before_its_first_push_is_not_pushed(seeded: Session) -> None:
    sub = add_subscription(seeded, "one", [990101])
    alert = add_alert(seeded, add_score(seeded, 990101))
    seeded.add(AlertAck(alert_id=alert.id, subscription_id=sub.id, acked_at=NOW))
    seeded.commit()
    sender = FakeSender()
    run(seeded, sender)
    assert sender.calls == []


def test_an_advance_alert_is_pushed_once(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    sender = FakeSender()
    for minute in (0, 10, 20, 60):
        run(seeded, sender, minutes=minute)
    assert len(sender.calls) == 1


def test_resend_settings_come_from_the_delivery_settings(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender()
    quick = policy_settings(ack_resend=timedelta(minutes=2), max_resends=1)
    for minute in (0, 2, 4, 6):
        run(seeded, sender, minutes=minute, policy=quick)
    assert len(sender.calls) == 2


# --- failures -----------------------------------------------------------------------------------


@pytest.mark.parametrize("gone_status", [404, 410])
def test_a_subscription_that_is_gone_is_deleted(seeded: Session, gone_status: int) -> None:
    gone = add_subscription(seeded, "gone", [990101])
    gone_endpoint = gone.endpoint  # the row is deleted below
    alive = add_subscription(seeded, "alive", [990101])
    add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender(
        outcomes={gone_endpoint: "gone"},
        status_codes={"sent": 201, "failed": 500, "gone": gone_status},
    )
    report = run(seeded, sender)
    assert report.gone == 1
    assert report.sent == 1
    remaining = set(seeded.scalars(select(PushSubscription.endpoint)))
    assert remaining == {alive.endpoint}
    statuses = {(d.subscription_id, d.last_status) for d in deliveries(seeded)}
    assert statuses == {(None, "gone"), (alive.id, "sent")}  # the row stays for statistics
    run(seeded, sender, minutes=10)
    assert sender.endpoints().count(gone_endpoint) == 1


def test_a_failed_push_is_retried_on_the_next_run_within_the_same_limit(seeded: Session) -> None:
    sub = add_subscription(seeded, "flaky", [990101])
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    sender = FakeSender(outcomes={sub.endpoint: "failed"})
    report = run(seeded, sender)
    assert report.failed == 1
    (row,) = deliveries(seeded)
    assert (row.attempts, row.last_status) == (1, "failed")
    seeded.refresh(sub)
    assert sub.last_success_at is None
    for minute in (1, 2, 3, 4, 5):
        run(seeded, sender, minutes=minute)
    assert len(sender.calls) == 4  # 1 + MAX_RESENDS attempts, failed ones included
    seeded.refresh(row)
    assert row.attempts == 4


def test_a_retry_that_succeeds_is_recorded(seeded: Session) -> None:
    sub = add_subscription(seeded, "flaky", [990101])
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    sender = FakeSender(outcomes={sub.endpoint: "failed"})
    run(seeded, sender)
    sender.outcomes.clear()
    run(seeded, sender, minutes=1)
    (row,) = deliveries(seeded)
    assert (row.attempts, row.last_status, row.last_sent_at) == (
        2,
        "sent",
        NOW + timedelta(minutes=1),
    )
    run(seeded, sender, minutes=30)
    assert len(sender.calls) == 2  # a medium alert, delivered: done


def test_a_sender_that_crashes_does_not_stop_the_other_pushes(
    seeded: Session, caplog: pytest.LogCaptureFixture
) -> None:
    broken = add_subscription(seeded, "broken", [990101])
    fine = add_subscription(seeded, "fine", [990101])
    add_alert(seeded, add_score(seeded, 990101))

    class Crashing(FakeSender):
        def send(self, target, payload, **kwargs):  # type: ignore[no-untyped-def]
            if target.endpoint == broken.endpoint:
                raise RuntimeError("bug")
            return super().send(target, payload, **kwargs)

    sender = Crashing()
    with caplog.at_level(logging.ERROR):
        report = run(seeded, sender)
    assert sender.endpoints() == [fine.endpoint]
    assert (report.sent, report.failed) == (1, 1)
    assert "bug" in caplog.text
    assert broken.endpoint not in caplog.text  # endpoints are secret capabilities


def test_an_endpoint_no_longer_allowed_is_not_contacted(seeded: Session) -> None:
    apple = add_subscription(seeded, "apple", [990101], host="web.push.apple.com")
    add_alert(seeded, add_score(seeded, 990101))
    sender = FakeSender()
    report = run(seeded, sender, allowed_hosts=("fcm.googleapis.com",))
    assert sender.calls == []
    assert report.failed == 1
    (row,) = deliveries(seeded)
    assert (row.subscription_id, row.last_status) == (apple.id, "failed")


def test_without_vapid_keys_nothing_is_pushed_and_it_says_so(
    seeded: Session, caplog: pytest.LogCaptureFixture
) -> None:
    add_subscription(seeded, "one", [990101])
    add_alert(seeded, add_score(seeded, 990101))
    with caplog.at_level(logging.WARNING):
        report = run(seeded, None)
    assert report.sent == 0
    assert report.not_configured == 1
    assert deliveries(seeded) == []
    assert "VAPID" in caplog.text


def test_without_vapid_keys_and_nothing_in_force_it_stays_quiet(
    seeded: Session, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        run(seeded, None)
    assert caplog.text == ""


def test_urgent_alerts_go_out_before_advance_ones(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101, 990102])
    add_alert(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    add_alert(seeded, add_score(seeded, 990102, score=90, tier="high"))
    sender = FakeSender()
    run(seeded, sender)
    assert [c.payload["tier"] for c in sender.calls] == ["high", "medium"]


# --- the test notification ---------------------------------------------------------------------


def test_a_test_push_goes_to_that_subscription_only(seeded: Session) -> None:
    sub = add_subscription(seeded, "one", [990101])
    add_subscription(seeded, "other", [990101])
    sender = FakeSender()
    result = send_test(seeded, sender, sub, now=NOW, ttl=600, templates=get_templates())
    assert result.outcome == "sent"
    (push,) = sender.calls
    assert push.endpoint == sub.endpoint
    assert push.ttl == 600
    assert push.payload["type"] == "test"
    assert push.payload["title"] == get_templates().test_notification.title
    assert push.payload["url"] == "/onboarding"
    assert sub.last_success_at == NOW


def test_a_test_push_to_a_subscription_that_is_gone_deletes_it(seeded: Session) -> None:
    sub = add_subscription(seeded, "gone", [990101])
    sender = FakeSender(outcomes={sub.endpoint: "gone"})
    result = send_test(seeded, sender, sub, now=NOW, ttl=600, templates=get_templates())
    seeded.commit()
    assert result.outcome == "gone"
    assert seeded.scalar(select(PushSubscription).where(PushSubscription.id == sub.id)) is None
