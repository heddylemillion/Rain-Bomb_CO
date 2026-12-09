import itertools
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from app.models import Area, Observation
from app.services.ingestion.base import validate_observations
from app.services.ingestion.mock import MockAdapter
from app.services.risk_engine.config import load_config
from app.services.risk_engine.inputs import build_inputs
from app.services.risk_engine.scorer import compute

CONFIG = load_config()
NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)
HOUR = timedelta(hours=1)
LOCAL = timedelta(hours=7)  # Thailand, UTC+7

# The two sample tambons in data/seed.
TAMBON_1 = Area(
    id=990101,
    cn=83.0,
    elevation_pctile=0.15,
    drain_capacity_mm_hr=40.0,
    bank_height_m=1.8,
    exposure=0.8,
    is_simulated=True,
)
TAMBON_2 = Area(
    id=990102,
    cn=78.0,
    elevation_pctile=0.45,
    drain_capacity_mm_hr=25.0,
    bank_height_m=2.5,
    exposure=0.4,
    is_simulated=True,
)


def clock_at(moment: datetime):  # type: ignore[no-untyped-def]
    return lambda: moment


def _key(row: Observation) -> tuple[object, ...]:
    return (row.variable, row.observed_at, row.valid_for, row.value, row.is_forecast)


def _score(adapter: MockAdapter, area: Area, now: datetime):  # type: ignore[no-untyped-def]
    rows = adapter.fetch(area, now - 48 * HOUR)
    for index, row in enumerate(rows, start=1):
        row.id = index
    built = build_inputs(
        rows,
        now=now,
        windows=CONFIG.inputs,
        stale_after=timedelta(minutes=60),
        source_order=(adapter.name,),
    )
    return compute(area, built.inputs, config=CONFIG), built


def _history(area: Area, days: int, scenario: str = "normal") -> list[Observation]:
    """Observed rows for `days` days, fetched in 48-hour slices."""
    rows: list[Observation] = []
    start = datetime(2026, 6, 1, tzinfo=UTC)
    for step in range(0, days * 24, 48):
        moment = start + timedelta(hours=step + 48)
        adapter = MockAdapter(scenario, clock=clock_at(moment))  # type: ignore[arg-type]
        rows += [r for r in adapter.fetch(area, moment - 48 * HOUR) if not r.is_forecast]
    return rows


# --- contract ------------------------------------------------------------------------------


def test_every_row_is_simulated_and_meets_the_contract() -> None:
    adapter = MockAdapter(clock=clock_at(NOW))
    rows = adapter.fetch(TAMBON_1, NOW - 6 * HOUR)
    assert rows
    assert all(r.is_simulated is True for r in rows)
    assert all(r.source == "mock" and r.area_id == 990101 for r in rows)
    assert validate_observations(adapter, TAMBON_1, rows) == rows


def test_the_same_seed_and_time_give_the_same_rows() -> None:
    first = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 24 * HOUR)
    second = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 24 * HOUR)
    other_seed = MockAdapter(clock=clock_at(NOW), seed=7).fetch(TAMBON_1, NOW - 24 * HOUR)
    assert [_key(r) for r in first] == [_key(r) for r in second]
    assert [_key(r) for r in first] != [_key(r) for r in other_seed]


def test_overlapping_fetches_agree_on_the_hours_they_share() -> None:
    early = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 24 * HOUR)
    later = MockAdapter(clock=clock_at(NOW + 3 * HOUR)).fetch(TAMBON_1, NOW - 24 * HOUR)
    observed_later = {_key(r) for r in later if not r.is_forecast}
    assert {_key(r) for r in early if not r.is_forecast} <= observed_later


def test_areas_get_different_weather() -> None:
    one = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 48 * HOUR)
    two = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_2, NOW - 48 * HOUR)
    assert [r.value for r in one] != [r.value for r in two]


# --- time windows --------------------------------------------------------------------------


