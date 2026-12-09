import math

import pytest
from engine_builders import TAMBON_990101, AreaStub, make_config, make_inputs

from app.services.risk_engine.config import load_config
from app.services.risk_engine.features import (
    INPUT_NAMES,
    build_features,
    check_area,
    clip01,
)
from app.services.risk_engine.scs_cn import runoff_mm
from app.services.risk_engine.types import AreaParameterError

CONFIG = load_config()


@pytest.mark.parametrize(
    ("value", "expected"),
    [(-2.5, 0.0), (-0.0001, 0.0), (0.0, 0.0), (0.3, 0.3), (1.0, 1.0), (1.0001, 1.0), (7.0, 1.0)],
)
def test_clip01_keeps_values_between_0_and_1(value: float, expected: float) -> None:
    assert clip01(value) == expected


# --- each factor: ratio, then clip ----------------------------------------------------


def test_runoff_factor_is_runoff_over_the_norm() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(rain_mm=100), CONFIG)
    q = runoff_mm(100, 83, 0.2)
    assert features.derived["runoff_mm"] == pytest.approx(q)
    assert features.derived["runoff_ratio"] == pytest.approx(q / 150)
    assert features.factors["runoff"].value == pytest.approx(q / 150)
    assert features.factors["runoff"].source == "observed"


def test_runoff_factor_is_clipped_at_1() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(rain_mm=400), CONFIG)
    assert features.derived["runoff_ratio"] > 1.0
    assert features.factors["runoff"].value == 1.0


def test_drainage_factor_is_intensity_over_capacity_clipped() -> None:
    area = check_area(TAMBON_990101)  # capacity 40 mm/hr
    half = build_features(area, make_inputs(rain_intensity_mm_hr=20), CONFIG)
    over = build_features(area, make_inputs(rain_intensity_mm_hr=80), CONFIG)
    assert half.factors["drainage"].value == pytest.approx(0.5)
    assert over.derived["drainage_ratio"] == pytest.approx(2.0)
    assert over.factors["drainage"].value == 1.0


def test_tide_factor_is_tide_over_reference_clipped_both_ways() -> None:
    area = check_area(TAMBON_990101)  # reference tide 2.0 m in the shipped config
    assert build_features(area, make_inputs(tide_max_next6h_m=1.0), CONFIG).factors[
        "tide"
    ].value == pytest.approx(0.5)
    assert (
        build_features(area, make_inputs(tide_max_next6h_m=3.1), CONFIG).factors["tide"].value
        == 1.0
    )
    # Tide levels can be below the datum: negative ratio, clipped to 0.
    below = build_features(area, make_inputs(tide_max_next6h_m=-0.4), CONFIG)
    assert below.derived["tide_ratio"] == pytest.approx(-0.2)
    assert below.factors["tide"].value == 0.0


def test_canal_factor_is_level_over_bank_height_clipped() -> None:
    area = check_area(TAMBON_990101)  # bank 1.8 m
    assert build_features(area, make_inputs(canal_level_m=0.9), CONFIG).factors[
        "canal"
    ].value == pytest.approx(0.5)
    assert (
        build_features(area, make_inputs(canal_level_m=2.4), CONFIG).factors["canal"].value == 1.0
    )
    assert (
        build_features(area, make_inputs(canal_level_m=-0.3), CONFIG).factors["canal"].value == 0.0
    )


def test_lowland_factor_comes_from_the_area() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(), CONFIG)
    assert features.factors["lowland"].value == pytest.approx(0.85)
    assert features.factors["lowland"].source == "area"


def test_every_factor_is_between_0_and_1_for_extreme_inputs() -> None:
    extreme = make_inputs(
        rain_mm=10_000,
        rain_intensity_mm_hr=10_000,
        tide_max_next6h_m=50,
        tide_pctile=1.0,
        canal_level_m=50,
    )
    features = build_features(check_area(TAMBON_990101), extreme, CONFIG)
    assert all(0.0 <= f.value <= 1.0 for f in features.factors.values())


def test_normalization_values_come_from_the_config() -> None:
    config = make_config(normalization={"runoff_norm_mm": 300, "tide_max_ref_m": 1.0})
    inputs = make_inputs(rain_mm=100, tide_max_next6h_m=0.5)
    features = build_features(check_area(TAMBON_990101), inputs, config)
    assert features.factors["runoff"].value == pytest.approx(runoff_mm(100, 83, 0.2) / 300)
    assert features.factors["tide"].value == pytest.approx(0.5)


def test_abstraction_ratio_comes_from_the_config() -> None:
    config = make_config(scs_cn={"initial_abstraction_ratio": 0.05})
    features = build_features(check_area(TAMBON_990101), make_inputs(rain_mm=100), config)
    assert features.derived["runoff_mm"] == pytest.approx(runoff_mm(100, 83, 0.05))


# --- missing and rejected inputs --------------------------------------------------------


def test_nothing_missing_gives_empty_lists() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(), CONFIG)
    assert features.missing_inputs == []
    assert features.rejected_inputs == []


@pytest.mark.parametrize(
    ("name", "factor", "derived_nulls"),
    [
        ("rain_mm", "runoff", ["runoff_mm", "runoff_ratio"]),
        ("rain_intensity_mm_hr", "drainage", ["drainage_ratio"]),
        ("tide_max_next6h_m", "tide", ["tide_ratio"]),
        ("canal_level_m", "canal", ["canal_ratio"]),
    ],
)
def test_a_missing_input_uses_the_fallback_and_is_listed(
    name: str, factor: str, derived_nulls: list[str]
) -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(**{name: None}), CONFIG)
    assert features.missing_inputs == [name]
    assert features.factors[factor].value == 0.5
    assert features.factors[factor].source == "fallback"
    assert features.inputs[name] is None
    for key in derived_nulls:
        assert features.derived[key] is None


