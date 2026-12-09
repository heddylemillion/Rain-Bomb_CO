"""Risk Engine entry point: `compute(area, inputs)`.

Order of operations (CLAUDE.md section 6, docs/RISK_METHOD.md):
clip each factor -> weighted hazard -> x exposure multiplier -> round -> + compound bonus
-> cap at max_score -> tier from the final score.
"""

from typing import Any

from app.services.risk_engine.compound import evaluate_compound
from app.services.risk_engine.config import RiskConfig, get_config
from app.services.risk_engine.features import FACTOR_NAMES, build_features, check_area
from app.services.risk_engine.rules import base_score, contributions, exposure_multiplier
from app.services.risk_engine.tiering import tier_for
from app.services.risk_engine.types import AreaParameters, RiskInputs, RiskResult


def compute(
    area: AreaParameters, inputs: RiskInputs, *, config: RiskConfig | None = None
) -> RiskResult:
    """Score one area. Raises AreaParameterError if the area's parameters are invalid.

    Missing or unusable inputs never raise: they are scored with the configured fallbacks
    and listed in components["missing_inputs"] / ["rejected_inputs"].
    """
    if config is None:
        config = get_config()
    values = check_area(area)
    features = build_features(values, inputs, config)

    parts = contributions(features.factors, config.weights)
    hazard = sum(parts.values())
    multiplier = exposure_multiplier(values.exposure, config.exposure)
    base = base_score(hazard, multiplier)
    compound = evaluate_compound(
        features.tide_pctile, features.derived["drainage_ratio"], config.compound
    )
    score = min(base + compound.bonus, config.max_score)

    weight_of = config.weights.model_dump()
    components: dict[str, Any] = {
        "engine_version": config.engine_version,
        "inputs": dict(features.inputs),
        "area": {
            "cn": values.cn,
            "elevation_pctile": values.elevation_pctile,
            "drain_capacity_mm_hr": values.drain_capacity_mm_hr,
            "bank_height_m": values.bank_height_m,
            "exposure": values.exposure,
        },
        "derived": dict(features.derived),
        "factors": {
            name: {
                "value": features.factors[name].value,
                "weight": weight_of[name],
                "contribution": parts[name],
                "source": features.factors[name].source,
            }
            for name in FACTOR_NAMES
        },
        "hazard": hazard,
        "exposure_multiplier": multiplier,
        "base_score": base,
        "compound": {
            "evaluated": compound.evaluated,
            "triggered": compound.triggered,
            "bonus": compound.bonus,
            # The values compared and their thresholds, so "why no bonus" can be answered.
            "tide_pctile": features.tide_pctile,
            "tide_pctile_min": config.compound.tide_pctile_min,
            "drainage_ratio": features.derived["drainage_ratio"],
            "drainage_ratio_min": config.compound.drainage_ratio_min,
        },
        "score": score,
        "max_score": config.max_score,
        "capped": base + compound.bonus > config.max_score,
        "tiers": {
            "medium_min": config.tiers.medium_min,
            "high_min": config.tiers.high_min,
        },
        "missing_inputs": list(features.missing_inputs),
        "rejected_inputs": [dict(item) for item in features.rejected_inputs],
    }
    return RiskResult(
        score=score,
        tier=tier_for(score, config.tiers),
        components=components,
        compound_flag=compound.triggered,
        engine_version=config.engine_version,
    )
