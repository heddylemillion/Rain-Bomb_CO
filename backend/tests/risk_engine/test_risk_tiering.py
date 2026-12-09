import pytest
from engine_builders import make_config

from app.services.risk_engine.config import load_config
from app.services.risk_engine.tiering import tier_for

TIERS = load_config().tiers


@pytest.mark.parametrize(
    ("score", "tier"),
    [
        (0, "low"),
        (39, "low"),
        (40, "medium"),
        (69, "medium"),
        (70, "high"),
        (100, "high"),
    ],
)
def test_tier_boundaries_from_claude_md(score: int, tier: str) -> None:
    # 0-39 low | 40-69 medium | 70-100 high
    assert tier_for(score, TIERS) == tier


def test_every_score_from_0_to_100_has_exactly_the_expected_tier() -> None:
    tiers = [tier_for(score, TIERS) for score in range(101)]
    assert tiers == ["low"] * 40 + ["medium"] * 30 + ["high"] * 31


def test_thresholds_come_from_the_config() -> None:
    tiers = make_config(tiers={"medium_min": 30, "high_min": 60}).tiers
    assert tier_for(29, tiers) == "low"
    assert tier_for(30, tiers) == "medium"
    assert tier_for(59, tiers) == "medium"
    assert tier_for(60, tiers) == "high"
