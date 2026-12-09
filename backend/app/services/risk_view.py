"""How a stored risk score is presented: one staleness rule and one "latest score" for every
endpoint (/risk, /alerts, /status)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select

from app.models import RiskScore
from app.schemas.risk import RiskDetail, RiskSummary
from app.services.risk_engine.features import INPUT_NAMES


def stale_inputs(components: dict[str, Any]) -> list[str]:
    """Inputs whose newest data was older than the threshold when the score was made, in the
    engine's input order (JSONB does not keep the order keys were written in)."""
    sources = components.get("input_sources")
    if not isinstance(sources, dict):
        return []
    stale = {
        name
        for name, source in sources.items()
        # A malformed entry is skipped rather than failing the whole response (the map).
        if isinstance(source, dict) and source.get("status") == "stale"
    }
    order = {name: index for index, name in enumerate(INPUT_NAMES)}
    return sorted(stale, key=lambda name: (order.get(name, len(order)), name))


def missing_inputs(components: dict[str, Any]) -> list[str]:
    value = components.get("missing_inputs")
    return [str(name) for name in value] if isinstance(value, list) else []


def latest_score_ids() -> Select[tuple[int]]:
    """Ids of each area's latest score. A tie on computed_at prefers a simulated score (the
    safer label, iron rule 2), then the newer row."""
    rank = (
        func.row_number()
        .over(
            partition_by=RiskScore.area_id,
            order_by=(
                RiskScore.computed_at.desc(),
                RiskScore.is_simulated.desc(),
                RiskScore.id.desc(),
            ),
        )
        .label("rank")
    )
    ranked = select(RiskScore.id, rank).subquery()
    return select(ranked.c.id).where(ranked.c.rank == 1)


def is_stale(score: RiskScore, now: datetime, threshold: timedelta) -> bool:
    """Iron rule 3 ("ข้อมูลล่าช้า"): the score itself is old, or data behind it was."""
    return now - score.computed_at > threshold or bool(stale_inputs(score.components))


def summarize(score: RiskScore, name_th: str, now: datetime, threshold: timedelta) -> RiskSummary:
    return RiskSummary(
        area_id=score.area_id,
        name_th=name_th,
        score=score.score,
        tier=score.tier,
        computed_at=score.computed_at.astimezone(UTC),
        valid_for=score.valid_for.astimezone(UTC),
        compound_flag=score.compound_flag,
        is_simulated=score.is_simulated,
        is_stale=is_stale(score, now, threshold),
        stale_inputs=stale_inputs(score.components),
        missing_inputs=missing_inputs(score.components),
        engine_version=score.engine_version,
    )


def detail(score: RiskScore, name_th: str, now: datetime, threshold: timedelta) -> RiskDetail:
    return RiskDetail(
        **summarize(score, name_th, now, threshold).model_dump(),
        data_version=score.data_version,
        components=score.components,
    )
