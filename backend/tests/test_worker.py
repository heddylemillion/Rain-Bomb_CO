import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from sqlalchemy import Engine

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_worker_idles_then_exits_zero_on_sigterm() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.workers.scheduler"],
        cwd=BACKEND_DIR,
        env={**os.environ, "LOG_LEVEL": "INFO"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    watchdog = threading.Timer(15, proc.kill)  # a silent worker must fail, not hang
    watchdog.start()
    try:
        assert proc.stdout is not None
        lines: list[str] = []
        for line in proc.stdout:
            lines.append(line)
            if "worker started" in line:
                time.sleep(0.5)
                assert proc.poll() is None  # it idles instead of exiting
                proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=10) == 0
        assert any("worker stopped" in line for line in lines)
        # Logged under the module's real name, not "__main__", so that settings applied
        # to the "app" logger tree reach the worker too.
        assert any("app.workers.scheduler worker started" in line for line in lines)
    finally:
        watchdog.cancel()
        proc.kill()


def _run_worker(
    *args: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "app.workers.scheduler", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "LOG_LEVEL": "INFO", **(extra_env or {})},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_once_runs_a_single_cycle_and_exits(test_engine: Engine) -> None:
    # The test database is migrated but holds no areas: the cycle has nothing to score.
    result = _run_worker("--once", "--scenario", "rain_bomb")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "cycle done: 0 areas scored" in output
    assert "scenario rain_bomb" in output


def test_once_with_rain_bomb_scores_seeded_areas_high(test_engine: Engine) -> None:
    from conftest import require_test_engine
    from sqlalchemy import delete, select
    from sqlalchemy.orm import Session

    from app.models import Alert, AlertAck, AlertDelivery, Area, Observation, RiskScore
    from app.scripts.seed import DATA_DIR, load_cn_table, load_tambons, seed_areas

    try:
        with Session(test_engine) as session:
            seed_areas(
                session,
                load_tambons(DATA_DIR / "pilot_tambon.geojson"),
                load_cn_table(DATA_DIR / "cn_table.csv"),
            )
            session.commit()

        result = _run_worker(
            "--once", "--scenario", "rain_bomb", extra_env={"INGEST_ADAPTERS": "mock"}
        )
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "cycle done: 2 areas scored" in output
        assert "scenario rain_bomb" in output

        with Session(test_engine) as session:
            rows = session.execute(
                select(RiskScore.area_id, RiskScore.tier, RiskScore.compound_flag).order_by(
                    RiskScore.area_id
                )
            ).all()
        assert [tuple(row) for row in rows] == [
            (990101, "high", True),
            (990102, "high", True),
        ]
    finally:
        require_test_engine()
        with Session(test_engine) as session:
            session.execute(delete(AlertAck))
            session.execute(delete(AlertDelivery))
            session.execute(delete(Alert))
            session.execute(delete(RiskScore))
            session.execute(delete(Observation))
            session.execute(delete(Area))
            session.commit()


def test_an_unusable_adapter_list_stops_the_worker_at_start() -> None:
    result = _run_worker("--once", extra_env={"INGEST_ADAPTERS": "mock,tmd"})
    assert result.returncode == 2
    assert "not implemented yet" in result.stdout + result.stderr


def test_an_unknown_scenario_is_refused() -> None:
    result = _run_worker("--scenario", "flood")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
