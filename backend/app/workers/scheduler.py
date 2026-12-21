"""Background worker entrypoint: `python -m app.workers.scheduler [--scenario S] [--once]`.

Two jobs, both started right away:
- every INGEST_INTERVAL_MINUTES it fetches new observations from the adapters in
  INGEST_ADAPTERS, stores a fresh risk score for every area and applies the alert policy
  (app/workers/cycle.py);
- every minute it pushes the alerts that are due (services/alerts/dispatcher.py): newly
  sent or approved ones, retries and resends of urgent alerts nobody acknowledged. Without
  VAPID keys it only logs that alerts in force are not pushed.
SIGTERM or SIGINT stop it cleanly.

    --scenario rain_bomb   make the mock source simulate a rain bomb (overrides MOCK_SCENARIO)
    --once                 run a single cycle, then one dispatch, and exit. Exit code 0: every
                           area scored; 1: the cycle or the dispatch crashed or an area failed;
                           2: bad configuration or the database schema is behind the code
                           (run alembic upgrade head)
"""

import argparse
import logging
import signal
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import Literal

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from apscheduler.schedulers.base import SchedulerNotRunningError
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.logging import configure_logging
from app.models.component_health import HealthComponent, HealthDetail, HealthState
from app.services.alerts.dispatcher import dispatch
from app.services.alerts.settings import delivery_settings, policy_settings
from app.services.alerts.templates_th import TemplateError, get_templates
from app.services.alerts.webpush import PushSender, build_sender
from app.services.chat_audit_retention import delete_expired_chat_audits
from app.services.ingestion.base import Adapter
from app.services.ingestion.mock import SCENARIOS
from app.services.ingestion.registry import build_adapters
from app.services.risk_engine.config import RiskConfigError, get_config
from app.services.system_health import record_component_health
from app.workers.cycle import run_cycle

# Named explicitly: run with `python -m`, this module's __name__ is "__main__".
logger = logging.getLogger("app.workers.scheduler")

# Exit code for a configuration the worker cannot run with (same as argparse errors).
EXIT_BAD_CONFIG = 2
# How often alerts that are due are pushed (approvals and resends need not wait for the
# next scoring cycle).
DISPATCH_INTERVAL = timedelta(minutes=1)
CHAT_AUDIT_CLEANUP_INTERVAL = timedelta(days=1)

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "alembic"

Outcome = Literal["ok", "failed", "schema_behind"]
_ONCE_EXIT_CODES: dict[Outcome, int] = {"ok": 0, "failed": 1, "schema_behind": EXIT_BAD_CONFIG}


def schema_revisions(engine: Engine) -> tuple[str | None, str | None]:
    """(revision the database is at, latest revision in the code)."""
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS_DIR))
    head = ScriptDirectory.from_config(config).get_current_head()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
    return current, head


def _schema_behind(job: str) -> bool:
    """True (and logged) when the database is not at the latest migration."""
    current, head = schema_revisions(get_engine())
    if current == head:
        return False
    # Writing to an older schema would, for one, store duplicate observations.
    logger.error(
        "database schema is at revision %s but the code needs %s: run "
        "`alembic upgrade head`; %s skipped",
        current,
        head,
        job,
    )
    return True


def _record_health(
    component: HealthComponent, status: HealthState, detail: HealthDetail
) -> None:
    """Persist the latest worker outcome; a failed health write must not stop the job."""
    try:
        with get_sessionmaker()() as session:
            record_component_health(session, component, status, detail, datetime.now(UTC))
            session.commit()
    except SQLAlchemyError:
        logger.warning(
            "component health state could not be saved",
            extra={"event": "component_health_write_failed", "component": component},
        )


def run_scheduled_cycle(adapters: Sequence[Adapter], settings: Settings) -> Outcome:
    """One cycle at the current time. Every problem is logged here."""
    try:
        if _schema_behind("cycle"):
            return "schema_behind"
        with get_sessionmaker()() as session:
            report = run_cycle(
                session,
                adapters,
                now=datetime.now(UTC),
                stale_after=timedelta(minutes=settings.stale_threshold_minutes),
                alert_policy=policy_settings(settings, get_config()),
                templates=get_templates(),
            )
        _record_health(
            "scheduler",
            "degraded" if report.areas_failed else "ok",
            "failed" if report.areas_failed else "healthy",
        )
    except Exception:
        _record_health("scheduler", "down", "failed")
        logger.exception("cycle failed; the next one runs as scheduled")
        return "failed"
    return "failed" if report.areas_failed else "ok"