def test_fallback_values_come_from_the_config() -> None:
    config = make_config(fallbacks={"runoff": 0.1, "drainage": 0.2, "tide": 0.3, "canal": 0.4})
    inputs = make_inputs(
        rain_mm=None, rain_intensity_mm_hr=None, tide_max_next6h_m=None, canal_level_m=None
    )
    factors = build_features(check_area(TAMBON_990101), inputs, config).factors
    assert [factors[k].value for k in ("runoff", "drainage", "tide", "canal")] == [
        0.1,
        0.2,
        0.3,
        0.4,
    ]


def test_missing_tide_percentile_is_listed_but_changes_no_factor() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(tide_pctile=None), CONFIG)
    assert features.missing_inputs == ["tide_pctile"]
    assert features.tide_pctile is None
    assert all(f.source != "fallback" for f in features.factors.values())


def test_all_missing_are_listed_in_input_order() -> None:
    inputs = make_inputs(**dict.fromkeys(INPUT_NAMES))
    features = build_features(check_area(TAMBON_990101), inputs, CONFIG)
    assert features.missing_inputs == list(INPUT_NAMES)
    assert features.rejected_inputs == []


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("rain_mm", math.nan, "not a finite number"),
        ("rain_mm", -3.0, "negative"),
        ("rain_intensity_mm_hr", math.inf, "not a finite number"),
        ("rain_intensity_mm_hr", -0.5, "negative"),
        ("tide_max_next6h_m", math.nan, "not a finite number"),
        ("tide_pctile", 1.3, "outside 0-1"),
        ("tide_pctile", -0.1, "outside 0-1"),
        ("canal_level_m", -math.inf, "not a finite number"),
    ],
)
def test_an_unusable_reading_is_rejected_and_treated_as_missing(
    name: str, value: float, reason: str
) -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(**{name: value}), CONFIG)
    assert features.missing_inputs == [name]
    assert features.inputs[name] is None
    assert len(features.rejected_inputs) == 1
    rejected = features.rejected_inputs[0]
    assert rejected["input"] == name
    assert rejected["value"] == str(value)
    assert reason in rejected["reason"]


@pytest.mark.parametrize(
    ("name", "value", "factor"),
    [
        ("tide_max_next6h_m", -9999.0, "tide"),  # below -tide_max_ref_m (2.0 m)
        ("tide_max_next6h_m", -2.01, "tide"),
        ("canal_level_m", -999.0, "canal"),  # below -bank_height_m (1.8 m)
        ("canal_level_m", -1.81, "canal"),
    ],
)
def test_a_missing_data_code_is_rejected_not_scored_as_dry(
    name: str, value: float, factor: str
) -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(**{name: value}), CONFIG)
    assert features.missing_inputs == [name]
    assert features.factors[factor].source == "fallback"
    assert features.factors[factor].value == 0.5
    assert "below" in features.rejected_inputs[0]["reason"]


def test_the_lowest_plausible_level_is_set_in_the_config() -> None:
    config = make_config(screening={"min_level_ratio": -0.1})
    features = build_features(
        check_area(TAMBON_990101), make_inputs(tide_max_next6h_m=-0.4), config
    )
    assert features.missing_inputs == ["tide_max_next6h_m"]


@pytest.mark.parametrize(
    ("name", "value"),
    [("rain_intensity_mm_hr", 1e308), ("tide_max_next6h_m", 1.7e308), ("canal_level_m", 1e308)],
)
def test_a_ratio_too_large_to_represent_is_rejected(name: str, value: float) -> None:
    area = check_area(AreaStub(drain_capacity_mm_hr=0.5, bank_height_m=0.5))
    features = build_features(
        area, make_inputs(**{name: value}), make_config(normalization={"tide_max_ref_m": 0.5})
    )
    assert features.missing_inputs == [name]
    assert "too large" in features.rejected_inputs[0]["reason"]
    assert all(v is None or math.isfinite(v) for v in features.derived.values())


def test_huge_rain_depth_is_scored_not_crashed() -> None:
    features = build_features(check_area(TAMBON_990101), make_inputs(rain_mm=1e200), CONFIG)
    assert features.factors["runoff"].value == 1.0
    assert features.missing_inputs == []


def test_negative_water_levels_are_valid_readings() -> None:
    inputs = make_inputs(tide_max_next6h_m=-0.2, canal_level_m=-0.1)
    features = build_features(check_area(TAMBON_990101), inputs, CONFIG)
    assert features.missing_inputs == []
    assert features.factors["tide"].source == "observed"
    assert features.factors["canal"].source == "observed"


# --- area parameters ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cn", 0.0),
        ("cn", 101.0),
        ("elevation_pctile", 1.2),
        ("elevation_pctile", -0.1),
        ("drain_capacity_mm_hr", 0.0),
        ("bank_height_m", -1.0),
        ("exposure", 1.5),
        ("exposure", math.nan),
        ("cn", 1e-306),  # passes 0 < cn but S overflows to infinity
    ],
)
def test_out_of_range_area_parameters_are_refused_and_named(field: str, value: float) -> None:
    area = AreaStub(**{**TAMBON_990101.__dict__, field: value})
    with pytest.raises(AreaParameterError, match=field):
        check_area(area)


def test_a_missing_area_parameter_is_refused() -> None:
    class NoCn:
        elevation_pctile = 0.1
        drain_capacity_mm_hr = 30.0
        bank_height_m = 2.0
        exposure = 0.5
        cn = None

    with pytest.raises(AreaParameterError, match="cn"):
        check_area(NoCn())  # type: ignore[arg-type]
