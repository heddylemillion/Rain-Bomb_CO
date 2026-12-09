"""Simulated data source: realistic rain, tide and canal levels for any area.

Every row it produces has is_simulated=True (CLAUDE.md iron rule 2). Values are
deterministic for a given (seed, area, hour): fetching the same hour twice gives the same
value, and its forecasts are "perfect" (they equal what is later observed).

Models (all invented for development; not calibrated to any real place):
- Rain: rainy-season convective showers. The chance of rain in an hour peaks around
  17:00 local time (UTC+7); amounts are exponential (mean 4 mm) with occasional
  20-45 mm downpours.
- Tide: Gulf of Thailand style, mostly diurnal. Three harmonic constituents (K1, O1, M2)
  with per-area phases, within about +-1 m of mean sea level. tide_pctile is the share of
  the model's hourly tides over one year (2026) at or below the value.
- Canal: base level, plus a decaying response to the past 12 hours of rain, plus 0.3 x the
  tide (backwater).

Scenario "rain_bomb" (stored under source "mock_rain_bomb", so a later normal run ignores
it): anchored at the hour the adapter was created (S), that is, when the worker process
started. Every new process starts a new bomb: repeating `--once --scenario rain_bomb` or
restarting the drilling worker re-anchors it, and a re-anchor in the same hour as stored
drill rows keeps the stored values until the next hour. Rain of
40/70/90/80/50/20 mm in the hours ending S-2h .. S+3h, a tide surge peaking at 1.9 m at
S+3h, and the canal following the rain. It fades over the following hours.
"""

import bisect
import math
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Literal

from app.models import Area, Observation
from app.services.ingestion.base import Adapter

Scenario = Literal["normal", "rain_bomb"]
SCENARIOS: tuple[Scenario, ...] = ("normal", "rain_bomb")

HOUR = timedelta(hours=1)
LOOKBACK = timedelta(hours=48)
RAIN_FORECAST_HOURS = 6
TIDE_FORECAST_HOURS = 12
_LOCAL_OFFSET = timedelta(hours=7)
_TIDE_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)

# Rain: probability of a wet hour = base + peak * bell(local hour, centre, width).
_RAIN_BASE_P = 0.05
_RAIN_PEAK_P = 0.30
_RAIN_PEAK_HOUR = 17.0
_RAIN_PEAK_WIDTH = 2.5
_RAIN_MEAN_MM = 4.0
_RAIN_SHOWER_CAP_MM = 60.0
_DOWNPOUR_P = 0.06
_DOWNPOUR_MM = (20.0, 45.0)

# Tide constituents: (period in hours, amplitude in metres).
_CONSTITUENTS = ((23.934, 0.45), (25.819, 0.35), (12.421, 0.20))

# Canal response.
_CANAL_BASE_M = 0.5
_CANAL_TIDE_GAIN = 0.3
_CANAL_RAIN_GAIN_M_PER_MM = 0.012
_CANAL_RAIN_DECAY = 0.75
_CANAL_MEMORY_HOURS = 12

# Rain bomb, relative to its anchor hour S: rain for the hour ending S + k hours.
_BOMB_RAIN_MM = {-2: 40.0, -1: 70.0, 0: 90.0, 1: 80.0, 2: 50.0, 3: 20.0}
_BOMB_TIDE_PEAK_M = 1.9
_BOMB_TIDE_PEAK_AFTER = timedelta(hours=3)
_BOMB_TIDE_WIDTH_HOURS = 4.0


def _floor_hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


def _require_aware(moment: datetime) -> datetime:
    if moment.utcoffset() is None:
        raise ValueError("the mock adapter's clock must return a time with a time zone")
    return moment.astimezone(UTC)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@lru_cache(maxsize=64)
def _tide_phases(seed: int, area_id: int) -> tuple[float, ...]:
    rng = random.Random(f"{seed}:{area_id}:tide")
    return tuple(rng.uniform(0.0, 2 * math.pi) for _ in _CONSTITUENTS)


def _tide_model(phases: tuple[float, ...], moment: datetime) -> float:
    hours = (moment - _TIDE_EPOCH) / HOUR
    return sum(
        amplitude * math.cos(2 * math.pi * hours / period + phase)
        for (period, amplitude), phase in zip(_CONSTITUENTS, phases, strict=True)
    )


@lru_cache(maxsize=64)
def _tide_climatology(seed: int, area_id: int) -> tuple[float, ...]:
    """The model's hourly tides over the year 2026, sorted."""
    phases = _tide_phases(seed, area_id)
    return tuple(sorted(_tide_model(phases, _TIDE_EPOCH + HOUR * k) for k in range(365 * 24)))


