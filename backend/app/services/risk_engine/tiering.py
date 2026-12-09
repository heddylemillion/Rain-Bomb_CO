"""Score to tier: low < medium_min <= medium < high_min <= high."""

from app.services.risk_engine.config import Tiers
from app.services.risk_engine.types import Tier


def tier_for(score: int, config: Tiers) -> Tier:
    if score >= config.high_min:
        return "high"
    if score >= config.medium_min:
        return "medium"
    return "low"
