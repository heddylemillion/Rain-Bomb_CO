import json
import math
from typing import Any

import pytest
from engine_builders import TAMBON_990101, TAMBON_990102, AreaStub, make_config, make_inputs

from app.models import Area
from app.services.risk_engine.config import get_config, load_config
from app.services.risk_engine.features import INPUT_NAMES
from app.services.risk_engine.scorer import compute
from app.services.risk_engine.types import AreaParameterError, RiskInputs, RiskResult

CONFIG = load_config()

RAIN_BOMB = make_inputs(
    rain_mm=250, rain_intensity_mm_hr=80, tide_max_next6h_m=1.9, tide_pctile=0.92, canal_level_m=1.6
)
ALL_MISSING = make_inputs(**dict.fromkeys(INPUT_NAMES))

COMPONENT_KEYS = {
    "engine_version",
    "inputs",
    "area",
    "derived",
    "factors",
    "hazard",
    "exposure_multiplier",
    "base_score",
    "compound",
    "score",
    "max_score",
    "capped",
    "tiers",
    "missing_inputs",
    "rejected_inputs",
}


# --- result shape (BUILD_PLAN Phase 2 "done when") ------------------------------------------


def test_compute_returns_score_tier_components_compound_flag_engine_version() -> None:
    result = compute(TAMBON_990101, RAIN_BOMB, config=CONFIG)
    assert isinstance(result, RiskResult)
    assert isinstance(result.score, int)
    assert result.tier in ("low", "medium", "high")
    assert isinstance(result.components, dict)
    assert isinstance(result.compound_flag, bool)
    assert result.engine_version == CONFIG.engine_version == "rules-1.0.1"


def test_compute_uses_the_shipped_config_by_default() -> None:
    get_config.cache_clear()
    assert compute(TAMBON_990101, RAIN_BOMB) == compute(TAMBON_990101, RAIN_BOMB, config=CONFIG)


def test_the_orm_area_model_can_be_scored_directly() -> None:
    area = Area(
        id=990101,
        name_th="x",
        district_th="x",
        province_th="x",
        cn=83.0,
        soil_group="C",
        elevation_pctile=0.15,
        drain_capacity_mm_hr=40.0,
        bank_height_m=1.8,
        exposure=0.8,
        is_simulated=True,
    )
    assert compute(area, RAIN_BOMB, config=CONFIG) == compute(
        TAMBON_990101, RAIN_BOMB, config=CONFIG
    )


# --- tier boundaries end to end ---------------------------------------------------------------

# Only the lowland factor counts and exposure 1.0 gives a multiplier of 1, so the score is
# exactly round(100 * (1 - elevation_pctile)).
LOWLAND_ONLY = make_config(
    weights={"runoff": 0.0, "drainage": 0.0, "tide": 0.0, "canal": 0.0, "lowland": 1.0}
)


@pytest.mark.parametrize(
    ("elevation_pctile", "score", "tier"),
    [(0.61, 39, "low"), (0.60, 40, "medium"), (0.31, 69, "medium"), (0.30, 70, "high")],
)
def test_tier_boundaries_end_to_end(elevation_pctile: float, score: int, tier: str) -> None:
    area = AreaStub(elevation_pctile=elevation_pctile, exposure=1.0)
    result = compute(area, make_inputs(), config=LOWLAND_ONLY)
    assert (result.score, result.tier) == (score, tier)


# --- compound and cap -------------------------------------------------------------------------


def test_rain_bomb_with_high_tide_adds_the_bonus_and_is_capped_at_100() -> None:
    result = compute(TAMBON_990101, RAIN_BOMB, config=CONFIG)
    components = result.components
    assert components["base_score"] == 90
    assert components["compound"] == {
        "evaluated": True,
        "triggered": True,
        "bonus": 15,
        "tide_pctile": 0.92,
        "tide_pctile_min": 0.80,
        "drainage_ratio": 2.0,
        "drainage_ratio_min": 1.0,
    }
    assert result.compound_flag is True
    assert result.score == 100  # 90 + 15 = 105, capped
    assert result.tier == "high"
    # The components alone explain the stored score and tier.
    assert (components["score"], components["max_score"], components["capped"]) == (100, 100, True)
    assert components["tiers"] == {"medium_min": 40, "high_min": 70}


