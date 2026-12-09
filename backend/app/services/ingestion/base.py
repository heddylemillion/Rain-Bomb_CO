"""The Adapter interface every data source implements, and the checks on what it returns.

An adapter turns one external source (a weather API, a tide table, a sensor) into rows of
the `observation` table. The worker stores them and the Risk Engine reads them, so a new
source needs no change to the engine: only an adapter, a registry entry and its name in
INGEST_ADAPTERS. Sensors (future phase) will write `source="sensor:<device_id>"`; letting
many devices count without listing each one will need prefix matching ("sensor:*") in
validate_observations and in the scorer's source order.

Observation contract (docs/adr/004-ingestion.md):
- variable is one of KNOWN_VARIABLES; value is a finite number in that variable's unit.
- Observed rows: is_forecast=False, observed_at = when the value was measured (for hourly
  rain: the end of the hour), valid_for = None.
- Forecast rows: is_forecast=True, observed_at = the issue time of the forecast,
  valid_for = the time the value is predicted for.
- Every datetime carries a time zone. is_simulated is always set explicitly.
"""

import math
from abc import ABC, abstractmethod
from datetime import datetime

from app.models import Area, Observation

KNOWN_VARIABLES: frozenset[str] = frozenset(
    {
        "rain_mm",  # rain depth (mm) for the hour ending at the timestamp
        "tide_m",  # tide level (m above mean sea level)
        "tide_pctile",  # percentile (0-1) of that tide among a year of the station's tides
        "canal_level_m",  # canal water level (m)
    }
)


class AdapterError(RuntimeError):
    """A source failed or returned data that breaks the observation contract."""


class Adapter(ABC):
    """One data source. `name` is written to observation.source.

    Subclasses set `name` as a class attribute (the name INGEST_ADAPTERS uses); an instance
    may refine it, as the mock does for its scenarios.
    """

    name: str

    @abstractmethod
    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        """New observations for `area`.

        Returns observed values measured after `since` plus the source's current forecast.
        The rows are new, unsaved Observation objects; the worker validates and stores them.
        Raises AdapterError when the source cannot be read.
        """


class PendingAdapter(Adapter):
    """A source whose API is not confirmed yet (CLAUDE.md iron rule 7: never guess an API).

    Subclasses document what is still needed in their docstring. fetch always raises, and the
    registry refuses to enable them.
    """

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        raise NotImplementedError(
            f"adapter {self.name!r}: endpoint and response format not confirmed yet; "
            f"see the TODO in {type(self).__module__}"
        )


def _aware(stamp: object) -> bool:
    return isinstance(stamp, datetime) and stamp.utcoffset() is not None


def _problem(row: object, area: Area, source: str) -> str | None:
    if not isinstance(row, Observation):
        return f"expected an Observation, got {type(row).__name__}"
    if row.source != source:
        return f"source is {row.source!r}"
    if row.area_id != area.id:
        return f"area_id is {row.area_id}"
    if row.variable not in KNOWN_VARIABLES:
        return f"unknown variable {row.variable!r}"
    if isinstance(row.value, bool) or not isinstance(row.value, int | float):
        return f"value {row.value!r} is not a number"
    if not math.isfinite(row.value):
        return f"value {row.value!r} is not finite"
    if not _aware(row.observed_at):
        return "observed_at must carry a time zone"
    if not isinstance(row.is_simulated, bool):
        return "is_simulated must be set to true or false"
    if not isinstance(row.is_forecast, bool):
        return "is_forecast must be set to true or false"
    if row.is_forecast:
        if not _aware(row.valid_for):
            return "a forecast needs a valid_for with a time zone"
    elif row.valid_for is not None:
        return "an observed value must not have a valid_for"
    return None


def validate_observations(
    adapter: Adapter, area: Area, rows: list[Observation]
) -> list[Observation]:
    """Return `rows` unchanged, or raise AdapterError naming the first row that is wrong."""
    for index, row in enumerate(rows):
        problem = _problem(row, area, adapter.name)
        if problem is not None:
            variable = getattr(row, "variable", "?")
            raise AdapterError(
                f"adapter {adapter.name!r}, area {area.id}: row {index} ({variable}): {problem}"
            )
    return rows