class MockAdapter(Adapter):
    name = "mock"

    def __init__(
        self,
        scenario: Scenario = "normal",
        *,
        clock: Callable[[], datetime] = _utc_now,
        seed: int = 0,
    ) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown mock scenario {scenario!r}; use one of {SCENARIOS}")
        self.scenario = scenario
        # Scenario data gets its own source name ("mock_rain_bomb"): once the drill ends, a
        # normal run ignores it, and every score shows which simulation it came from.
        self.name = self.source_name(scenario)
        self.clock = clock
        self.seed = seed
        # The rain bomb is happening "now": anchored at the hour the adapter starts.
        self.bomb_anchor = _floor_hour(_require_aware(clock())) if scenario == "rain_bomb" else None

    @classmethod
    def source_name(cls, scenario: Scenario) -> str:
        """observation.source for a scenario: "mock", or "mock_<scenario>" for a drill."""
        return cls.name if scenario == "normal" else f"{cls.name}_{scenario}"

    # --- the models, for the hour ending at `hour` ----------------------------------------

    def _rain_mm(self, area_id: int, hour: datetime) -> float:
        rng = random.Random(f"{self.seed}:{area_id}:rain:{int(hour.timestamp())}")
        middle = hour - HOUR / 2 + _LOCAL_OFFSET
        local = middle.hour + middle.minute / 60
        distance = min(abs(local - _RAIN_PEAK_HOUR), 24 - abs(local - _RAIN_PEAK_HOUR))
        chance = _RAIN_BASE_P + _RAIN_PEAK_P * math.exp(-0.5 * (distance / _RAIN_PEAK_WIDTH) ** 2)
        amount = 0.0
        if rng.random() < chance:
            if rng.random() < _DOWNPOUR_P:
                amount = rng.uniform(*_DOWNPOUR_MM)
            else:
                amount = min(rng.expovariate(1 / _RAIN_MEAN_MM), _RAIN_SHOWER_CAP_MM)
        if self.bomb_anchor is not None:
            offset = round((hour - self.bomb_anchor) / HOUR)
            amount = max(amount, _BOMB_RAIN_MM.get(offset, 0.0))
        return round(amount, 1)

    def _tide_m(self, area_id: int, moment: datetime) -> float:
        level = _tide_model(_tide_phases(self.seed, area_id), moment)
        if self.bomb_anchor is not None:
            hours = (moment - (self.bomb_anchor + _BOMB_TIDE_PEAK_AFTER)) / HOUR
            surge = _BOMB_TIDE_PEAK_M * math.exp(-((hours / _BOMB_TIDE_WIDTH_HOURS) ** 2))
            level = max(level, surge)
        return level

    def _tide_pctile(self, area_id: int, level: float) -> float:
        year = _tide_climatology(self.seed, area_id)
        return bisect.bisect_right(year, level) / len(year)

    def _canal_m(self, area_id: int, hour: datetime) -> float:
        rain_memory = sum(
            self._rain_mm(area_id, hour - HOUR * lag) * _CANAL_RAIN_DECAY**lag
            for lag in range(_CANAL_MEMORY_HOURS)
        )
        level = (
            _CANAL_BASE_M
            + _CANAL_RAIN_GAIN_M_PER_MM * rain_memory
            + _CANAL_TIDE_GAIN * self._tide_m(area_id, hour)
        )
        return max(0.0, level)

    # --- Adapter -----------------------------------------------------------------------------

    def _row(
        self,
        area: Area,
        variable: str,
        value: float,
        observed_at: datetime,
        valid_for: datetime | None = None,
    ) -> Observation:
        return Observation(
            area_id=area.id,
            source=self.name,
            variable=variable,
            value=value,
            observed_at=observed_at,
            is_forecast=valid_for is not None,
            valid_for=valid_for,
            is_simulated=True,
        )

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        now = _require_aware(self.clock())
        since = _require_aware(since)
        latest = _floor_hour(now)
        rows: list[Observation] = []

        # Observed: every hour-end after `since` (at most 48 hours back) up to now.
        hour = _floor_hour(max(since, now - LOOKBACK)) + HOUR
        while hour <= latest:
            rows.append(self._row(area, "rain_mm", self._rain_mm(area.id, hour), hour))
            rows.append(
                self._row(area, "canal_level_m", round(self._canal_m(area.id, hour), 3), hour)
            )
            hour += HOUR

        # Forecast, issued on the hour.
        issue = latest
        for k in range(1, RAIN_FORECAST_HOURS + 1):
            target = issue + HOUR * k
            rows.append(self._row(area, "rain_mm", self._rain_mm(area.id, target), issue, target))
        for k in range(1, TIDE_FORECAST_HOURS + 1):
            target = issue + HOUR * k
            level = self._tide_m(area.id, target)
            rows.append(self._row(area, "tide_m", round(level, 3), issue, target))
            pctile = round(self._tide_pctile(area.id, level), 4)
            rows.append(self._row(area, "tide_pctile", pctile, issue, target))
        return rows
