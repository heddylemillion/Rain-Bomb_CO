"""The policy applied to stored rows: alerts raised and expired after a new risk score."""

from datetime import timedelta

from alert_builders import NOW, add_alert, add_score, policy_settings
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, Area
from app.services.alerts.raising import apply_policy, score_facts
from app.services.alerts.templates_th import get_templates


def apply(session: Session, score_row, minutes: float = 0, **settings: object):  # type: ignore[no-untyped-def]
    area = session.get(Area, score_row.area_id)
    assert area is not None
    outcome = apply_policy(
        session,
        area,
        score_row,
        now=NOW + timedelta(minutes=minutes),
        settings=policy_settings(**settings),
        templates=get_templates(),
    )
    session.commit()
    return outcome


def alerts(session: Session, area_id: int = 990101) -> list[Alert]:
    query = select(Alert).where(Alert.area_id == area_id).order_by(Alert.id)
    return list(session.scalars(query))


def test_a_high_score_stores_an_urgent_alert_waiting_for_approval(seeded: Session) -> None:
    score = add_score(seeded, 990101, score=87, tier="high")
    outcome = apply(seeded, score)
    (alert,) = alerts(seeded)
    assert outcome.raised is not None and outcome.raised.id == alert.id
    assert (alert.tier, alert.status, alert.risk_score_id) == ("high", "pending_review", score.id)
    assert alert.created_at == NOW
    assert alert.sent_at is None
    assert alert.approved_by is None
    # From the templates, filled with the name, the time (Bangkok) and the score only.
    expected = get_templates().alert_message(
        "high", area_name="ตำบลสมมติหนึ่ง", computed_at=score.computed_at, score=87
    )
    assert alert.message_th == expected.body
    assert "87" in alert.message_th and "17:07" in alert.message_th
    # The simulated label is shown by the UI badge and added to pushes, not stored here.
    assert get_templates().simulated_prefix not in alert.message_th


def test_a_medium_score_stores_an_advance_alert_that_is_sent(seeded: Session) -> None:
    apply(seeded, add_score(seeded, 990101, score=50, tier="medium"))
    (alert,) = alerts(seeded)
    assert (alert.tier, alert.status, alert.sent_at) == ("medium", "sent", NOW)


def test_a_medium_score_on_doubtful_data_waits_for_review(seeded: Session) -> None:
    components = {
        "missing_inputs": ["rain_mm", "tide_pctile", "canal_level_m"],
        "input_sources": {"rain_mm": {"status": "stale"}},
    }
    score = add_score(seeded, 990101, score=50, tier="medium", components=components)
    facts = score_facts(score)
    assert facts.stale_inputs == ("rain_mm",)
    assert facts.missing_inputs == ("rain_mm", "tide_pctile", "canal_level_m")
    outcome = apply(seeded, score)
    assert outcome.decision.raise_alert is not None
    assert outcome.decision.raise_alert.review_reasons == ("stale_inputs", "missing_inputs")
    (alert,) = alerts(seeded)
    assert (alert.status, alert.sent_at) == ("pending_review", None)


def test_a_drop_expires_the_alert_in_force(seeded: Session) -> None:
    high = add_score(seeded, 990101, score=85, tier="high")
    in_force = add_alert(seeded, high, created_at=NOW - timedelta(hours=2))
    low = add_score(seeded, 990101, score=20, tier="low", computed_at=NOW + timedelta(minutes=15))
    outcome = apply(seeded, low, minutes=15)
    assert outcome.expired == (in_force.id,)
    seeded.refresh(in_force)
    assert in_force.status == "expired"
    assert len(alerts(seeded)) == 1


def test_nothing_is_raised_twice_and_the_cooldown_holds(seeded: Session) -> None:
    first = add_score(seeded, 990101, score=85, tier="high")
    apply(seeded, first)
    again = add_score(
        seeded, 990101, score=90, tier="high", computed_at=NOW + timedelta(minutes=15)
    )
    apply(seeded, again, minutes=15)
    (alert,) = alerts(seeded)  # still the one alert, waiting for review
    alert.status = "cancelled"  # a person decided it was a false alarm
    seeded.commit()
    later = add_score(
        seeded, 990101, score=90, tier="high", computed_at=NOW + timedelta(minutes=30)
    )
    outcome = apply(seeded, later, minutes=30)
    assert outcome.decision.suppressed_by_cooldown == "high"
    assert len(alerts(seeded)) == 1
    after = add_score(
        seeded, 990101, score=90, tier="high", computed_at=NOW + timedelta(minutes=60)
    )
    apply(seeded, after, minutes=60)
    assert [a.status for a in alerts(seeded)] == ["cancelled", "pending_review"]


def test_only_the_areas_own_alerts_count(seeded: Session) -> None:
    other = add_alert(seeded, add_score(seeded, 990102, score=85, tier="high"))
    apply(seeded, add_score(seeded, 990101, score=85, tier="high"))
    assert len(alerts(seeded, 990101)) == 1
    seeded.refresh(other)
    assert other.status == "sent"
