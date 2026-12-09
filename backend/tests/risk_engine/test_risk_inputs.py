import json
from datetime import UTC, datetime, timedelta

import pytest
from engine_builders import ObsFactory, ObsStub, make_config

from app.services.risk_engine.config import load_config
from app.services.risk_engine.inputs import build_inputs

CONFIG = load_config()
# Deliberately not on the hour: hourly stamps fall 7 minutes before `now`.
NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)
LAG = 7 / 60  # hours from the last hour-end to NOW
STALE = timedelta(minutes=60)


def _build(rows: list[ObsStub], *, order: tuple[str, ...] = ("mock",), config=CONFIG):  # type: ignore[no-untyped-def]
    return build_inputs(rows, now=NOW, windows=config.inputs, stale_after=STALE, source_order=order)


def full_set(f: ObsFactory) -> list[ObsStub]:
    """A complete, fresh set: 18 h observed rain, 6 h rain forecast, 12 h tide, canal."""
    rows = [f.observed("rain_mm", 2.0, LAG + k) for k in range(18)]
    rows += [f.forecast("rain_mm", 3.0, 1 - LAG + k) for k in range(6)]  # 11:00 .. 16:00
    for k in range(12):
        level = 0.5 + 0.1 * k if k < 6 else 1.8  # max inside 6 h is k=5 (1.0 m)
        rows.append(f.forecast("tide_m", level, 1 - LAG + k))
        rows.append(f.forecast("tide_pctile", 0.4 + 0.05 * k, 1 - LAG + k))
    rows.append(f.observed("canal_level_m", 0.7, LAG + 1))
    rows.append(f.observed("canal_level_m", 0.9, LAG))
    return rows


# --- a complete, fresh set ---------------------------------------------------------------


def test_complete_fresh_data_gives_every_input() -> None:
    result = _build(full_set(ObsFactory(NOW)))
    inputs = result.inputs
    assert inputs.rain_mm == pytest.approx(18 * 2.0 + 6 * 3.0)
    assert inputs.rain_intensity_mm_hr == pytest.approx(3.0)
    assert inputs.tide_max_next6h_m == pytest.approx(1.0)
    assert inputs.tide_pctile == pytest.approx(0.4 + 0.05 * 5)  # pctile of the same hour
    assert inputs.canal_level_m == pytest.approx(0.9)  # the latest reading


def test_intensity_is_the_max_hour_of_past_1h_and_next_3h() -> None:
    f = ObsFactory(NOW)
    rows = full_set(f)
    rows.append(f.observed("rain_mm", 9.0, LAG + 1))  # 09:00: outside the past 1 h
    rows.append(f.forecast("rain_mm", 7.0, 3 - LAG, issued_hours_ago=0.05))  # newer issue
    rows.append(f.forecast("rain_mm", 30.0, 4 - LAG, issued_hours_ago=0.05))  # 14:00: > 3 h
    assert _build(rows).inputs.rain_intensity_mm_hr == pytest.approx(7.0)


def test_only_the_latest_forecast_issue_is_used() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("rain_mm", 0.0, LAG + k) for k in range(18)]
    rows += [f.forecast("rain_mm", 50.0, 1 - LAG + k, issued_hours_ago=0.5) for k in range(6)]
    rows += [f.forecast("rain_mm", 1.0, 1 - LAG + k, issued_hours_ago=0.1) for k in range(6)]
    assert _build(rows).inputs.rain_mm == pytest.approx(6.0)


# --- window boundaries ---------------------------------------------------------------------


def test_window_edges_past_is_open_and_future_is_closed() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("rain_mm", 1.0, LAG + k) for k in range(18)]
    rows.append(f.observed("rain_mm", 100.0, 18))  # exactly now - 18 h: excluded
    rows.append(f.observed("rain_mm", 100.0, 30))  # long ago: excluded
    rows += [f.forecast("rain_mm", 1.0, 1 - LAG + k) for k in range(5)]
    rows.append(f.forecast("rain_mm", 1.0, 6))  # exactly now + 6 h: included
    rows.append(f.forecast("rain_mm", 100.0, 6 + 1 / 60))  # just after: excluded
    rows.append(f.forecast("rain_mm", 100.0, 0))  # valid exactly now: not in the future
    assert _build(rows).inputs.rain_mm == pytest.approx(18 + 6)


def test_window_lengths_come_from_the_config() -> None:
    config = make_config(inputs={"rain_past_hours": 3, "rain_forecast_hours": 2})
    f = ObsFactory(NOW)
    rows = [f.observed("rain_mm", 1.0, LAG + k) for k in range(18)]
    rows += [f.forecast("rain_mm", 1.0, 1 - LAG + k) for k in range(6)]
    assert _build(rows, config=config).inputs.rain_mm == pytest.approx(3 + 2)