def test_observed_rows_are_hourly_after_since_and_up_to_now() -> None:
    rows = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 5 * HOUR)
    observed = [r for r in rows if not r.is_forecast]
    for variable in ("rain_mm", "canal_level_m"):
        stamps = sorted(r.observed_at for r in observed if r.variable == variable)
        assert stamps == [datetime(2026, 12, 9, h, tzinfo=UTC) for h in range(6, 11)]


def test_since_older_than_48_hours_is_capped() -> None:
    rows = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - 30 * 24 * HOUR)
    rain = [r for r in rows if r.variable == "rain_mm" and not r.is_forecast]
    assert len(rain) == 48
    assert min(r.observed_at for r in rain) > NOW - 48 * HOUR


def test_nothing_new_since_the_last_hour_gives_only_the_forecast() -> None:
    rows = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, datetime(2026, 12, 9, 10, tzinfo=UTC))
    assert all(r.is_forecast for r in rows)


def test_the_forecast_is_issued_on_the_hour_for_the_hours_ahead() -> None:
    rows = MockAdapter(clock=clock_at(NOW)).fetch(TAMBON_1, NOW - HOUR)
    issue = datetime(2026, 12, 9, 10, tzinfo=UTC)
    by_variable: dict[str, list[Observation]] = defaultdict(list)
    for row in rows:
        if row.is_forecast:
            by_variable[row.variable].append(row)
    assert {r.observed_at for rs in by_variable.values() for r in rs} == {issue}
    expected = {"rain_mm": 6, "tide_m": 12, "tide_pctile": 12}
    assert {k: len(v) for k, v in by_variable.items()} == expected
    for variable, count in expected.items():
        stamps = sorted(r.valid_for for r in by_variable[variable] if r.valid_for is not None)
        assert stamps == [issue + HOUR * k for k in range(1, count + 1)]


def test_a_naive_clock_is_refused() -> None:
    adapter = MockAdapter(clock=clock_at(datetime(2026, 12, 9, 10, 7)))
    with pytest.raises(ValueError, match="time zone"):
        adapter.fetch(TAMBON_1, NOW - HOUR)


def test_an_unknown_scenario_is_refused() -> None:
    with pytest.raises(ValueError, match="scenario"):
        MockAdapter("flood")  # type: ignore[arg-type]


# --- realism (60 days, normal scenario) ---------------------------------------------------


@pytest.fixture(scope="module")
def history() -> list[Observation]:
    return _history(TAMBON_1, days=60)


def test_rain_is_hourly_depth_within_physical_limits(history: list[Observation]) -> None:
    rain = [r.value for r in history if r.variable == "rain_mm"]
    assert len(rain) == 60 * 24
    assert min(rain) >= 0.0
    assert max(rain) <= 120.0
    dry = sum(1 for v in rain if v == 0.0)
    assert 0.6 < dry / len(rain) < 0.97  # most hours are dry, but it does rain
    assert max(rain) >= 15.0  # some heavy showers


def test_rain_falls_mostly_in_the_afternoon_and_evening(history: list[Observation]) -> None:
    def local_hour(row: Observation) -> int:
        return (row.observed_at + LOCAL - HOUR / 2).hour

    rain = [r for r in history if r.variable == "rain_mm"]
    afternoon = sum(r.value for r in rain if 13 <= local_hour(r) <= 20)
    night = sum(r.value for r in rain if 0 <= local_hour(r) <= 7)
    assert afternoon > 2 * night


def test_daily_rain_is_plausible_for_the_rainy_season(history: list[Observation]) -> None:
    total = sum(r.value for r in history if r.variable == "rain_mm")
    assert 3.0 < total / 60 < 40.0  # mm per day


def test_tide_stays_within_about_a_metre(history: list[Observation]) -> None:
    adapter = MockAdapter(clock=clock_at(NOW))
    tides = [r.value for r in adapter.fetch(TAMBON_1, NOW - HOUR) if r.variable == "tide_m"]
    assert all(-1.3 <= t <= 1.3 for t in tides)


