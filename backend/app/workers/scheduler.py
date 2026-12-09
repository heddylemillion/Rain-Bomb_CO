"""Background worker entrypoint: `python -m app.workers.scheduler [--scenario S] [--once]`.

Every INGEST_INTERVAL_MINUTES (and once right at start) it fetches new observations from
the adapters in INGEST_ADAPTERS and stores a fresh risk score for every area
(app/workers/cycle.py). SIGTERM or SIGINT stop it cleanly.

    --scenario rain_bomb   make the mock source simulate a rain bomb (overrides MOCK_SCENARIO)
    --once                 run a single cycle and exit. Exit code 0: every area scored;
                           1: the cycle crashed or an area failed; 2: bad configuration or
                           the database schema is behind the code (run alembic upgrade head)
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

from app.core.config import Settings, get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.logging import configure_logging
from app.services.ingestion.base import Adapter
from app.services.ingestion.mock import SCENARIOS
from app.services.ingestion.registry import build_adapters
from app.services.risk_engine.config import RiskConfigError, get_config
from app.workers.cycle import run_cycle

# Named explicitly: run with `python -m`, this module's __name__ is "__main__".
logger = logging.getLogger("app.workers.scheduler")

# Exit code for a configuration the worker cannot run with (same as argparse errors).
EXIT_BAD_CONFIG = 2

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


def run_scheduled_cycle(adapters: Sequence[Adapter], settings: Settings) -> Outcome:
    """One cycle at the current time. Every problem is logged here."""
    try:
        current, head = schema_revisions(get_engine())
        if current != head:
            # Writing to an older schema would, for one, store duplicate observations.
            logger.error(
                "database schema is at revision %s but the code needs %s: run "
                "`alembic upgrade head`; cycle skipped",
                current,
                head,
            )
            return "schema_behind"
        with get_sessionmaker()() as session:
            report = run_cycle(
                session,
                adapters,
                now=datetime.now(UTC),
                stale_after=timedelta(minutes=settings.stale_threshold_minutes),
            )
    except Exception:
        logger.exception("cycle failed; the next one runs as scheduled")
        return "failed"
    return "failed" if report.areas_failed else "ok"


def build_scheduler(adapters: Sequence[Adapter], settings: Settings) -> BlockingScheduler:
    """The scheduler with its one job: a cycle every INGEST_INTERVAL_MINUTES."""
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
        get_config()  # a broken risk_weights.yaml stops the worker now, not every cycle
        adapters = build_adapters(settings.ingest_adapter_names, scenario=scenario)
    except (RiskConfigError, ValueError) as error:
        logger.error("cannot start the worker: %s", error)
        return EXIT_BAD_CONFIG
    description = (
        f"adapters {', '.join(a.name for a in adapters)}, scenario {scenario}, "
        f"every {settings.ingest_interval_minutes} min"
    )

    if args.once:
        logger.info("worker running one cycle (%s)", description)
        return _ONCE_EXIT_CODES[run_scheduled_cycle(adapters, settings)]

    scheduler = build_scheduler(adapters, settings)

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