def test_an_uncapped_score_says_so() -> None:
    components = compute(TAMBON_990102, RAIN_BOMB, config=CONFIG).components
    assert (components["score"], components["capped"]) == (88, False)


def test_the_cap_comes_from_the_config() -> None:
    config = make_config(max_score=95)
    assert compute(TAMBON_990101, RAIN_BOMB, config=config).score == 95


def test_score_never_exceeds_100_for_extreme_inputs() -> None:
    extreme = make_inputs(
        rain_mm=5000,
        rain_intensity_mm_hr=5000,
        tide_max_next6h_m=99,
        tide_pctile=1.0,
        canal_level_m=99,
    )
    area = AreaStub(cn=98, elevation_pctile=0.0, exposure=1.0)
    result = compute(area, extreme, config=CONFIG)
    assert result.components["base_score"] == 100
    assert result.score == 100


def test_the_tier_is_taken_from_the_score_after_the_bonus() -> None:
    # Base score 67 (medium); only the compound bonus lifts it to 82 (high).
    inputs = make_inputs(
        rain_mm=150,
        rain_intensity_mm_hr=40,
        tide_max_next6h_m=1.0,
        tide_pctile=0.85,
        canal_level_m=0.9,
    )
    result = compute(TAMBON_990101, inputs, config=CONFIG)
    assert result.components["base_score"] < 70
    assert result.compound_flag is True
    assert result.score == result.components["base_score"] + 15
    assert result.tier == "high"


def test_no_bonus_below_the_compound_thresholds() -> None:
    inputs = make_inputs(
        rain_mm=250,
        rain_intensity_mm_hr=80,
        tide_max_next6h_m=1.9,
        tide_pctile=0.79,
        canal_level_m=1.6,
    )
    result = compute(TAMBON_990101, inputs, config=CONFIG)
    assert result.compound_flag is False
    assert result.score == result.components["base_score"] == 90


def test_compound_never_fires_on_fallback_data() -> None:
    # Even if the drainage fallback were tuned to its maximum, a missing intensity must not
    # let the compound rule fire.
    config = make_config(fallbacks={"drainage": 1.0})
    inputs = make_inputs(rain_mm=250, rain_intensity_mm_hr=None, tide_pctile=0.9)
    result = compute(TAMBON_990101, inputs, config=config)
    assert result.components["factors"]["drainage"]["value"] == 1.0
    compound = result.components["compound"]
    assert (compound["evaluated"], compound["triggered"], compound["bonus"]) == (False, False, 0)
    assert compound["drainage_ratio"] is None
    assert result.compound_flag is False
    assert result.score == result.components["base_score"]


# --- missing inputs ---------------------------------------------------------------------------


def test_complete_inputs_report_nothing_missing() -> None:
    components = compute(TAMBON_990101, RAIN_BOMB, config=CONFIG).components
    assert components["missing_inputs"] == []
    assert components["rejected_inputs"] == []


@pytest.mark.parametrize("name", INPUT_NAMES)
def test_each_missing_input_is_listed_never_silent(name: str) -> None:
    inputs = RiskInputs(**{**RAIN_BOMB.model_dump(), name: None})
    components = compute(TAMBON_990101, inputs, config=CONFIG).components
    assert components["missing_inputs"] == [name]
    assert components["inputs"][name] is None


def test_missing_factor_uses_the_fallback_in_the_score() -> None:
    inputs = RiskInputs(**{**RAIN_BOMB.model_dump(), "canal_level_m": None})
    components = compute(TAMBON_990101, inputs, config=CONFIG).components
    canal = components["factors"]["canal"]
    assert canal == {"value": 0.5, "weight": 0.15, "contribution": 0.075, "source": "fallback"}
    assert components["derived"]["canal_ratio"] is None


