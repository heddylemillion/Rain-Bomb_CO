import pytest
from engine_builders import make_config

from app.services.risk_engine.compound import evaluate_compound
from app.services.risk_engine.config import load_config

CONFIG = load_config().compound


def test_tide_at_80th_percentile_and_drainage_at_capacity_triggers() -> None:
    # Both thresholds are inclusive (>=).
    result = evaluate_compound(0.80, 1.0, CONFIG)
    assert result.evaluated is True
    assert result.triggered is True
    assert result.bonus == 15


def test_well_above_both_thresholds_triggers() -> None:
    assert evaluate_compound(0.97, 2.5, CONFIG).triggered is True


@pytest.mark.parametrize(
    ("tide_pctile", "drainage_ratio"),
    [(0.79, 1.0), (0.80, 0.99), (0.5, 3.0), (1.0, 0.2), (0.0, 0.0)],
)
def test_below_either_threshold_does_not_trigger(tide_pctile: float, drainage_ratio: float) -> None:
    result = evaluate_compound(tide_pctile, drainage_ratio, CONFIG)
    assert result.evaluated is True
    assert result.triggered is False
    assert result.bonus == 0


@pytest.mark.parametrize(
    ("tide_pctile", "drainage_ratio"), [(None, 2.0), (0.95, None), (None, None)]
)
def test_missing_data_means_the_rule_is_not_evaluated(
    tide_pctile: float | None, drainage_ratio: float | None
) -> None:
    result = evaluate_compound(tide_pctile, drainage_ratio, CONFIG)
    assert result.evaluated is False
    assert result.triggered is False
    assert result.bonus == 0


def test_the_unclipped_ratio_is_compared_so_thresholds_above_1_work() -> None:
    config = make_config(compound={"drainage_ratio_min": 1.5}).compound
    assert evaluate_compound(0.9, 1.4, config).triggered is False
    assert evaluate_compound(0.9, 1.6, config).triggered is True


def test_thresholds_and_bonus_come_from_the_config() -> None:
    config = make_config(compound={"tide_pctile_min": 0.9, "bonus": 7}).compound
    assert evaluate_compound(0.85, 1.2, config).triggered is False
    result = evaluate_compound(0.92, 1.2, config)
    assert result.triggered is True
    assert result.bonus == 7