def test_tide_maximum_looks_only_6_hours_ahead() -> None:
    f = ObsFactory(NOW)
    rows = [f.forecast("tide_m", 0.3, 1 - LAG + k) for k in range(6)]
    rows.append(f.forecast("tide_m", 2.5, 7))  # beyond 6 h
    assert _build(rows).inputs.tide_max_next6h_m == pytest.approx(0.3)


def test_forecasts_issued_after_now_are_ignored() -> None:
    f = ObsFactory(NOW)
    rows = [f.forecast("tide_m", 0.8, 2, issued_hours_ago=0.2)]
    rows.append(f.forecast("tide_m", 9.9, 2, issued_hours_ago=-0.5))
    assert _build(rows).inputs.tide_max_next6h_m == pytest.approx(0.8)


# --- freshness and missing data -----------------------------------------------------------


def test_stale_observed_rain_makes_both_rain_inputs_missing() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("rain_mm", 2.0, 61 / 60 + k) for k in range(18)]  # newest 61 min old
    rows += [f.forecast("rain_mm", 3.0, 1 - LAG + k) for k in range(6)]
    result = _build(rows)
    assert result.inputs.rain_mm is None
    assert result.inputs.rain_intensity_mm_hr is None
    assert result.provenance["rain_mm"]["status"] == "stale"


def test_reading_exactly_at_the_threshold_is_still_fresh() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("canal_level_m", 1.1, 1.0)]  # exactly 60 minutes old
    assert _build(rows).inputs.canal_level_m == pytest.approx(1.1)


def test_stale_or_absent_forecast_makes_rain_missing() -> None:
    f = ObsFactory(NOW)
    observed = [f.observed("rain_mm", 2.0, LAG + k) for k in range(18)]
    stale_forecast = [
        f.forecast("rain_mm", 3.0, 1 - LAG + k, issued_hours_ago=1.5) for k in range(6)
    ]
    assert _build(observed + stale_forecast).inputs.rain_mm is None
    no_forecast = _build(observed)
    assert no_forecast.inputs.rain_mm is None
    assert no_forecast.provenance["rain_mm"]["status"] == "no_data"


def test_missing_hours_in_a_fresh_series_count_as_zero_and_are_reported() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("rain_mm", 2.0, LAG + k) for k in range(0, 18, 2)]  # 9 of 18 hours
    rows += [f.forecast("rain_mm", 3.0, 1 - LAG + k) for k in range(6)]
    result = _build(rows)
    assert result.inputs.rain_mm == pytest.approx(9 * 2.0 + 18.0)
    observed = result.provenance["rain_mm"]["observed"]
    assert (observed["hours"], observed["expected_hours"]) == (9, 18)


def test_stale_tide_forecast_and_stale_canal_are_missing() -> None:
    f = ObsFactory(NOW)
    rows = [f.forecast("tide_m", 1.0, 2, issued_hours_ago=3)]
    rows.append(f.forecast("tide_pctile", 0.9, 2, issued_hours_ago=3))
    rows.append(f.observed("canal_level_m", 1.0, 2))
    result = _build(rows)
    assert result.inputs.tide_max_next6h_m is None
    assert result.inputs.tide_pctile is None
    assert result.inputs.canal_level_m is None
    assert result.provenance["tide_max_next6h_m"]["status"] == "stale"
    assert result.provenance["canal_level_m"]["status"] == "stale"


def test_tide_without_a_percentile_leaves_only_the_percentile_missing() -> None:
    f = ObsFactory(NOW)
    rows = [f.forecast("tide_m", 1.2, 2)]
    result = _build(rows)
    assert result.inputs.tide_max_next6h_m == pytest.approx(1.2)
    assert result.inputs.tide_pctile is None
    assert result.provenance["tide_pctile"]["status"] == "no_data"


def test_nothing_at_all_gives_every_input_missing() -> None:
    result = _build([])
    assert result.inputs.model_dump() == dict.fromkeys(result.inputs.model_dump())
    assert result.observation_ids == []
    assert result.is_simulated is False
    assert {p["status"] for p in result.provenance.values()} == {"no_data"}


# --- sources -------------------------------------------------------------------------------


def test_the_first_fresh_source_in_order_wins() -> None:
    f = ObsFactory(NOW)
    rows = [
        f.observed("canal_level_m", 1.5, LAG, source="sensor:1"),
        f.observed("canal_level_m", 0.5, LAG, source="mock"),
    ]
    assert _build(rows, order=("sensor:1", "mock")).inputs.canal_level_m == pytest.approx(1.5)
    assert _build(rows, order=("mock", "sensor:1")).inputs.canal_level_m == pytest.approx(0.5)