def test_every_feed_down_scores_on_fallbacks_and_lowland_only() -> None:
    # Recorded consequence of the 0.5 fallbacks: both sample tambons reach medium.
    first = compute(TAMBON_990101, ALL_MISSING, config=CONFIG)
    second = compute(TAMBON_990102, ALL_MISSING, config=CONFIG)
    assert (first.score, first.tier) == (50, "medium")
    assert (second.score, second.tier) == (41, "medium")
    assert first.components["missing_inputs"] == list(INPUT_NAMES)
    assert first.compound_flag is False


def test_unusable_readings_are_rejected_listed_and_scored_on_fallbacks() -> None:
    inputs = make_inputs(rain_mm=math.nan, rain_intensity_mm_hr=-5, tide_pctile=1.3)
    components = compute(TAMBON_990101, inputs, config=CONFIG).components
    assert components["missing_inputs"] == ["rain_mm", "rain_intensity_mm_hr", "tide_pctile"]
    assert [r["input"] for r in components["rejected_inputs"]] == [
        "rain_mm",
        "rain_intensity_mm_hr",
        "tide_pctile",
    ]
    assert components["factors"]["runoff"]["source"] == "fallback"
    assert components["factors"]["drainage"]["source"] == "fallback"


def test_a_missing_data_code_does_not_lower_the_score() -> None:
    # -9999 is a common "no reading" code: it must not count as a dry canal and sea.
    sentinels = make_inputs(tide_max_next6h_m=-9999, canal_level_m=-999, tide_pctile=None)
    missing = make_inputs(tide_max_next6h_m=None, canal_level_m=None, tide_pctile=None)
    with_codes = compute(TAMBON_990101, sentinels, config=CONFIG)
    assert with_codes.score == compute(TAMBON_990101, missing, config=CONFIG).score
    assert [r["input"] for r in with_codes.components["rejected_inputs"]] == [
        "tide_max_next6h_m",
        "canal_level_m",
    ]


@pytest.mark.parametrize(
    "inputs", [make_inputs(rain_mm=1e300), make_inputs(rain_intensity_mm_hr=1e308)]
)
def test_extreme_finite_inputs_neither_crash_nor_break_json(inputs: RiskInputs) -> None:
    area = AreaStub(drain_capacity_mm_hr=0.5)
    components = compute(area, inputs, config=CONFIG).components
    json.dumps(components, allow_nan=False)


def test_an_exact_half_at_the_tier_boundary_rounds_up_to_medium() -> None:
    # hazard 0.5 x multiplier 0.79 = 39.5 exactly -> round half to even -> 40.
    area = AreaStub(cn=80, elevation_pctile=0.0, drain_capacity_mm_hr=40, exposure=0.3)
    inputs = make_inputs(
        rain_mm=None,
        rain_intensity_mm_hr=24,
        tide_max_next6h_m=None,
        tide_pctile=None,
        canal_level_m=0,
    )
    result = compute(area, inputs, config=CONFIG)
    assert result.components["hazard"] == pytest.approx(0.5)
    assert (result.score, result.tier) == (40, "medium")


@pytest.mark.parametrize("field", ["tide_pctile", "rain_mm"])
def test_inputs_refuse_booleans(field: str) -> None:
    # A stray True would otherwise become 1.0: the top percentile, enough for the bonus.
    with pytest.raises(ValueError):
        make_inputs(**{field: True})  # type: ignore[arg-type]


def test_inputs_accept_integers() -> None:
    assert make_inputs(rain_mm=250).rain_mm == 250.0


# --- components ------------------------------------------------------------------------------


