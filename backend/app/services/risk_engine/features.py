"""Turn raw inputs and area parameters into the five normalized factors (0-1).

    runoff   = Q / runoff_norm_mm
    drainage = rain_intensity_mm_hr / drain_capacity_mm_hr
    tide     = tide_max_next6h_m / tide_max_ref_m
    canal    = canal_level_m / bank_height_m
    lowland  = 1 - elevation_pctile

Each factor is clipped to 0-1. A tide or canal level below screening.min_level_ratio x its
reference, or a reading whose ratio overflows, counts as unusable.

An input that is missing or unusable is never silent: the
factor takes the configured fallback and the input is listed in `missing_inputs`
(and, if a value was given but refused, in `rejected_inputs` with the reason).
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

from app.services.risk_engine.config import RiskConfig
from app.services.risk_engine.scs_cn import initial_abstraction_mm, retention_mm, runoff_mm
from app.services.risk_engine.types import (
    AreaParameterError,
    AreaParameters,
    FactorSource,
    RiskInputs,
)

# In the order RiskInputs declares them; missing_inputs keeps this order.
INPUT_NAMES: tuple[str, ...] = (
    "rain_mm",
    "rain_intensity_mm_hr",
    "tide_max_next6h_m",
    "tide_pctile",
    "canal_level_m",
)

FACTOR_NAMES: tuple[str, ...] = ("runoff", "drainage", "tide", "canal", "lowland")


def clip01(value: float) -> float:
    """Clip to the closed interval 0-1."""
    return min(1.0, max(0.0, value))


@dataclass(frozen=True)
class AreaValues:
    """Area parameters after range checks (the same rules as the area table's CHECKs)."""

    cn: float
    elevation_pctile: float
    drain_capacity_mm_hr: float
    bank_height_m: float
    exposure: float


def _area_value(
    area: AreaParameters, name: str, valid: Callable[[float], bool], rule: str
) -> float:
    raw = getattr(area, name, None)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise AreaParameterError(f"area parameter {name} is missing or not a number: {raw!r}")
    value = float(raw)
    if not (math.isfinite(value) and valid(value)):
        raise AreaParameterError(f"area parameter {name} must be {rule}, got {raw!r}")
    return value


def check_area(area: AreaParameters) -> AreaValues:
    """Copy the parameters the engine needs, refusing any that are missing or out of range."""
    values = AreaValues(
        cn=_area_value(area, "cn", lambda v: 0 < v <= 100, "above 0 and at most 100"),
        elevation_pctile=_area_value(
            area, "elevation_pctile", lambda v: 0 <= v <= 1, "between 0 and 1"
        ),
        drain_capacity_mm_hr=_area_value(area, "drain_capacity_mm_hr", lambda v: v > 0, "above 0"),
        bank_height_m=_area_value(area, "bank_height_m", lambda v: v > 0, "above 0"),
        exposure=_area_value(area, "exposure", lambda v: 0 <= v <= 1, "between 0 and 1"),
    )
    retention_mm(values.cn)  # a cn so small that S overflows is refused here too
    return values


@dataclass(frozen=True)
class Factor:
    value: float
    source: FactorSource


@dataclass(frozen=True)
class Features:
    # Inputs as used: None where missing or rejected.
    inputs: dict[str, float | None]
    # Intermediate values, unclipped; None where the input behind them is missing.
    derived: dict[str, float | None]
    factors: dict[str, Factor]
    # Usable tide percentile, for the compound rule.
    tide_pctile: float | None
    missing_inputs: list[str]
    rejected_inputs: list[dict[str, str]]


def _rejection_reason(name: str, value: float) -> str | None:
    if not math.isfinite(value):
        return "not a finite number"
    if name in ("rain_mm", "rain_intensity_mm_hr") and value < 0:
        return "negative rain"
    if name == "tide_pctile" and not 0 <= value <= 1:
        return "percentile outside 0-1"
    return None


def _screen(inputs: RiskInputs) -> tuple[dict[str, float | None], list[dict[str, str]]]:
    """Readings that are usable on their own; the others become None and are recorded."""
    usable: dict[str, float | None] = {}
    rejected: list[dict[str, str]] = []
    for name in INPUT_NAMES:
        value: float | None = getattr(inputs, name)
        if value is not None:
            reason = _rejection_reason(name, value)
            if reason is not None:
                rejected.append({"input": name, "value": str(value), "reason": reason})
                value = None
        usable[name] = value
    return usable, rejected


class _Screened:
    """Usable readings plus the record of every reading refused so far."""

    def __init__(self, inputs: RiskInputs) -> None:
        self.usable, self.rejected = _screen(inputs)

    def ratio(self, name: str, reference: float, min_ratio: float | None = None) -> float | None:
        """reading / reference, or None (and a rejection) when the result is not usable."""
        value = self.usable[name]
        if value is None:
            return None
        ratio = value / reference
        if not math.isfinite(ratio):
            self._reject(name, "value too large: ratio is not a finite number")
            return None
        if min_ratio is not None and ratio < min_ratio:
            self._reject(
                name,
                f"level below {min_ratio:g} x its reference: treated as a missing-data code",
            )
            return None
        return ratio

    def _reject(self, name: str, reason: str) -> None:
        self.rejected.append({"input": name, "value": str(self.usable[name]), "reason": reason})
        self.usable[name] = None

    def missing(self) -> list[str]:
        return [name for name in INPUT_NAMES if self.usable[name] is None]

    def rejections(self) -> list[dict[str, str]]:
        return sorted(self.rejected, key=lambda item: INPUT_NAMES.index(item["input"]))


def _ratio_factor(ratio: float | None, fallback: float) -> Factor:
    if ratio is None:
        return Factor(value=fallback, source="fallback")
    return Factor(value=clip01(ratio), source="observed")


def build_features(area: AreaValues, inputs: RiskInputs, config: RiskConfig) -> Features:
    """Normalized factors plus everything needed to explain them."""
    screened = _Screened(inputs)
    norm = config.normalization
    fallbacks = config.fallbacks
    ia_ratio = config.scs_cn.initial_abstraction_ratio
    min_level = config.screening.min_level_ratio

    retention = retention_mm(area.cn)
    abstraction = initial_abstraction_mm(retention, ia_ratio)

    rain = screened.usable["rain_mm"]
    runoff = None if rain is None else runoff_mm(rain, area.cn, ia_ratio)
    runoff_ratio = None if runoff is None else runoff / norm.runoff_norm_mm

    drainage_ratio = screened.ratio("rain_intensity_mm_hr", area.drain_capacity_mm_hr)
    tide_ratio = screened.ratio("tide_max_next6h_m", norm.tide_max_ref_m, min_level)
    canal_ratio = screened.ratio("canal_level_m", area.bank_height_m, min_level)

    factors = {
        "runoff": _ratio_factor(runoff_ratio, fallbacks.runoff),
        "drainage": _ratio_factor(drainage_ratio, fallbacks.drainage),
        "tide": _ratio_factor(tide_ratio, fallbacks.tide),
        "canal": _ratio_factor(canal_ratio, fallbacks.canal),
        "lowland": Factor(value=clip01(1.0 - area.elevation_pctile), source="area"),
    }
    derived: dict[str, float | None] = {
        "retention_mm": retention,
        "initial_abstraction_mm": abstraction,
        "runoff_mm": runoff,
        "runoff_ratio": runoff_ratio,
        "drainage_ratio": drainage_ratio,
        "tide_ratio": tide_ratio,
        "canal_ratio": canal_ratio,
    }
    return Features(
        inputs=dict(screened.usable),
        derived=derived,
        factors=factors,
        tide_pctile=screened.usable["tide_pctile"],
        missing_inputs=screened.missing(),
        rejected_inputs=screened.rejections(),
    )
