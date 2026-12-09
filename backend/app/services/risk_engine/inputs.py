"""Turn stored observations into the engine's inputs, and record where each came from.

Windows (config/risk_weights.yaml, section `inputs`), relative to `now`:

    rain_mm              = sum of observed hourly rain in (now - rain_past_hours, now]
                         + sum of forecast hourly rain in (now, now + rain_forecast_hours]
    rain_intensity_mm_hr = the wettest hour in (now - intensity_past_hours, now]
                           and (now, now + intensity_forecast_hours]
    tide_max_next6h_m    = highest forecast tide_m in (now, now + tide_forecast_hours]
    tide_pctile          = the tide_pctile forecast for that same hour
    canal_level_m        = the latest observed canal level

A series is used only while fresh: its newest reading (for a forecast, its issue time) is at
most `stale_after` old. Rain needs both a fresh observed series and a fresh forecast. Only the
latest issue of a forecast is used. When several sources provide a variable, the first fresh
one in `source_order` wins; sources outside that order are ignored. Anything unavailable
becomes None, so the engine falls back and lists it in missing_inputs (never silent).

Status of an unavailable input: "stale" if its source has ever delivered that variable
(however long ago: `last_seen`), "no_data" only if it never has.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from app.services.risk_engine.config import InputWindows
from app.services.risk_engine.types import RiskInputs

Status = Literal["ok", "stale", "no_data"]


class ObservationRecord(Protocol):
    """What is read from a stored observation. The ORM model `Observation` satisfies it."""

    @property
    def id(self) -> int: ...

    @property
    def source(self) -> str: ...

    @property
    def variable(self) -> str: ...

    @property
    def value(self) -> float: ...

    @property
    def observed_at(self) -> datetime: ...

    @property
    def is_forecast(self) -> bool: ...

    @property
    def valid_for(self) -> datetime | None: ...

    @property
    def is_simulated(self) -> bool: ...


@dataclass(frozen=True)
class BuiltInputs:
    inputs: RiskInputs
    # Per input: status (ok / stale / no_data), source, timestamps, is_simulated. JSON-ready;
    # stored as components["input_sources"].
    provenance: dict[str, Any]
    # Ids of every observation that went into an input, sorted (basis of data_version).
    observation_ids: list[int]
    # True if any observation used is simulated.
    is_simulated: bool


@dataclass(frozen=True)
class _Series:
    """The rows chosen for one variable, or why none could be chosen."""

    status: Status
    source: str | None = None
    # Observed: newest reading. Forecast: the issue time.
    stamp: datetime | None = None
    rows: tuple[ObservationRecord, ...] = ()


class _Selector:
    def __init__(
        self,
        observations: Iterable[ObservationRecord],
        now: datetime,
        stale_after: timedelta,
        source_order: Sequence[str],
        last_seen: Mapping[tuple[str, str, bool], datetime],
    ) -> None:
        self.now = now
        self.last_seen = last_seen
        self.stale_after = stale_after
        self.source_order = tuple(source_order)
        wanted = set(self.source_order)
        # Compared as instants: equal-time checks (forecast issue) must not depend on the
        # time zone the rows were loaded in.
        self.rows = [
            r for r in observations if r.source in wanted and r.observed_at.astimezone(UTC) <= now
        ]

    def _fresh(self, stamp: datetime) -> bool:
        return self.now - stamp <= self.stale_after

    def _seen_before(self, source: str, variable: str, forecast: bool) -> _Series | None:
        """A source with no rows loaded that did deliver this variable at some point."""
        stamp = self.last_seen.get((source, variable, forecast))
        if stamp is None or self._fresh(stamp):
            return None
        return _Series("stale", source, stamp.astimezone(UTC))

    def observed(self, variable: str) -> _Series:
        """All observed rows of the first source whose newest reading is fresh."""
        stale: _Series | None = None
        for source in self.source_order:
            rows = [
                r
                for r in self.rows
                if r.source == source and r.variable == variable and not r.is_forecast
            ]
            if not rows:
                if stale is None:
                    stale = self._seen_before(source, variable, forecast=False)
                continue
            newest = max(r.observed_at for r in rows)
            if self._fresh(newest):
                return _Series("ok", source, newest, tuple(rows))
            if stale is None:
                stale = _Series("stale", source, newest)
        return stale if stale is not None else _Series("no_data")

    def forecast(self, variable: str) -> _Series:
        """Rows of the latest issue of the first source whose latest issue is fresh."""
        stale: _Series | None = None
        for source in self.source_order:
            rows = [
                r
                for r in self.rows
                if r.source == source
                and r.variable == variable
                and r.is_forecast
                and r.valid_for is not None
            ]
            if not rows:
                if stale is None:
                    stale = self._seen_before(source, variable, forecast=True)
                continue
            issued = max(r.observed_at for r in rows)
            if self._fresh(issued):
                latest = tuple(r for r in rows if r.observed_at == issued)
                return _Series("ok", source, issued, latest)
            if stale is None:
                stale = _Series("stale", source, issued)
        return stale if stale is not None else _Series("no_data")


def _iso(stamp: datetime | None) -> str | None:
    return None if stamp is None else stamp.isoformat()


def _combined(*statuses: Status) -> Status:
    if all(s == "ok" for s in statuses):
        return "ok"
    return "stale" if "stale" in statuses else "no_data"


def build_inputs(
    observations: Iterable[ObservationRecord],
    *,
    now: datetime,
    windows: InputWindows,
    stale_after: timedelta,
    source_order: Sequence[str],
    last_seen: Mapping[tuple[str, str, bool], datetime] | None = None,
) -> BuiltInputs:
    """`last_seen` maps (source, variable, is_forecast) to the newest observed_at (for a
    forecast: issue time) ever stored, also for rows too old to be passed in."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone")
    now = now.astimezone(UTC)
    pick = _Selector(observations, now, stale_after, source_order, last_seen or {})
    used: list[ObservationRecord] = []
    provenance: dict[str, Any] = {}

    def past(series: _Series, hours: int) -> list[ObservationRecord]:
        start = now - timedelta(hours=hours)
        return [r for r in series.rows if start < r.observed_at <= now]

    def ahead(series: _Series, hours: int) -> list[ObservationRecord]:
        end = now + timedelta(hours=hours)
        return [r for r in series.rows if r.valid_for is not None and now < r.valid_for <= end]

    # --- rain: depth and intensity ---------------------------------------------------------
    rain_obs = pick.observed("rain_mm")
    rain_fc = pick.forecast("rain_mm")
    rain_status = _combined(rain_obs.status, rain_fc.status)
    rain_mm: float | None = None
    intensity: float | None = None
    observed_rows = past(rain_obs, windows.rain_past_hours)
    forecast_rows = ahead(rain_fc, windows.rain_forecast_hours)
    if rain_status == "ok":
        rain_mm = sum(r.value for r in observed_rows) + sum(r.value for r in forecast_rows)
        peak_rows = past(rain_obs, windows.intensity_past_hours) + ahead(
            rain_fc, windows.intensity_forecast_hours
        )
        if peak_rows:
            intensity = max(r.value for r in peak_rows)
        used += observed_rows + forecast_rows + peak_rows
    rain_rows_used = observed_rows + forecast_rows if rain_status == "ok" else []
    rain_provenance = {
        "status": rain_status,
        "is_simulated": any(r.is_simulated for r in rain_rows_used),
        "observed": {
            "status": rain_obs.status,
            "source": rain_obs.source,
            "latest": _iso(rain_obs.stamp),
            "hours": len(observed_rows),
            "expected_hours": windows.rain_past_hours,
        },
        "forecast": {
            "status": rain_fc.status,
            "source": rain_fc.source,
            "issued_at": _iso(rain_fc.stamp),
            "hours": len(forecast_rows),
            "expected_hours": windows.rain_forecast_hours,
        },
    }
    provenance["rain_mm"] = rain_provenance
    provenance["rain_intensity_mm_hr"] = {
        **rain_provenance,
        "status": rain_status if intensity is not None or rain_status != "ok" else "no_data",
    }

    # --- tide: maximum ahead and its percentile ---------------------------------------------
    tide_fc = pick.forecast("tide_m")
    tide_rows = ahead(tide_fc, windows.tide_forecast_hours)
    tide_max: float | None = None
    tide_pctile: float | None = None
    tide_status: Status = tide_fc.status if tide_fc.status != "ok" or tide_rows else "no_data"
    peak = None
    if tide_status == "ok":
        peak = min(tide_rows, key=lambda r: (-r.value, r.valid_for))
        tide_max = peak.value
        used.append(peak)
    provenance["tide_max_next6h_m"] = {
        "status": tide_status,
        "source": tide_fc.source,
        "issued_at": _iso(tide_fc.stamp),
        "valid_for": _iso(peak.valid_for if peak is not None else None),
        "is_simulated": peak.is_simulated if peak is not None else False,
    }
    pctile_row = None
    if peak is not None:
        pctile_row = next(
            (
                r
                for r in pick.rows
                if r.source == peak.source
                and r.variable == "tide_pctile"
                and r.is_forecast
                and r.observed_at == peak.observed_at
                and r.valid_for == peak.valid_for
            ),
            None,
        )
    if pctile_row is not None:
        tide_pctile = pctile_row.value
        used.append(pctile_row)
    pctile_status: Status = (
        "ok" if pctile_row is not None else ("no_data" if tide_status == "ok" else tide_status)
    )
    provenance["tide_pctile"] = {
        "status": pctile_status,
        "source": pctile_row.source if pctile_row is not None else tide_fc.source,
        "issued_at": _iso(pctile_row.observed_at if pctile_row is not None else tide_fc.stamp),
        "valid_for": _iso(pctile_row.valid_for if pctile_row is not None else None),
        "is_simulated": pctile_row.is_simulated if pctile_row is not None else False,
    }

    # --- canal: latest reading --------------------------------------------------------------
    canal = pick.observed("canal_level_m")
    canal_row = None
    if canal.status == "ok":
        canal_row = max(canal.rows, key=lambda r: r.observed_at)
        used.append(canal_row)
    provenance["canal_level_m"] = {
        "status": canal.status,
        "source": canal.source,
        "observed_at": _iso(canal.stamp),
        "is_simulated": canal_row.is_simulated if canal_row is not None else False,
    }

    unique = {r.id: r for r in used}
    return BuiltInputs(
        inputs=RiskInputs(
            rain_mm=rain_mm,
            rain_intensity_mm_hr=intensity,
            tide_max_next6h_m=tide_max,
            tide_pctile=tide_pctile,
            canal_level_m=canal_row.value if canal_row is not None else None,
        ),
        provenance=provenance,
        observation_ids=sorted(unique),
        is_simulated=any(r.is_simulated for r in unique.values()),
    )
