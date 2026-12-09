"""Weighted hazard and the exposure-adjusted base score.

hazard = sum(weight_i * factor_i)          (weights add up to 1, factors are 0-1)
score  = round(100 * hazard * (base + gain * exposure))
"""

from collections.abc import Mapping

from app.services.risk_engine.config import Exposure, Weights
from app.services.risk_engine.features import FACTOR_NAMES, Factor


def contributions(factors: Mapping[str, Factor], weights: Weights) -> dict[str, float]:
    """weight * factor for every factor, in a fixed order."""
    weight_of = weights.model_dump()
    return {name: weight_of[name] * factors[name].value for name in FACTOR_NAMES}


def hazard(factors: Mapping[str, Factor], weights: Weights) -> float:
    """Weighted sum of the factors, 0-1."""
    return sum(contributions(factors, weights).values())


def exposure_multiplier(exposure: float, config: Exposure) -> float:
    """base + gain * exposure (0.7 to 1.0 with the shipped values)."""
    return config.base + config.gain * exposure


# Decimal places kept before rounding to an integer. Binary floating point turns some
# exact halves into 39.49999999999999; trimming that noise first lets round() see 39.5.
_NOISE_DIGITS = 9


def base_score(hazard_value: float, multiplier: float) -> int:
    """Score before the compound bonus. Python round(): exact halves go to the even integer."""
    return round(round(100 * hazard_value * multiplier, _NOISE_DIGITS))
