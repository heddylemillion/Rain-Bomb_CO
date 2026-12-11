from pathlib import Path
from typing import Any

import pytest
from engine_builders import raw_shipped_config

from app.services.risk_engine.config import (
    CONFIG_PATH,
    RiskConfig,
    RiskConfigError,
    get_config,
    load_config,
    parse_config,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

# Every value in config/risk_weights.yaml, pinned to its engine_version. If this test
# fails because you changed a weight or threshold on purpose: bump engine_version in the
# YAML, then update this pin, the golden scores in test_risk_scorer.py and
# docs/RISK_METHOD.md.
PINNED: dict[str, Any] = {
    "engine_version": "rules-1.1.0",
    "weights": {"runoff": 0.30, "drainage": 0.25, "tide": 0.20, "canal": 0.15, "lowland": 0.10},
    "scs_cn": {"initial_abstraction_ratio": 0.2},
    "normalization": {"runoff_norm_mm": 150.0, "tide_max_ref_m": 2.0},
    "exposure": {"base": 0.7, "gain": 0.3},
    "compound": {"tide_pctile_min": 0.80, "drainage_ratio_min": 1.0, "bonus": 15},
    "tiers": {"medium_min": 40, "high_min": 70},
    "max_score": 100,
    "fallbacks": {"runoff": 0.5, "drainage": 0.5, "tide": 0.5, "canal": 0.5},
    "screening": {"min_level_ratio": -1.0},
    "inputs": {
        "rain_past_hours": 18,
        "rain_forecast_hours": 6,
        "intensity_past_hours": 1,
        "intensity_forecast_hours": 3,
        "tide_forecast_hours": 6,
    },
}


def _with(path: str, value: Any) -> dict[str, Any]:
    """The shipped config as a dict with one dotted key replaced (None value = removed)."""
    data = raw_shipped_config()
    *parents, last = path.split(".")
    node = data
    for key in parents:
        node = node[key]
    if value is None:
        del node[last]
    else:
        node[last] = value
    return data


def test_the_shipped_file_lives_in_backend_config() -> None:
    if Path("/app/config/risk_weights.yaml").exists():
        assert Path("/app/config/risk_weights.yaml") == CONFIG_PATH
    else:
        assert CONFIG_PATH == REPO_ROOT / "backend" / "config" / "risk_weights.yaml"
    assert CONFIG_PATH.is_file()


def test_shipped_values_are_pinned_to_the_engine_version() -> None:
    assert load_config().model_dump() == PINNED, (
        "config/risk_weights.yaml no longer matches the values pinned for its "
        "engine_version: bump engine_version and update PINNED, the golden scores "
        "and docs/RISK_METHOD.md"
    )


def test_shipped_values_match_claude_md_section_6() -> None:
    config = load_config()
    assert config.weights.runoff == 0.30
    assert config.weights.drainage == 0.25
    assert config.weights.tide == 0.20
    assert config.weights.canal == 0.15
    assert config.weights.lowland == 0.10
    assert config.normalization.runoff_norm_mm == 150
    assert (config.exposure.base, config.exposure.gain) == (0.7, 0.3)
    assert config.compound.tide_pctile_min == 0.80
    assert config.compound.drainage_ratio_min == 1.0
    assert config.compound.bonus == 15
    assert (config.tiers.medium_min, config.tiers.high_min) == (40, 70)
    assert config.max_score == 100


def test_risk_method_doc_states_the_shipped_engine_version() -> None:
    doc = REPO_ROOT / "docs" / "RISK_METHOD.md"
    if not doc.is_file():
        pytest.skip("docs/ is not available here (only backend/ is mounted in containers)")
    assert load_config().engine_version in doc.read_text(encoding="utf-8")


def test_get_config_reads_the_file_once() -> None:
    get_config.cache_clear()
    assert get_config() is get_config()
    assert get_config() == load_config()


def test_a_well_formed_dict_is_accepted() -> None:
    assert isinstance(parse_config(raw_shipped_config(), source="test"), RiskConfig)


@pytest.mark.parametrize(
    ("path", "value", "names"),
    [
        ("weights.lowland", 0.2, "weights"),  # sum 1.1
        ("weights.runoff", -0.1, "weights.runoff"),
        ("weights.extra", 0.0, "weights.extra"),
        ("weights.canal", None, "weights.canal"),
        ("fallbacks.tide", 1.5, "fallbacks.tide"),
        ("fallbacks.runoff", "0.5", "fallbacks.runoff"),
        ("normalization.runoff_norm_mm", 0, "normalization.runoff_norm_mm"),
        ("normalization.tide_max_ref_m", -2.0, "normalization.tide_max_ref_m"),
        ("normalization.tide_max_ref_m", float("nan"), "normalization.tide_max_ref_m"),
        ("scs_cn.initial_abstraction_ratio", 1.0, "scs_cn.initial_abstraction_ratio"),
        ("exposure.base", 0.9, "exposure"),  # base + gain > 1
        ("exposure.gain", -0.3, "exposure.gain"),
        ("compound.tide_pctile_min", 1.2, "compound.tide_pctile_min"),
        ("compound.drainage_ratio_min", 0.0, "compound.drainage_ratio_min"),
        ("compound.bonus", 15.5, "compound.bonus"),
        ("compound.bonus", True, "compound.bonus"),
        ("tiers.medium_min", 70, "tiers"),  # medium_min >= high_min
        ("tiers.high_min", 101, "tiers"),  # above max_score
        ("max_score", 120, "max_score"),
        ("screening.min_level_ratio", 0.5, "screening.min_level_ratio"),
        ("inputs.rain_past_hours", 0, "inputs.rain_past_hours"),
        ("inputs.tide_forecast_hours", 6.5, "inputs.tide_forecast_hours"),
        ("engine_version", "1.0.0", "engine_version"),
        ("engine_version", None, "engine_version"),
    ],
)
def test_invalid_values_are_refused_and_named(path: str, value: Any, names: str) -> None:
    with pytest.raises(RiskConfigError) as caught:
        parse_config(_with(path, value), source="test-source")
    message = str(caught.value)
    assert names in message
    assert "test-source" in message


def test_weights_may_add_up_to_one_with_float_rounding_error() -> None:
    # 0.5 + 0.2 + 0.1 + 0.1 + 0.1 == 0.9999999999999999 in binary floating point.
    data = raw_shipped_config()
    data["weights"] = {"runoff": 0.5, "drainage": 0.2, "tide": 0.1, "canal": 0.1, "lowland": 0.1}
    assert parse_config(data, source="test").weights.runoff == 0.5


def test_a_file_that_is_not_a_mapping_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "risk_weights.yaml"
    path.write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(RiskConfigError, match=r"risk_weights\.yaml"):
        load_config(path)


def test_a_missing_file_is_reported_with_its_path(tmp_path: Path) -> None:
    with pytest.raises(RiskConfigError, match=r"nowhere\.yaml"):
        load_config(tmp_path / "nowhere.yaml")


def test_duplicate_keys_are_refused(tmp_path: Path) -> None:
    # PyYAML would otherwise keep the last value silently.
    text = CONFIG_PATH.read_text(encoding="utf-8").replace(
        "  tide: 0.20\n", "  tide: 0.20\n  tide: 0.25\n", 1
    )
    path = tmp_path / "risk_weights.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RiskConfigError, match="duplicate key 'tide'"):
        load_config(path)


def test_yaml_quirks_are_refused_rather_than_coerced(tmp_path: Path) -> None:
    # "yes" is a boolean in YAML 1.1 and must not become a weight of 1.0.
    text = CONFIG_PATH.read_text(encoding="utf-8").replace("  runoff: 0.30\n", "  runoff: yes\n")
    path = tmp_path / "risk_weights.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RiskConfigError, match=r"weights\.runoff"):
        load_config(path)


def test_the_config_is_immutable() -> None:
    config = load_config()
    with pytest.raises(ValueError):
        config.weights.runoff = 1.0  # type: ignore[misc]