def test_tide_percentile_rises_with_the_tide_level() -> None:
    rows: list[Observation] = []
    for day in range(0, 30, 2):
        moment = NOW + timedelta(days=day)
        rows += MockAdapter(clock=clock_at(moment)).fetch(TAMBON_1, moment - HOUR)
    tide = {r.valid_for: r.value for r in rows if r.variable == "tide_m"}
    pctile = {r.valid_for: r.value for r in rows if r.variable == "tide_pctile"}
    pairs = sorted((tide[k], pctile[k]) for k in tide)
    assert all(0.0 <= p <= 1.0 for _, p in pairs)
    assert all(a[1] <= b[1] for a, b in itertools.pairwise(pairs))
    assert pairs[0][1] < 0.2 and pairs[-1][1] > 0.8


def test_canal_level_is_positive_and_rises_after_rain(history: list[Observation]) -> None:
    canal = {r.observed_at: r.value for r in history if r.variable == "canal_level_m"}
    rain = {r.observed_at: r.value for r in history if r.variable == "rain_mm"}
    assert min(canal.values()) >= 0.0
    assert max(canal.values()) < 3.0
    wettest = max(rain, key=lambda k: rain[k])
    dry_hours = [k for k, v in rain.items() if v == 0.0 and k - 3 * HOUR in rain]
    calm = [
        canal[k] for k in dry_hours if all(rain.get(k - HOUR * i, 1.0) == 0.0 for i in range(1, 7))
    ]
    assert canal[wettest] > sum(calm) / len(calm)


def test_normal_weather_is_mostly_low_risk() -> None:
    tiers = []
    for day in range(10):
        moment = NOW + timedelta(days=day, hours=6)
        result, _ = _score(MockAdapter(clock=clock_at(moment)), TAMBON_2, moment)
        tiers.append(result.tier)
    assert tiers.count("high") == 0
    assert tiers.count("low") >= 5


# --- rain bomb -----------------------------------------------------------------------------


@pytest.mark.parametrize("area", [TAMBON_1, TAMBON_2], ids=["990101", "990102"])
def test_rain_bomb_drives_both_sample_tambons_to_high(area: Area) -> None:
    adapter = MockAdapter("rain_bomb", clock=clock_at(NOW))
    result, built = _score(adapter, area, NOW)
    assert result.tier == "high"
    assert result.compound_flag is True
    assert result.components["missing_inputs"] == []
    assert built.is_simulated is True


def test_scenario_data_is_stored_under_its_own_source_name() -> None:
    # Drill data must never be mistaken for the normal simulation once the drill ends.
    adapter = MockAdapter("rain_bomb", clock=clock_at(NOW))
    assert adapter.name == "mock_rain_bomb"
    rows = adapter.fetch(TAMBON_1, NOW - HOUR)
    assert {r.source for r in rows} == {"mock_rain_bomb"}
    assert validate_observations(adapter, TAMBON_1, rows) == rows
    assert MockAdapter(clock=clock_at(NOW)).name == "mock"


def test_rain_bomb_shape_matches_the_scenario() -> None:
    adapter = MockAdapter("rain_bomb", clock=clock_at(NOW))
    _, built = _score(adapter, TAMBON_1, NOW)
    assert built.inputs.rain_mm is not None and built.inputs.rain_mm >= 330
    assert built.inputs.rain_intensity_mm_hr is not None
    assert built.inputs.rain_intensity_mm_hr >= 80
    assert built.inputs.tide_max_next6h_m == pytest.approx(1.9, abs=0.05)
    assert built.inputs.tide_pctile is not None and built.inputs.tide_pctile >= 0.9
    assert built.inputs.canal_level_m is not None and built.inputs.canal_level_m >= 1.8


def test_the_rain_bomb_is_anchored_at_start_and_passes() -> None:
    moments = iter([NOW, NOW + 18 * HOUR])
    adapter = MockAdapter("rain_bomb", clock=lambda: next(moments))
    later = NOW + 18 * HOUR
    result, built = _score(adapter, TAMBON_2, later)
    assert result.tier != "high"
    assert built.inputs.tide_max_next6h_m is not None and built.inputs.tide_max_next6h_m < 1.3
