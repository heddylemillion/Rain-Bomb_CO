"""What the schema itself must enforce, whichever code writes to it."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from geoalchemy2 import WKTElement
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AdminUser,
    Alert,
    AlertAck,
    Area,
    ChatLog,
    CommunityReport,
    Observation,
    PushSubscription,
    RiskScore,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
SQUARE = "MULTIPOLYGON(((100 13, 100.01 13, 100.01 13.01, 100 13.01, 100 13)))"


def _area(**overrides: Any) -> Area:
    values: dict[str, Any] = {
        "id": 1,
        "name_th": "ตำบลทดสอบ",
        "district_th": "อำเภอทดสอบ",
        "province_th": "จังหวัดทดสอบ",
        "geom": WKTElement(SQUARE, srid=4326),
        "cn": 80,
        "soil_group": "C",
        "elevation_pctile": 0.5,
        "drain_capacity_mm_hr": 30,
        "bank_height_m": 2,
        "exposure": 0.5,
        "is_simulated": True,
    }
    values.update(overrides)
    return Area(**values)


def _risk_score(**overrides: Any) -> RiskScore:
    values: dict[str, Any] = {
        "area_id": 1,
        "computed_at": NOW,
        "valid_for": NOW,
        "score": 55,
        "tier": "medium",
        "components": {"runoff": 0.4, "missing_inputs": []},
        "compound_flag": False,
        "engine_version": "test",
        "data_version": "test",
        "is_simulated": True,
    }
    values.update(overrides)
    return RiskScore(**values)


def _alert(risk_score: RiskScore, **overrides: Any) -> Alert:
    values: dict[str, Any] = {
        "area_id": 1,
        "risk_score_id": risk_score.id,
        "tier": "medium",
        "message_th": "ข้อความทดสอบ",
        "status": "sent",
    }
    values.update(overrides)
    return Alert(**values)


def _subscription(**overrides: Any) -> PushSubscription:
    values: dict[str, Any] = {
        "endpoint": "https://push.example/a",
        "p256dh": "key",
        "auth": "auth",
        "area_ids": [1],
    }
    values.update(overrides)
    return PushSubscription(**values)


@pytest.fixture
def session(db_session: Session) -> Session:
    """A session that already holds one valid area (id 1)."""
    db_session.add(_area())
    db_session.flush()
    return db_session


def _rejected(session: Session, row: object) -> None:
    session.add(row)
    with pytest.raises(IntegrityError):
        session.flush()


# --- area -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_value",
    [
        {"soil_group": "E"},
        {"cn": 0},
        {"cn": 101},
        {"elevation_pctile": 1.5},
        {"drain_capacity_mm_hr": 0},
        {"bank_height_m": 0},
        {"exposure": -0.1},
    ],
)
def test_area_rejects_values_the_risk_engine_cannot_use(
    db_session: Session, bad_value: dict[str, Any]
) -> None:
    _rejected(db_session, _area(**bad_value))


def test_area_must_say_whether_it_is_simulated(db_session: Session) -> None:
    _rejected(db_session, _area(is_simulated=None))


def test_area_geometry_is_a_multipolygon_in_wgs84(session: Session) -> None:
    geometry_type, srid = session.execute(
        select(func.ST_GeometryType(Area.geom), func.ST_SRID(Area.geom)).where(Area.id == 1)
    ).one()

    assert (geometry_type, srid) == ("ST_MultiPolygon", 4326)


def test_area_rejects_a_geometry_that_is_not_a_multipolygon(db_session: Session) -> None:
    db_session.add(_area(geom=WKTElement("POINT(100 13)", srid=4326)))

    with pytest.raises(DBAPIError):
        db_session.flush()


# --- observation and risk_score -------------------------------------------------------


def test_observation_must_belong_to_an_existing_area(db_session: Session) -> None:
    _rejected(
        db_session,
        Observation(
            area_id=404,
            source="mock",
            variable="rain_mm",
            value=1.0,
            observed_at=NOW,
            is_forecast=False,
            is_simulated=True,
        ),
    )


@pytest.mark.parametrize("bad_value", [{"score": 101}, {"score": -1}, {"tier": "extreme"}])
def test_risk_score_rejects_a_score_or_tier_outside_the_scale(
    session: Session, bad_value: dict[str, Any]
) -> None:
    _rejected(session, _risk_score(**bad_value))


def test_risk_score_components_come_back_as_they_were_stored(session: Session) -> None:
    components = {"runoff": 0.42, "tide": 0.9, "missing_inputs": ["canal"]}
    session.add(_risk_score(components=components))
    session.flush()
    session.expire_all()

    assert session.scalars(select(RiskScore.components)).one() == components


# --- alert, push_subscription, alert_ack ----------------------------------------------


@pytest.mark.parametrize("bad_value", [{"status": "invalid_xyz"}, {"tier": "low"}])
def test_alert_rejects_an_unknown_status_or_a_tier_that_never_alerts(
    session: Session, bad_value: dict[str, Any]
) -> None:
    score = _risk_score()
    session.add(score)
    session.flush()

    _rejected(session, _alert(score, **bad_value))


def test_alert_accepts_pending_review_status(session: Session) -> None:
    score = _risk_score()
    session.add(score)
    session.flush()
    alert = _alert(score, status="pending_review")
    session.add(alert)
    session.flush()
    assert alert.status == "pending_review"


def test_push_subscription_endpoint_is_unique(db_session: Session) -> None:
    db_session.add(_subscription())
    db_session.flush()

    _rejected(db_session, _subscription())


def test_subscriptions_can_be_found_by_an_area_they_follow(db_session: Session) -> None:
    db_session.add_all(
        [
            _subscription(endpoint="https://push.example/a", area_ids=[1, 2]),
            _subscription(endpoint="https://push.example/b", area_ids=[3]),
        ]
    )
    db_session.flush()

    endpoints = db_session.scalars(
        select(PushSubscription.endpoint).where(PushSubscription.area_ids.contains([2]))
    ).all()

    assert endpoints == ["https://push.example/a"]


def _acknowledged_alert(session: Session) -> tuple[Alert, PushSubscription]:
    score = _risk_score()
    subscription = _subscription()
    session.add_all([score, subscription])
    session.flush()
    alert = _alert(score)
    session.add(alert)
    session.flush()
    session.add(AlertAck(alert_id=alert.id, subscription_id=subscription.id))
    session.flush()
    return alert, subscription


def test_an_alert_is_acknowledged_once_per_subscription(session: Session) -> None:
    alert, subscription = _acknowledged_alert(session)
    session.expunge_all()

    _rejected(session, AlertAck(alert_id=alert.id, subscription_id=subscription.id))


def test_deleting_a_subscription_keeps_its_acknowledgements_for_the_statistics(
    session: Session,
) -> None:
    _, subscription = _acknowledged_alert(session)

    # Expired subscriptions are deleted; the fact that the alert was acknowledged stays.
    session.execute(delete(PushSubscription).where(PushSubscription.id == subscription.id))
    session.expire_all()

    assert session.scalars(select(AlertAck.subscription_id)).all() == [None]


def test_deleting_an_alert_removes_its_acknowledgements(session: Session) -> None:
    alert, _ = _acknowledged_alert(session)

    session.execute(delete(Alert).where(Alert.id == alert.id))

    assert session.scalar(select(func.count()).select_from(AlertAck)) == 0


# --- community_report, chat_log, admin_user -------------------------------------------


def test_report_coordinates_are_stored_with_only_three_decimals(session: Session) -> None:
    session.add(CommunityReport(area_id=1, flooded=True, lat=13.123456, lon=100.987654))
    session.flush()

    # Read as text straight from the table: what matters is what the database holds, not
    # what the ORM rounds on the way out.
    stored = session.execute(text("SELECT lat::text, lon::text FROM community_report")).one()

    assert tuple(stored) == ("13.123", "100.988")


def test_report_coordinates_are_read_back_as_decimals(session: Session) -> None:
    session.add(CommunityReport(area_id=1, flooded=True, lat=13.5, lon=100.25))
    session.flush()
    session.expire_all()

    report = session.scalars(select(CommunityReport)).one()

    assert (report.lat, report.lon) == (Decimal("13.500"), Decimal("100.250"))


@pytest.mark.parametrize(
    "bad_value", [{"lat": 13.1, "lon": None}, {"depth_cm": -1}, {"lat": 91, "lon": 100}]
)
def test_report_rejects_half_a_coordinate_or_impossible_values(
    session: Session, bad_value: dict[str, Any]
) -> None:
    _rejected(session, CommunityReport(area_id=1, flooded=True, **bad_value))


def test_report_starts_unverified(session: Session) -> None:
    session.add(CommunityReport(area_id=1, flooded=False))
    session.flush()
    session.expire_all()

    assert session.scalars(select(CommunityReport.verified)).one() is False


def test_chat_log_without_tool_calls_stores_an_empty_list(db_session: Session) -> None:
    db_session.add(ChatLog(session_id="s1", question="q", answer="a"))
    db_session.flush()
    db_session.expire_all()

    assert db_session.scalars(select(ChatLog.tools_called)).one() == []


def test_admin_email_is_unique(db_session: Session) -> None:
    db_session.add(AdminUser(email="admin@example.org", password_hash="x", role="admin"))
    db_session.flush()

    _rejected(db_session, AdminUser(email="admin@example.org", password_hash="y", role="admin"))


def test_admin_email_is_stored_in_lower_case_only(db_session: Session) -> None:
    # Otherwise "Admin@example.org" and "admin@example.org" would be two accounts.
    _rejected(db_session, AdminUser(email="Admin@Example.org", password_hash="x", role="admin"))


# --- records that must not disappear --------------------------------------------------


def test_an_admin_who_approved_an_alert_cannot_be_deleted(session: Session) -> None:
    admin = AdminUser(email="approver@example.org", password_hash="x", role="admin")
    score = _risk_score()
    session.add_all([admin, score])
    session.flush()
    session.add(_alert(score, approved_by=admin.id))
    session.flush()

    # Who approved an urgent alert is part of its record.
    with pytest.raises(IntegrityError):
        session.execute(delete(AdminUser).where(AdminUser.id == admin.id))


def test_an_alert_that_has_community_reports_cannot_be_deleted(session: Session) -> None:
    score = _risk_score()
    session.add(score)
    session.flush()
    alert = _alert(score)
    session.add(alert)
    session.flush()
    session.add(CommunityReport(area_id=1, alert_id=alert.id, flooded=True))
    session.flush()

    # Reports linked to an alert become training labels; the link must survive.
    with pytest.raises(IntegrityError):
        session.execute(delete(Alert).where(Alert.id == alert.id))
