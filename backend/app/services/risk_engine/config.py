"""Load and validate config/risk_weights.yaml, the only home of the engine's parameters."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

# backend/config/risk_weights.yaml, located from this file (backend/app/services/
# risk_engine/config.py) so it resolves the same on the host and in the containers,
# where backend/ is mounted at /app.
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "risk_weights.yaml"

# Tolerance for "the weights add up to 1": decimal weights rarely sum exactly in binary.
_WEIGHT_SUM_TOLERANCE = 1e-9

# Highest score the risk_score table accepts (CHECK score BETWEEN 0 AND 100).
_SCORE_CEILING = 100


class RiskConfigError(ValueError):
    """The risk configuration is missing, malformed or out of range."""


class _Section(BaseModel):
    # strict: no "0.5" -> 0.5 or true -> 1 coercion from YAML; extra="forbid" catches typos.
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True, allow_inf_nan=False)


# A share or a normalized value: 0 to 1 inclusive.
Unit = Annotated[float, Field(ge=0.0, le=1.0)]


class Weights(_Section):
    runoff: Unit
    drainage: Unit
    tide: Unit
    canal: Unit
    lowland: Unit

    @model_validator(mode="after")
    def _sum_to_one(self) -> "Weights":
        total = self.runoff + self.drainage + self.tide + self.canal + self.lowland
        if abs(total - 1.0) > _WEIGHT_SUM_TOLERANCE:
            raise ValueError(f"weights must add up to 1, got {total:g}")
        return self


class ScsCn(_Section):
    initial_abstraction_ratio: float = Field(gt=0.0, lt=1.0)


class Normalization(_Section):
    runoff_norm_mm: float = Field(gt=0.0)
    tide_max_ref_m: float = Field(gt=0.0)


class Exposure(_Section):
    base: float = Field(ge=0.0)
    gain: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _multiplier_within_one(self) -> "Exposure":
        top = self.base + self.gain
        if not 0.0 < top <= 1.0 + _WEIGHT_SUM_TOLERANCE:
            raise ValueError(f"base + gain must be above 0 and at most 1, got {top:g}")
        return self


class Compound(_Section):
    tide_pctile_min: Unit
    drainage_ratio_min: float = Field(gt=0.0)
    bonus: int = Field(ge=0, le=_SCORE_CEILING)


class Tiers(_Section):
    medium_min: int = Field(gt=0)
    high_min: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> "Tiers":
        if self.medium_min >= self.high_min:
            raise ValueError("medium_min must be below high_min")
        return self


class Fallbacks(_Section):
    runoff: Unit
    drainage: Unit
    tide: Unit
    canal: Unit


class Screening(_Section):
    min_level_ratio: float = Field(le=0.0)


class InputWindows(_Section):
    """How observations become engine inputs (services/risk_engine/inputs.py), in hours."""

    rain_past_hours: int = Field(gt=0)
    rain_forecast_hours: int = Field(gt=0)
    intensity_past_hours: int = Field(gt=0)
    intensity_forecast_hours: int = Field(gt=0)
    tide_forecast_hours: int = Field(gt=0)


class RiskConfig(_Section):
    engine_version: str = Field(pattern=r"^rules-\d+\.\d+\.\d+$")
    weights: Weights
    scs_cn: ScsCn
    normalization: Normalization
    exposure: Exposure
    compound: Compound
    tiers: Tiers
    max_score: int = Field(gt=0, le=_SCORE_CEILING)
    fallbacks: Fallbacks
    screening: Screening
    inputs: InputWindows

    @model_validator(mode="after")
    def _tiers_reachable(self) -> "RiskConfig":
        if self.tiers.high_min > self.max_score:
            raise ValueError("tiers.high_min must not be above max_score")
        return self


def _describe(error: ValidationError, source: str) -> str:
    problems = []
    for item in error.errors():
        location = ".".join(str(part) for part in item["loc"]) or "(top level)"
        problems.append(f"{location}: {item['msg']}")
    return f"{source}: invalid risk configuration: " + "; ".join(problems)


def parse_config(data: object, *, source: str) -> RiskConfig:
    """Validate already-loaded data; `source` names it in error messages."""
    if not isinstance(data, dict):
        raise RiskConfigError(f"{source}: expected a mapping at the top level")
    try:
        return RiskConfig.model_validate(data)
    except ValidationError as error:
        raise RiskConfigError(_describe(error, source)) from None


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses a key given twice in one mapping (PyYAML keeps the last)."""


def _construct_unique_mapping(loader: yaml.SafeLoader, node: yaml.Node) -> dict[Any, Any]:
    if not isinstance(node, yaml.MappingNode):
        raise yaml.constructor.ConstructorError(None, None, "expected a mapping", node.start_mark)
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_config(path: Path = CONFIG_PATH) -> RiskConfig:
    """Read and validate the YAML file at `path`. Raises RiskConfigError."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RiskConfigError(f"{path}: cannot read risk configuration: {error}") from None
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as error:
        raise RiskConfigError(f"{path}: {error}") from None
    return parse_config(data, source=str(path))


@lru_cache
def get_config() -> RiskConfig:
    """The process-wide configuration, read once. Restart the process after editing."""
    return load_config()