def test_a_stale_preferred_source_falls_back_to_the_next() -> None:
    f = ObsFactory(NOW)
    rows = [
        f.observed("canal_level_m", 1.5, 3, source="sensor:1"),
        f.observed("canal_level_m", 0.5, LAG, source="mock"),
    ]
    result = _build(rows, order=("sensor:1", "mock"))
    assert result.inputs.canal_level_m == pytest.approx(0.5)
    assert result.provenance["canal_level_m"]["source"] == "mock"


def test_sources_not_in_the_order_are_ignored() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("canal_level_m", 1.5, LAG, source="retired")]
    assert _build(rows).inputs.canal_level_m is None


# --- provenance ----------------------------------------------------------------------------


def test_only_the_rows_used_are_reported_and_drive_is_simulated() -> None:
    f = ObsFactory(NOW)
    used = f.observed("canal_level_m", 0.9, LAG, simulated=False)
    older = f.observed("canal_level_m", 0.7, LAG + 1, simulated=True)  # not the latest
    result = _build([used, older])
    assert result.observation_ids == [used.id]
    assert result.is_simulated is False
    assert result.provenance["canal_level_m"]["is_simulated"] is False

    simulated = f.observed("canal_level_m", 0.9, LAG / 2, simulated=True)
    assert _build([used, simulated]).is_simulated is True


def test_observation_ids_are_sorted_and_unique() -> None:
    result = _build(full_set(ObsFactory(NOW)))
    assert result.observation_ids == sorted(set(result.observation_ids))
    # 18 + 6 rain, tide max + its pctile, latest canal; unused tide hours are not listed.
    assert len(result.observation_ids) == 18 + 6 + 2 + 1


def test_provenance_covers_every_input_and_is_strict_json() -> None:
    result = _build(full_set(ObsFactory(NOW)))
    assert set(result.provenance) == {
        "rain_mm",
        "rain_intensity_mm_hr",
        "tide_max_next6h_m",
        "tide_pctile",
        "canal_level_m",
    }
    assert all(p["status"] == "ok" for p in result.provenance.values())
    tide = result.provenance["tide_max_next6h_m"]
    assert tide["source"] == "mock"
    assert tide["issued_at"] == (NOW - timedelta(hours=0.1)).isoformat()
    json.dumps(result.provenance, allow_nan=False)


def test_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        build_inputs(
            [],
            now=datetime(2026, 12, 9, 10, 7),
            windows=CONFIG.inputs,
            stale_after=STALE,
            source_order=("mock",),
        )


# --- a source that delivered before stays "stale", however long ago ------------------------


def _with_last_seen(rows: list[ObsStub], last_seen: dict[tuple[str, str, bool], datetime]):  # type: ignore[no-untyped-def]
    return build_inputs(
        rows,
        now=NOW,
        windows=CONFIG.inputs,
        stale_after=STALE,
        source_order=("mock",),
        last_seen=last_seen,
    )


def test_a_long_dead_source_is_stale_not_no_data() -> None:
    # Its rows are older than anything the worker loads, but it did deliver once.
    long_ago = NOW - timedelta(days=5)
    result = _with_last_seen(
        [],
        {
            ("mock", "rain_mm", False): long_ago,
            ("mock", "rain_mm", True): long_ago,
            ("mock", "tide_m", True): long_ago,
            ("mock", "canal_level_m", False): long_ago,
        },
    )
    statuses = {name: p["status"] for name, p in result.provenance.items()}
    assert statuses == dict.fromkeys(statuses, "stale")
    assert result.provenance["canal_level_m"]["observed_at"] == long_ago.isoformat()
    assert result.provenance["tide_max_next6h_m"]["issued_at"] == long_ago.isoformat()
    assert result.inputs.model_dump() == dict.fromkeys(result.inputs.model_dump())


def test_last_seen_does_not_override_fresh_rows_or_invent_data() -> None:
    f = ObsFactory(NOW)
    rows = [f.observed("canal_level_m", 0.9, LAG)]
    result = _with_last_seen(rows, {("mock", "canal_level_m", False): NOW - timedelta(days=5)})
    assert result.inputs.canal_level_m == pytest.approx(0.9)
    assert result.provenance["canal_level_m"]["status"] == "ok"
    never = _with_last_seen([], {("other", "canal_level_m", False): NOW - timedelta(days=5)})
    assert never.provenance["canal_level_m"]["status"] == "no_data"  # not a source in use
