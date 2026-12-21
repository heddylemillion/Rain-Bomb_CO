"""The worker raises alerts after scoring each area and dispatches them every minute;
neither alerts nor pushes can stop the scoring."""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from alert_builders import FakeSender, policy_settings
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Alert, RiskScore
from app.services.alerts.templates_th import TemplateError
from app.services.ingestion.mock import MockAdapter
from app.workers import cycle, scheduler
from app.workers.cycle import CycleReport, run_cycle
from app.workers.scheduler import DISPATCH_INTERVAL, EXIT_BAD_CONFIG, build_scheduler

NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)
STALE = timedelta(minutes=60)


def mock(at: datetime, scenario: str = "normal") -> MockAdapter:
    return MockAdapter(scenario, clock=lambda: at)  # type: ignore[arg-type]


def alerts(session: Session) -> list[Alert]:
    return list(session.scalars(select(Alert).order_by(Alert.area_id, Alert.id)))


def _settings(**values: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_user="u",
        postgres_password="p",  # type: ignore[arg-type]
        postgres_db="d_test",
        **values,  # type: ignore[arg-type]
    )


# --- the scoring cycle raises and expires alerts ----------------------------------------------


def test_a_rain_bomb_raises_urgent_alerts_waiting_for_approval(seeded: Session) -> None:
    report = run_cycle(
        seeded,
        [mock(NOW, "rain_bomb")],
        now=NOW,
        stale_after=STALE,
        alert_policy=policy_settings(),
    )
    assert (report.areas_scored, report.alerts_raised, report.alert_failures) == (2, 2, 0)
    rows = alerts(seeded)
    assert [(a.area_id, a.tier, a.status) for a in rows] == [
        (990101, "high", "pending_review"),
        (990102, "high", "pending_review"),
    ]
    scores = {s.area_id: s.id for s in seeded.scalars(select(RiskScore))}
    assert {a.area_id: a.risk_score_id for a in rows} == scores
    assert all(a.created_at == NOW for a in rows)


def test_when_the_rain_bomb_is_over_its_alerts_expire(seeded: Session) -> None:
    run_cycle(
        seeded, [mock(NOW, "rain_bomb")], now=NOW, stale_after=STALE, alert_policy=policy_settings()
    )
    later = NOW + timedelta(minutes=15)
    report = run_cycle(
        seeded, [mock(later)], now=later, stale_after=STALE, alert_policy=policy_settings()
    )
    assert report.alerts_expired == 2
    assert {a.status for a in alerts(seeded)} == {"expired"}


def test_alerts_can_be_left_out(seeded: Session) -> None:
    report = run_cycle(
        seeded, [mock(NOW, "rain_bomb")], now=NOW, stale_after=STALE, raise_alerts=False
    )
    assert report.areas_scored == 2
    assert alerts(seeded) == []


def test_a_failing_alert_policy_keeps_the_score(
    seeded: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("policy bug")

    monkeypatch.setattr(cycle, "apply_policy", broken)
    with caplog.at_level(logging.ERROR):
        report = run_cycle(
            seeded,
            [mock(NOW, "rain_bomb")],
            now=NOW,
            stale_after=STALE,
            alert_policy=policy_settings(),
        )
    assert (report.areas_scored, report.areas_failed, report.alert_failures) == (2, 0, 2)
    assert len(seeded.scalars(select(RiskScore)).all()) == 2
    assert "policy bug" in caplog.text


# --- the scheduler: a dispatch job every minute -------------------------------------------------


def test_the_dispatch_job_runs_every_minute_without_overlap() -> None:
    built = build_scheduler([MockAdapter()], _settings(), sender=FakeSender())
    jobs = {job.id: job for job in built.get_jobs()}
    assert set(jobs) == {"ingest_and_score", "dispatch_alerts", "chat_audit_retention"}
    job = jobs["dispatch_alerts"]
    assert timedelta(minutes=1) == DISPATCH_INTERVAL
    assert job.trigger.interval == DISPATCH_INTERVAL
    assert job.max_instances == 1
    assert job.coalesce is True
    assert job.misfire_grace_time is None
    assert job.next_run_time is not None


class NoSession:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *exc: object) -> None:
        return None


