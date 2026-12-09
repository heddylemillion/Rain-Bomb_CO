"""Compound event: high tide while rain is already beyond the drains' capacity.

    if tide_pctile >= tide_pctile_min and drainage_ratio >= drainage_ratio_min:
        score += bonus

drainage_ratio is the unclipped rain_intensity / drain_capacity. At the shipped threshold
of 1.0 this gives exactly the same result as the clipped factor, and it stays correct if
the threshold is ever set above 1. The rule is evaluated only on real readings: if either
value is missing (or was rejected), it is not evaluated and never adds a bonus.
"""

from dataclasses import dataclass

from app.services.risk_engine.config import Compound


@dataclass(frozen=True)
class CompoundResult:
    evaluated: bool
    triggered: bool
    bonus: int


def evaluate_compound(
    tide_pctile: float | None, drainage_ratio: float | None, config: Compound
) -> CompoundResult:
    if tide_pctile is None or drainage_ratio is None:
        return CompoundResult(evaluated=False, triggered=False, bonus=0)
    triggered = (
        tide_pctile >= config.tide_pctile_min and drainage_ratio >= config.drainage_ratio_min
    )
    return CompoundResult(
        evaluated=True, triggered=triggered, bonus=config.bonus if triggered else 0
    )
