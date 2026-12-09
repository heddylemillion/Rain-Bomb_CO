import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.models import Area, Observation, RiskScore
from app.scripts.seed import DATA_DIR, load_cn_table, load_tambons, seed_areas
from app.services.ingestion.base import Adapter, AdapterError
from app.services.ingestion.mock import MockAdapter
from app.services.risk_engine.config import load_config
from app.workers.cycle import run_cycle

NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)
STALE = timedelta(minutes=60)
AREA_IDS = (990101, 990102)


@pytest.fixture
def seeded(db_session: Session) -> Session:
    seed_areas(
        db_session,
        load_tambons(DATA_DIR / "pilot_tambon.geojson"),
        load_cn_table(DATA_DIR / "cn_table.csv"),
    )
    db_session.commit()
    return db_session


def mock(at: datetime = NOW, scenario: str = "normal") -> MockAdapter:
    return MockAdapter(scenario, clock=lambda: at)  # type: ignore[arg-type]


def _scores(session: Session, area_id: int) -> list[RiskScore]:
    query = select(RiskScore).where(RiskScore.area_id == area_id).order_by(RiskScore.id)
    return list(session.scalars(query))


def _observation_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Observation)) or 0


class Broken(Adapter):
    name = "broken"

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        raise AdapterError("source is down")


class Crashing(Adapter):
    name = "crashing"

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        raise ZeroDivisionError("bug in an adapter")


class WrongSource(Adapter):
    name = "wrong"

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        row = Observation(
            area_id=area.id,
            source="someone-else",
            variable="rain_mm",
            value=1.0,
            observed_at=NOW,
            is_forecast=False,
            is_simulated=True,
        )
        return [row]


# --- one cycle ---------------------------------------------------------------------------


def test_a_cycle_stores_observations_and_one_score_per_area(seeded: Session) -> None:
    report = run_cycle(seeded, [mock()], now=NOW, stale_after=STALE)
    assert report.areas_scored == 2
    assert report.areas_failed == 0
    assert report.observations_stored > 0
    assert report.observations_stored == _observation_count(seeded)
    for area_id in AREA_IDS:
        (score,) = _scores(seeded, area_id)
        assert score.computed_at == NOW
        assert score.valid_for == NOW
        assert score.engine_version == load_config().engine_version
        assert score.is_simulated is True
        assert score.data_version.startswith("obs-")
        assert len(score.data_version) == len("obs-") + 16
        assert score.components["missing_inputs"] == []
        assert set(score.components["input_sources"]) == {
            "rain_mm",
            "rain_intensity_mm_hr",
            "tide_max_next6h_m",
            "tide_pctile",
            "canal_level_m",
        }
        assert score.tier in ("low", "medium", "high")


def test_every_stored_observation_is_simulated(seeded: Session) -> None:
    run_cycle(seeded, [mock()], now=NOW, stale_after=STALE)
    flags = set(seeded.scalars(select(Observation.is_simulated)))
    assert flags == {True}


def test_a_second_cycle_stores_no_duplicates_but_a_new_score(seeded: Session) -> None:
    run_cycle(seeded, [mock()], now=NOW, stale_after=STALE)
    stored = _observation_count(seeded)
    later = NOW + timedelta(minutes=15)
    report = run_cycle(seeded, [mock(later)], now=later, stale_after=STALE)
    assert report.observations_stored == 0
    assert _observation_count(seeded) == stored
    first, second = _scores(seeded, 990101)
    assert second.computed_at == later
    assert second.data_version == first.data_version  # the same observations were used


def test_the_next_hour_adds_new_readings_and_a_new_forecast(seeded: Session) -> None:
    run_cycle(seeded, [mock()], now=NOW, stale_after=STALE)
    later = NOW + timedelta(hours=1)
    report = run_cycle(seeded, [mock(later)], now=later, stale_after=STALE)
    # Per area: 1 rain + 1 canal reading, and a new issue of 6 rain + 12 tide + 12 pctile.
    assert report.observations_stored == 2 * (2 + 6 + 12 + 12)
    first, second = _scores(seeded, 990101)
    assert second.data_version != first.data_version


def test_only_new_readings_are_requested(seeded: Session) -> None:
    calls: list[datetime] = []

    class Spy(MockAdapter):
        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            calls.append(since)
            return super().fetch(area, since)

    spy = Spy(clock=lambda: NOW)
    run_cycle(seeded, [spy], now=NOW, stale_after=STALE)
    assert calls == [NOW - timedelta(hours=48)] * 2  # nothing stored yet
    calls.clear()
    run_cycle(seeded, [spy], now=NOW, stale_after=STALE)
    assert calls == [datetime(2026, 12, 9, 10, tzinfo=UTC)] * 2  # the newest reading


# --- the rain bomb scenario --------------------------------------------------------------


def test_rain_bomb_scores_both_sample_tambons_high(seeded: Session) -> None:
    run_cycle(seeded, [mock(scenario="rain_bomb")], now=NOW, stale_after=STALE)
    for area_id in AREA_IDS:
        (score,) = _scores(seeded, area_id)
        assert score.tier == "high"
        assert score.compound_flag is True