def run_scheduled_dispatch(sender: PushSender | None, settings: Settings) -> Outcome:
    """Push what is due at the current time. Every problem is logged here."""
    try:
        if _schema_behind("dispatch"):
            return "schema_behind"
        with get_sessionmaker()() as session:
            report = dispatch(
                session,
                sender,
                now=datetime.now(UTC),
                settings=delivery_settings(settings, get_config()),
                templates=get_templates(),
            )
        if sender is None:
            _record_health("push", "degraded", "not_configured")
        elif report.failed:
            _record_health("push", "degraded", "dispatch_error")
        else:
            _record_health("push", "ok", "healthy")
    except Exception:
        _record_health("push", "down", "failed")
        logger.exception("dispatch failed; the next one runs in a minute")
        return "failed"
    return "ok"


def run_scheduled_chat_audit_cleanup() -> Outcome:
    """Delete chat request metadata when it reaches the approved 90-day retention limit."""
    try:
        if _schema_behind("chat audit cleanup"):
            return "schema_behind"
        with get_sessionmaker()() as session:
            delete_expired_chat_audits(session, now=datetime.now(UTC))
            session.commit()
        logger.info(
            "chat audit retention cleanup completed",
            extra={"event": "chat_audit_retention_cleanup"},
        )
    except SQLAlchemyError:
        logger.exception("chat audit retention cleanup failed")
        return "failed"
    return "ok"


def build_scheduler(
    adapters: Sequence[Adapter], settings: Settings, sender: PushSender | None = None
) -> BlockingScheduler:
    """The scheduler with its two jobs: a cycle every INGEST_INTERVAL_MINUTES and a
    dispatch every DISPATCH_INTERVAL. They run in separate threads."""
    scheduler = BlockingScheduler(timezone=UTC)
    scheduler.add_job(
        run_scheduled_cycle,
        "interval",
        args=(adapters, settings),
        id="ingest_and_score",
        minutes=settings.ingest_interval_minutes,
        next_run_time=datetime.now(UTC),  # the first cycle runs right away
        max_instances=1,  # a slow cycle is never overlapped by the next one
        coalesce=True,  # after a stall, missed runs collapse into one ...
        misfire_grace_time=None,  # ... which runs however late it is (default: 1 s)
    )
    scheduler.add_job(
        run_scheduled_dispatch,
        "interval",
        args=(sender, settings),
        id="dispatch_alerts",
        seconds=DISPATCH_INTERVAL.total_seconds(),
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=None,
    )
    scheduler.add_job(
        run_scheduled_chat_audit_cleanup,
        "interval",
        id="chat_audit_retention",
        seconds=CHAT_AUDIT_CLEANUP_INTERVAL.total_seconds(),
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
        misfire_grace_time=None,
    )
    return scheduler


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.workers.scheduler")
    parser.add_argument(
        "--scenario",
        choices=SCENARIOS,
        help="scenario of the mock source (default: MOCK_SCENARIO)",
    )
    parser.add_argument("--once", action="store_true", help="run one cycle and exit")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    scenario = args.scenario or settings.mock_scenario
    try:
        # A broken risk_weights.yaml or action_templates_th.yaml stops the worker now, not
        # every cycle.
        get_config()
        get_templates()
        adapters = build_adapters(settings.ingest_adapter_names, scenario=scenario)
    except (RiskConfigError, TemplateError, ValueError) as error:
        logger.error("cannot start the worker: %s", error)
        return EXIT_BAD_CONFIG
    sender = build_sender(settings)
    if sender is None:
        logger.warning(
            "Web Push is off (no usable VAPID keys): alerts are raised and stored but not "
            "pushed; see python -m app.scripts.generate_vapid"
        )
    description = (
        f"adapters {', '.join(a.name for a in adapters)}, scenario {scenario}, "
        f"every {settings.ingest_interval_minutes} min, push {'on' if sender else 'off'}"
    )

    if args.once:
        logger.info("worker running one cycle and one dispatch (%s)", description)
        cycle_outcome = run_scheduled_cycle(adapters, settings)
        dispatch_outcome = run_scheduled_dispatch(sender, settings)
        return max(_ONCE_EXIT_CODES[cycle_outcome], _ONCE_EXIT_CODES[dispatch_outcome])

    scheduler = build_scheduler(adapters, settings, sender)

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        # A cycle already running is not interrupted: wait for it, then stop.
        logger.info("stop requested; letting a running cycle finish")
        try:
            scheduler.shutdown(wait=True)
        except SchedulerNotRunningError:
            sys.exit(0)

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    # Logged only once the handlers are installed: from here on a stop request is honoured.
    logger.info("worker started (%s)", description)
    scheduler.start()
    logger.info("worker stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
