"""Inputs and outputs of the Risk Engine."""

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

Tier = Literal["low", "medium", "high"]

# Where a factor's value came from: a reading, the configured fallback (input missing or
# rejected), or a fixed parameter of the area.
FactorSource = Literal["observed", "fallback", "area"]


class AreaParameterError(ValueError):
    """An area parameter the engine needs is missing or out of range."""


class AreaParameters(Protocol):
    """What the engine reads from an area. The ORM model `app.models.Area` satisfies it."""

    @property
    def cn(self) -> float: ...

    @property
    def elevation_pctile(self) -> float: ...

    @property
    def drain_capacity_mm_hr(self) -> float: ...

    @property
    def bank_height_m(self) -> float: ...

    @property
    def exposure(self) -> float: ...


class RiskInputs(BaseModel):
    """Dynamic inputs for one area and one scoring run.

    Every field is required but may be None: a caller has to say explicitly that a value
    is missing, it cannot forget one. Missing, non-finite or out-of-range values are not
    errors; the engine scores with the configured fallback and lists them in
    components["missing_inputs"].
    """

    # strict: a bool or a numeric string is refused instead of becoming 1.0 / a number
    # (True as tide_pctile would be the top percentile). Integers are still accepted.
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    # Rain depth P (mm) over the event window, used by SCS-CN.
    rain_mm: float | None
    # Peak rain intensity (mm/hr), compared with the area's drainage capacity.
    rain_intensity_mm_hr: float | None
    # Highest predicted tide in the next 6 hours (m).
    tide_max_next6h_m: float | None
    # Percentile (0-1) of that tide among the station's records; used by the compound rule.
    tide_pctile: float | None
    # Current canal water level (m), compared with the bank height.
    canal_level_m: float | None


class RiskResult(BaseModel):
    """What `scorer.compute` returns."""

    model_config = ConfigDict(frozen=True)

    score: int
    tier: Tier
    # JSON-ready explanation of the score (stored in risk_score.components).
    components: dict[str, Any]
    compound_flag: bool
    engine_version: str