# --- failures stay contained --------------------------------------------------------------


@pytest.mark.parametrize("bad", [Broken(), Crashing(), WrongSource()], ids=lambda a: a.name)
def test_a_failing_source_does_not_stop_the_cycle(
    seeded: Session, bad: Adapter, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        report = run_cycle(seeded, [bad, mock()], now=NOW, stale_after=STALE)
    assert report.adapter_failures == 2  # once per area
    assert report.areas_scored == 2
    for area_id in AREA_IDS:
        (score,) = _scores(seeded, area_id)
        assert score.components["missing_inputs"] == []  # the mock still provided everything
    assert any(bad.name in record.getMessage() for record in caplog.records)
    sources = set(seeded.scalars(select(Observation.source)))
    assert sources == {"mock"}


def test_with_every_source_down_the_score_uses_fallbacks_and_says_so(seeded: Session) -> None:
    run_cycle(seeded, [Broken()], now=NOW, stale_after=STALE)
    (score,) = _scores(seeded, 990101)
    assert score.components["missing_inputs"] == [
        "rain_mm",
        "rain_intensity_mm_hr",
        "tide_max_next6h_m",
        "tide_pctile",
        "canal_level_m",
    ]
    assert score.data_version == "obs-none"
    assert score.is_simulated is True  # the sample tambon itself is simulated
    assert {s["status"] for s in score.components["input_sources"].values()} == {"no_data"}


def test_stale_data_is_left_out_and_reported(seeded: Session) -> None:
    class MockDown(Adapter):
        name = "mock"  # the same source as before, now unreachable

        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            raise AdapterError("timeout")

    run_cycle(seeded, [mock()], now=NOW, stale_after=STALE)
    later = NOW + timedelta(hours=3)
    run_cycle(seeded, [MockDown()], now=later, stale_after=STALE)
    _, stale = _scores(seeded, 990101)
    assert len(stale.components["missing_inputs"]) == 5
    statuses = {s["status"] for s in stale.components["input_sources"].values()}
    assert statuses == {"stale"}


def test_a_real_area_with_real_data_is_not_simulated(seeded: Session) -> None:
    area = seeded.get(Area, 990101)
    assert area is not None
    area.is_simulated = False
    seeded.commit()

    class Real(MockAdapter):
        name = "real"

        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            rows = super().fetch(area, since)
            for row in rows:
                row.source = "real"
                row.is_simulated = False
            return rows

    run_cycle(seeded, [Real(clock=lambda: NOW)], now=NOW, stale_after=STALE)
    (real,) = _scores(seeded, 990101)
    (simulated_area,) = _scores(seeded, 990102)
    assert real.is_simulated is False
    assert simulated_area.is_simulated is True


def test_a_naive_now_is_refused(seeded: Session) -> None:
    with pytest.raises(ValueError, match="time zone"):
        run_cycle(seeded, [mock()], now=datetime(2026, 12, 9, 10, 7), stale_after=STALE)


# --- the unique index ----------------------------------------------------------------------


def test_the_same_reading_cannot_be_stored_twice(seeded: Session) -> None:
    def reading() -> Observation:
        return Observation(
            area_id=990101,
            source="mock",
            variable="canal_level_m",
            value=1.0,
            observed_at=NOW,
            is_forecast=False,
            valid_for=None,
            is_simulated=True,
        )

    seeded.add(reading())
    seeded.commit()
    seeded.add(reading())
    with pytest.raises(IntegrityError):
        seeded.commit()
    seeded.rollback()


def test_switching_back_from_rain_bomb_ignores_the_drill_data(seeded: Session) -> None:
    run_cycle(seeded, [mock(scenario="rain_bomb")], now=NOW, stale_after=STALE)
    later = NOW + timedelta(minutes=15)
    run_cycle(seeded, [mock(later)], now=later, stale_after=STALE)
    for area_id in AREA_IDS:
        drill, normal = _scores(seeded, area_id)
        assert drill.tier == "high"
        assert drill.components["input_sources"]["canal_level_m"]["source"] == "mock_rain_bomb"
        assert normal.tier != "high"
        assert normal.components["input_sources"]["canal_level_m"]["source"] == "mock"


def test_rows_the_database_refuses_drop_only_that_source(
    seeded: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.workers import cycle

    class Second(MockAdapter):
        name = "second"

    original = cycle._store

    def refuse_second(session: Session, rows: list[Observation]) -> int:
        stored = original(session, rows)  # the rows reach the database ...
        if rows and rows[0].source == "second":  # ... and then it refuses them
            raise DataError("INSERT", {}, Exception("value out of range"))
        return stored

    monkeypatch.setattr(cycle, "_store", refuse_second)
    with caplog.at_level(logging.WARNING):
        report = run_cycle(seeded, [mock(), Second(clock=lambda: NOW)], now=NOW, stale_after=STALE)
    assert report.areas_scored == 2
    assert report.adapter_failures == 2
    assert set(seeded.scalars(select(Observation.source))) == {"mock"}  # "second" undone
    for area_id in AREA_IDS:
        (score,) = _scores(seeded, area_id)
        assert score.components["missing_inputs"] == []