@pytest.mark.parametrize("inputs", [RAIN_BOMB, ALL_MISSING, make_inputs(rain_mm=math.inf)])
def test_components_are_complete_and_strict_json(inputs: RiskInputs) -> None:
    components = compute(TAMBON_990101, inputs, config=CONFIG).components
    assert set(components) == COMPONENT_KEYS
    assert set(components["inputs"]) == set(INPUT_NAMES)
    assert set(components["factors"]) == {"runoff", "drainage", "tide", "canal", "lowland"}
    for factor in components["factors"].values():
        assert set(factor) == {"value", "weight", "contribution", "source"}
    # Stored in JSONB: must survive a strict round trip unchanged.
    assert json.loads(json.dumps(components, allow_nan=False)) == components


def test_components_explain_the_score() -> None:
    components = compute(TAMBON_990101, RAIN_BOMB, config=CONFIG).components
    hazard = sum(f["contribution"] for f in components["factors"].values())
    assert components["hazard"] == pytest.approx(hazard)
    assert components["base_score"] == round(
        100 * components["hazard"] * components["exposure_multiplier"]
    )
    assert components["exposure_multiplier"] == pytest.approx(0.94)
    assert components["area"] == {
        "cn": 83.0,
        "elevation_pctile": 0.15,
        "drain_capacity_mm_hr": 40.0,
        "bank_height_m": 1.8,
        "exposure": 0.8,
    }
    assert components["derived"]["drainage_ratio"] == pytest.approx(2.0)
    assert components["derived"]["runoff_mm"] == pytest.approx(196.852, abs=1e-3)
    assert components["engine_version"] == "rules-1.0.1"


# --- invalid areas ----------------------------------------------------------------------------


@pytest.mark.parametrize(("field", "value"), [("cn", 0.0), ("exposure", 1.5)])
def test_invalid_area_parameters_raise(field: str, value: float) -> None:
    area = AreaStub(**{**TAMBON_990101.__dict__, field: value})
    with pytest.raises(AreaParameterError, match=field):
        compute(area, RAIN_BOMB, config=CONFIG)


# --- golden scores, pinned to engine_version rules-1.0.1 ----------------------------------
# If these change, the method changed: bump engine_version (see test_risk_config.PINNED).

GOLDEN: list[tuple[str, dict[str, Any], tuple[int, str], tuple[int, str]]] = [
    (
        "dry day",
        {
            "rain_mm": 0,
            "rain_intensity_mm_hr": 0,
            "tide_max_next6h_m": 0.8,
            "tide_pctile": 0.30,
            "canal_level_m": 0.5,
        },
        (19, "low"),
        (14, "low"),
    ),
    (
        "steady rain",
        {
            "rain_mm": 60,
            "rain_intensity_mm_hr": 15,
            "tide_max_next6h_m": 1.0,
            "tide_pctile": 0.50,
            "canal_level_m": 0.9,
        },
        (38, "low"),
        (32, "low"),
    ),
    (
        "heavy rain, low tide",
        {
            "rain_mm": 150,
            "rain_intensity_mm_hr": 40,
            "tide_max_next6h_m": 0.5,
            "tide_pctile": 0.20,
            "canal_level_m": 0.4,
        },
        (58, "medium"),
        (46, "medium"),
    ),
    (
        "rain bomb with high tide",
        RAIN_BOMB.model_dump(),
        (100, "high"),
        (88, "high"),
    ),
]


@pytest.mark.parametrize(
    ("scenario", "values", "first", "second"), GOLDEN, ids=[g[0] for g in GOLDEN]
)
def test_golden_scores_for_the_sample_tambons(
    scenario: str, values: dict[str, Any], first: tuple[int, str], second: tuple[int, str]
) -> None:
    assert CONFIG.engine_version == "rules-1.0.1", "update the golden scores for the new version"
    inputs = make_inputs(**values)
    a = compute(TAMBON_990101, inputs, config=CONFIG)
    b = compute(TAMBON_990102, inputs, config=CONFIG)
    assert (a.score, a.tier) == first, scenario
    assert (b.score, b.tier) == second, scenario