def test_a_dispatch_run_is_skipped_while_the_schema_is_behind(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(scheduler, "schema_revisions", lambda _engine: ("0002", "0004"))
    called: list[object] = []
    monkeypatch.setattr(scheduler, "dispatch", lambda *a, **k: called.append(a))
    assert scheduler.run_scheduled_dispatch(FakeSender(), _settings()) == "schema_behind"
    assert called == []
    assert "alembic upgrade head" in caplog.text


def test_a_crashing_dispatch_run_is_logged_and_the_next_one_still_runs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(scheduler, "schema_revisions", lambda _engine: ("0004", "0004"))
    monkeypatch.setattr(scheduler, "get_sessionmaker", lambda: lambda: NoSession())
    monkeypatch.setattr(scheduler, "_record_health", lambda *_a: None)

    def crash(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(scheduler, "dispatch", crash)
    with caplog.at_level(logging.ERROR):
        assert scheduler.run_scheduled_dispatch(FakeSender(), _settings()) == "failed"
    assert "database went away" in caplog.text


def test_a_dispatch_run_passes_the_sender_and_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scheduler, "schema_revisions", lambda _engine: ("0004", "0004"))
    monkeypatch.setattr(scheduler, "get_sessionmaker", lambda: lambda: NoSession())
    monkeypatch.setattr(scheduler, "_record_health", lambda *_a: None)
    seen: dict[str, object] = {}

    def record(_session: object, sender: object, **kwargs: object) -> object:
        seen.update(kwargs, sender=sender)
        from app.services.alerts.dispatcher import DispatchReport

        return DispatchReport()

    monkeypatch.setattr(scheduler, "dispatch", record)
    sender = FakeSender()
    settings = _settings(push_ttl_seconds=120, ack_resend_minutes=7, max_resends=2)
    assert scheduler.run_scheduled_dispatch(sender, settings) == "ok"
    assert seen["sender"] is sender
    delivery = seen["settings"]
    assert delivery.ttl_seconds == 120  # type: ignore[attr-defined]
    assert delivery.policy.ack_resend == timedelta(minutes=7)  # type: ignore[attr-defined]
    assert delivery.policy.max_resends == 2  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("cycle_outcome", "dispatch_outcome", "code"),
    [("ok", "ok", 0), ("failed", "ok", 1), ("ok", "failed", 1), ("ok", "schema_behind", 2)],
)
def test_once_runs_a_cycle_then_one_dispatch(
    monkeypatch: pytest.MonkeyPatch, cycle_outcome: str, dispatch_outcome: str, code: int
) -> None:
    order: list[str] = []
    monkeypatch.setattr(
        scheduler, "run_scheduled_cycle", lambda *_a: order.append("cycle") or cycle_outcome
    )
    monkeypatch.setattr(
        scheduler,
        "run_scheduled_dispatch",
        lambda *_a: order.append("dispatch") or dispatch_outcome,
    )
    assert scheduler.main(["--once"]) == code
    assert order == ["cycle", "dispatch"]


def test_broken_templates_stop_the_worker_at_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise TemplateError("action_templates_th.yaml: placeholder phone not allowed")

    monkeypatch.setattr(scheduler, "get_templates", broken)
    assert scheduler.main(["--once"]) == EXIT_BAD_CONFIG
    assert "placeholder phone" in caplog.text


def test_without_vapid_keys_the_worker_says_alerts_are_not_pushed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(scheduler, "build_sender", lambda _settings: None)
    monkeypatch.setattr(scheduler, "run_scheduled_cycle", lambda *_a: "ok")
    monkeypatch.setattr(scheduler, "run_scheduled_dispatch", lambda *_a: "ok")
    with caplog.at_level(logging.WARNING):
        assert scheduler.main(["--once"]) == 0
    assert "Web Push is off" in caplog.text


def test_the_cycle_report_counts_alerts() -> None:
    report = CycleReport()
    assert (report.alerts_raised, report.alerts_expired, report.alert_failures) == (0, 0, 0)
