"""Turn raw inputs and area parameters into the five normalized factors (0-1).

    runoff   = Q / runoff_norm_mm
    drainage = rain_intensity_mm_hr / drain_capacity_mm_hr
    tide     = tide_max_next6h_m / tide_max_ref_m
    canal    = canal_level_m / bank_height_m
    lowland  = 1 - elevation_pctile

Each factor is clipped to 0-1. An input that is missing or unusable is never silent: the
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
    return AreaValues(
        cn=_area_value(area, "cn", lambda v: 0 < v <= 100, "above 0 and at most 100"),
        elevation_pctile=_area_value(
            area, "elevation_pctile", lambda v: 0 <= v <= 1, "between 0 and 1"
        ),
        drain_capacity_mm_hr=_area_value(area, "drain_capacity_mm_hr", lambda v: v > 0, "above 0"),
        bank_height_m=_area_value(area, "bank_height_m", lambda v: v > 0, "above 0"),
        exposure=_area_value(area, "exposure", lambda v: 0 <= v <= 1, "between 0 and 1"),
    )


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


def _screen(inputs: RiskInputs) -> tuple[dict[str, float | None], list[str], list[dict[str, str]]]:
    usable: dict[str, float | None] = {}
    missing: list[str] = []
    rejected: list[dict[str, str]] = []
    for name in INPUT_NAMES:
        value: float | None = getattr(inputs, name)
        if value is not None:
            reason = _rejection_reason(name, value)
            if reason is not None:
                rejected.append({"input": name, "value": str(value), "reason": reason})
                value = None
        if value is None:
            missing.append(name)
        usable[name] = value
    return usable, missing, rejected


def _ratio_factor(ratio: float | None, fallback: float) -> Factor:
    if ratio is None:
        return Factor(value=fallback, source="fallback")
    return Factor(value=clip01(ratio), source="observed")


def build_features(area: AreaValues, inputs: RiskInputs, config: RiskConfig) -> Features:
    """Normalized factors plus everything needed to explain them."""
    usable, missing, rejected = _screen(inputs)
    norm = config.normalization
    fallbacks = config.fallbacks

    retention = retention_mm(area.cn)
    abstraction = initial_abstraction_mm(retention, config.scs_cn.initial_abstraction_ratio)

    rain = usable["rain_mm"]
    runoff = (
        None if rain is None else runoff_mm(rain, area.cn, config.scs_cn.initial_abstraction_ratio)
    )
    runoff_ratio = None if runoff is None else runoff / norm.runoff_norm_mm

    intensity = usable["rain_intensity_mm_hr"]
    drainage_ratio = None if intensity is None else intensity / area.drain_capacity_mm_hr

    tide = usable["tide_max_next6h_m"]
    tide_ratio = None if tide is None else tide / norm.tide_max_ref_m

    canal = usable["canal_level_m"]
    canal_ratio = None if canal is None else canal / area.bank_height_m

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
        inputs=usable,
        derived=derived,
        factors=factors,
        tide_pctile=usable["tide_pctile"],
        missing_inputs=missing,
        rejected_inputs=rejected,
    )
