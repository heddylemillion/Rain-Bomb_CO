from datetime import timedelta

import pytest
from conftest import upgrade
from sqlalchemy import Engine

from app.core.config import Settings
from app.services.ingestion.mock import MockAdapter
from app.services.risk_engine.config import RiskConfigError
from app.workers import scheduler
from app.workers.cycle import CycleReport
from app.workers.scheduler import EXIT_BAD_CONFIG, build_scheduler, schema_revisions


def _settings(**values: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_user="u",
        postgres_password="p",  # type: ignore[arg-type]
        postgres_db="d_test",
        **values,  # type: ignore[arg-type]
    )


def test_the_job_runs_every_interval_without_overlap_and_catches_up() -> None:
    built = build_scheduler([MockAdapter()], _settings(ingest_interval_minutes=7))
    (job,) = [job for job in built.get_jobs() if job.id == "ingest_and_score"]
    assert job.trigger.interval == timedelta(minutes=7)
    assert job.max_instances == 1  # a slow cycle is never overlapped
    assert job.coalesce is True  # missed runs collapse into one ...
    assert job.misfire_grace_time is None  # ... which still runs, however late
    assert job.next_run_time is not None  # the first cycle runs right away


def test_schema_revisions_report_a_database_behind_the_code(migration_database: Engine) -> None:
    upgrade(migration_database, "0001")
    current, head = schema_revisions(migration_database)
    assert (current, head) == ("0001", "0003")
    upgrade(migration_database)
    assert schema_revisions(migration_database) == ("0003", "0003")


def test_a_cycle_is_skipped_while_the_schema_is_behind(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(scheduler, "schema_revisions", lambda _engine: ("0001", "0002"))
    called: list[object] = []
    monkeypatch.setattr(scheduler, "run_cycle", lambda *a, **k: called.append(a))
    outcome = scheduler.run_scheduled_cycle([MockAdapter()], _settings())
    assert outcome == "schema_behind"
    assert called == []
    assert "alembic upgrade head" in caplog.text


@pytest.mark.parametrize(
    ("report", "outcome"),
    [
        (CycleReport(areas_scored=2), "ok"),
        (CycleReport(areas_scored=1, areas_failed=1), "failed"),
    ],
)
def test_a_cycle_with_failed_areas_is_reported_as_failed(
    monkeypatch: pytest.MonkeyPatch, report: CycleReport, outcome: str
) -> None:
    monkeypatch.setattr(scheduler, "schema_revisions", lambda _engine: ("0002", "0002"))
    monkeypatch.setattr(scheduler, "run_cycle", lambda *a, **k: report)

    class NoSession:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(scheduler, "get_sessionmaker", lambda: lambda: NoSession())
    assert scheduler.run_scheduled_cycle([MockAdapter()], _settings()) == outcome


@pytest.mark.parametrize(("outcome", "code"), [("ok", 0), ("failed", 1), ("schema_behind", 2)])
def test_once_exit_codes(monkeypatch: pytest.MonkeyPatch, outcome: str, code: int) -> None:
    monkeypatch.setattr(scheduler, "run_scheduled_cycle", lambda *_a: outcome)
    monkeypatch.setattr(scheduler, "run_scheduled_dispatch", lambda *_a: "ok")
    assert scheduler.main(["--once"]) == code


def test_a_broken_risk_config_stops_the_worker_at_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RiskConfigError("risk_weights.yaml: weights must add up to 1")

    monkeypatch.setattr(scheduler, "get_config", broken)
    assert scheduler.main(["--once"]) == EXIT_BAD_CONFIG
    assert "weights must add up to 1" in caplog.text
