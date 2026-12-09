import pytest
from engine_builders import make_config

from app.services.risk_engine.config import load_config
from app.services.risk_engine.features import Factor
from app.services.risk_engine.rules import base_score, contributions, exposure_multiplier, hazard

CONFIG = load_config()


def _factors(**values: float) -> dict[str, Factor]:
    names = ("runoff", "drainage", "tide", "canal", "lowland")
    return {name: Factor(value=values.get(name, 0.0), source="observed") for name in names}


def test_hazard_is_the_weighted_sum_from_claude_md() -> None:
    factors = _factors(runoff=1.0, drainage=0.5, tide=0.25, canal=0.8, lowland=0.6)
    expected = 0.30 * 1.0 + 0.25 * 0.5 + 0.20 * 0.25 + 0.15 * 0.8 + 0.10 * 0.6
    assert hazard(factors, CONFIG.weights) == pytest.approx(expected)


def test_hazard_spans_0_to_1() -> None:
    assert hazard(_factors(), CONFIG.weights) == 0.0
    all_max = _factors(runoff=1, drainage=1, tide=1, canal=1, lowland=1)
    assert hazard(all_max, CONFIG.weights) == pytest.approx(1.0)


def test_each_weight_applies_to_its_own_factor() -> None:
    for name, weight in CONFIG.weights.model_dump().items():
        assert hazard(_factors(**{name: 1.0}), CONFIG.weights) == pytest.approx(weight)


def test_weights_come_from_the_config() -> None:
    config = make_config(
        weights={"runoff": 0.0, "drainage": 0.0, "tide": 0.0, "canal": 0.0, "lowland": 1.0}
    )
    assert hazard(_factors(runoff=1.0, lowland=0.4), config.weights) == pytest.approx(0.4)


def test_contributions_are_weight_times_factor_and_add_up_to_hazard() -> None:
    factors = _factors(runoff=0.9, drainage=0.4, tide=0.7, canal=0.2, lowland=0.85)
    parts = contributions(factors, CONFIG.weights)
    assert parts["runoff"] == pytest.approx(0.30 * 0.9)
    assert parts["lowland"] == pytest.approx(0.10 * 0.85)
    assert sum(parts.values()) == pytest.approx(hazard(factors, CONFIG.weights))


@pytest.mark.parametrize(
    ("exposure", "expected"), [(0.0, 0.7), (0.5, 0.85), (0.8, 0.94), (1.0, 1.0)]
)
def test_exposure_multiplier_runs_from_0_7_to_1(exposure: float, expected: float) -> None:
    assert exposure_multiplier(exposure, CONFIG.exposure) == pytest.approx(expected)


def test_exposure_multiplier_comes_from_the_config() -> None:
    config = make_config(exposure={"base": 0.5, "gain": 0.5})
    assert exposure_multiplier(0.2, config.exposure) == pytest.approx(0.6)


def test_base_score_is_100_times_hazard_times_multiplier_rounded() -> None:
    assert base_score(0.5, 0.94) == 47
    assert base_score(0.9583333333333334, 0.94) == 90
    assert base_score(0.0, 0.7) == 0
    assert base_score(1.0, 1.0) == 100


def test_base_score_uses_python_round_half_to_even() -> None:
    # CLAUDE.md writes round(...); Python rounds exact halves to the even integer.
    assert base_score(0.125, 1.0) == 12
    assert base_score(0.375, 1.0) == 38


def test_float_noise_does_not_decide_an_exact_half() -> None:
    # 0.7 + 0.3 * 0.3 is 0.7899999999999999 in binary, so 100 * 0.5 * multiplier comes out
    # as 39.49999999999999 although the exact value is 39.5 (half-to-even: 40, medium).
    multiplier = exposure_multiplier(0.3, CONFIG.exposure)
    assert 100 * 0.5 * multiplier < 39.5
    assert base_score(0.5, multiplier) == 40


def test_base_score_is_an_int() -> None:
    assert isinstance(base_score(0.33, 0.85), int)
