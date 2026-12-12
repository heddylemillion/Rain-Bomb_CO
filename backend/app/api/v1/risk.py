"""GET /api/v1/risk/...: risk scores computed by the Risk Engine (never recomputed here)."""

from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AreaIdPath, get_db, get_now
from app.core.config import get_settings
from app.models import Area, RiskScore
from app.schemas.common import ErrorResponse
from app.schemas.risk import (
    RiskDetail,
    RiskHistory,
    RiskHistoryItem,
    RiskLatestResponse,
)
from app.services import risk_view

router = APIRouter(prefix="/api/v1/risk", tags=["risk"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorResponse}}
MAX_HISTORY_HOURS = 720
MAX_HISTORY_ITEMS = 500


def _threshold() -> timedelta:
    return timedelta(minutes=get_settings().stale_threshold_minutes)


def _area_name_or_404(db: Session, area_id: int) -> str:
    """The area's name (without loading its boundary), or 404."""
    name = db.scalar(select(Area.name_th).where(Area.id == area_id))
    if name is None:
        raise HTTPException(status_code=404, detail=f"area {area_id} not found")
    return name


@router.get("/latest", response_model=RiskLatestResponse, summary="Latest score of every area")
def get_latest_risk(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> RiskLatestResponse:
    """The newest score of each area, for colouring the map."""
    threshold = _threshold()
    rows = db.execute(
        select(RiskScore, Area.name_th)
        .join(Area, Area.id == RiskScore.area_id)
        .where(RiskScore.id.in_(risk_view.latest_score_ids()))
        .order_by(RiskScore.area_id)
    ).all()
    scored = {score.area_id for score, _ in rows}
    all_ids = db.scalars(select(Area.id).order_by(Area.id)).all()
    items = [risk_view.summarize(score, name, now, threshold) for score, name in rows]
    return RiskLatestResponse(
        checked_at=now,
        stale_threshold_minutes=get_settings().stale_threshold_minutes,
        computed_at=max((item.computed_at for item in items), default=now.astimezone(UTC)),
        is_simulated=any(item.is_simulated for item in items),
        items=items,
        areas_without_score=[area_id for area_id in all_ids if area_id not in scored],
    )


@router.get(
    "/{area_id}",
    response_model=RiskDetail,
    responses=_NOT_FOUND,
    summary="Latest score of one area, with its explanation",
)
def get_risk(
    area_id: AreaIdPath,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> RiskDetail:
    """The newest score of an area and every value behind it (`components`)."""
    name_th = _area_name_or_404(db, area_id)
    score = db.scalars(
        select(RiskScore).where(
            RiskScore.area_id == area_id, RiskScore.id.in_(risk_view.latest_score_ids())
        )
    ).first()
    if score is None:
        raise HTTPException(status_code=404, detail=f"area {area_id} has no risk score yet")
    return risk_view.detail(score, name_th, now, _threshold())


@router.get(
    "/{area_id}/history",
    response_model=RiskHistory,
    responses=_NOT_FOUND,
    summary="Scores of one area over time",
)
def get_risk_history(
    area_id: AreaIdPath,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    hours: Annotated[
        int, Query(ge=1, le=MAX_HISTORY_HOURS, description="How far back to look")
    ] = 48,
    since: Annotated[
        datetime | None, Query(description="Inclusive UTC start time; overrides hours")
    ] = None,
    until: Annotated[datetime | None, Query(description="Inclusive UTC end time")] = None,
    limit: Annotated[
        int, Query(ge=1, le=MAX_HISTORY_ITEMS, description="Maximum number of score records")
    ] = 100,
) -> RiskHistory:
    """Scores in a time window, oldest first. `since` overrides `hours`; future `until` is
    capped at the current time. When the window exceeds `limit`, the newest records are kept."""
    for name, moment in (("since", since), ("until", until)):
        if moment is not None and moment.utcoffset() is None:
            raise HTTPException(
                status_code=422,
                detail=[
                    {
                        "loc": ["query", name],
                        "msg": "must include a timezone",
                        "type": "value_error",
                    }
                ],
            )
    effective_until = min(until.astimezone(UTC), now) if until is not None else now
    effective_since = (
        since.astimezone(UTC)
        if since is not None
        else effective_until - timedelta(hours=hours)
    )
    if effective_since > effective_until:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "loc": ["query", "since"],
                    "msg": "must be before or equal to until",
                    "type": "value_error",
                }
            ],
        )
    _area_name_or_404(db, area_id)
    descending_scores = db.scalars(
        select(RiskScore)
        .where(
            RiskScore.area_id == area_id,
            RiskScore.computed_at >= effective_since,
            RiskScore.computed_at <= effective_until,
        )
        .order_by(RiskScore.computed_at.desc(), RiskScore.id.desc())
        .limit(limit)
    ).all()
    scores = list(reversed(descending_scores))
    items = [
        RiskHistoryItem(
            computed_at=s.computed_at.astimezone(UTC),
            valid_for=s.valid_for.astimezone(UTC),
            score=s.score,
            tier=s.tier,
            compound_flag=s.compound_flag,
            is_simulated=s.is_simulated,
            engine_version=s.engine_version,
            stale_inputs=risk_view.stale_inputs(s.components),
            missing_inputs=risk_view.missing_inputs(s.components),
        )
        for s in scores
    ]
    return RiskHistory(
        area_id=area_id,
        hours=max(1, ceil((effective_until - effective_since).total_seconds() / 3600)),
        since=effective_since,
        until=effective_until,
        computed_at=max((item.computed_at for item in items), default=now.astimezone(UTC)),
        is_simulated=any(item.is_simulated for item in items),
        items=items,
    )
