"""GET /api/v1/status: freshness of every data source and of every area's risk score."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import Boolean, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.config import get_settings
from app.models import Area, Observation, RiskScore
from app.schemas.status import AreaStatus, SourceStatus, StatusResponse
from app.services import risk_view
from app.services.ingestion.registry import source_names

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["status"])


def _utc(moment: datetime | None) -> datetime | None:
    return None if moment is None else moment.astimezone(UTC)


def _is_stale(moment: datetime | None, now: datetime, threshold: timedelta) -> bool:
    return moment is None or now - moment > threshold


@router.get("/status", response_model=StatusResponse, summary="Freshness of sources and scores")
def get_status(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> StatusResponse:
    """Freshness of each source and each area's latest score. Needs no login."""
    settings = get_settings()
    threshold = timedelta(minutes=settings.stale_threshold_minutes)

    stored: dict[str, tuple[datetime | None, datetime | None, bool]] = {}
    try:
        per_source = db.execute(
            select(
                Observation.source,
                func.max(Observation.observed_at).filter(Observation.is_forecast.is_(False)),
                func.max(Observation.observed_at).filter(Observation.is_forecast.is_(True)),
                func.bool_or(Observation.is_simulated, type_=Boolean),
            ).group_by(Observation.source)
        ).all()
        stored = {row[0]: (row[1], row[2], bool(row[3])) for row in per_source}
    except SQLAlchemyError:
        logger.exception("status check could not query observations")
        db.rollback()
    # The names the worker writes. The API cannot see a worker's --scenario flag, only
    # MOCK_SCENARIO.
    configured = list(source_names(settings.ingest_adapter_names, scenario=settings.mock_scenario))
    names = configured + sorted(set(stored) - set(configured))
    sources = []
    for name in names:
        row = stored.get(name)
        observed = _utc(row[0]) if row is not None else None
        issued = _utc(row[1]) if row is not None else None
        observed_stale = None if observed is None else _is_stale(observed, now, threshold)
        forecast_stale = None if issued is None else _is_stale(issued, now, threshold)
        kinds = [k for k in (observed_stale, forecast_stale) if k is not None]
        sources.append(
            SourceStatus(
                source=name,
                configured=name in configured,
                computed_at=max(
                    (moment for moment in (observed, issued) if moment is not None),
                    default=now.astimezone(UTC),
                ),
                latest_observed_at=observed,
                latest_forecast_issued_at=issued,
                observed_is_stale=observed_stale,
                forecast_is_stale=forecast_stale,
                is_stale=not kinds or any(kinds),
                is_simulated=row[2] if row is not None else False,
            )
        )

    areas: list[AreaStatus] = []
    try:
        rows = db.execute(
            select(Area.id, Area.name_th, RiskScore)
            .outerjoin(
                RiskScore,
                (RiskScore.area_id == Area.id) & RiskScore.id.in_(risk_view.latest_score_ids()),
            )
            .order_by(Area.id)
        ).all()
        areas = [
            AreaStatus(
                area_id=area_id,
                name_th=name_th,
                computed_at=_utc(score.computed_at) if score is not None else now.astimezone(UTC),
                latest_computed_at=_utc(score.computed_at) if score is not None else None,
                # Same rule as /risk (app/services/risk_view.py); no score at all is stale too.
                is_stale=score is None or risk_view.is_stale(score, now, threshold),
                is_simulated=score.is_simulated if score is not None else False,
                stale_inputs=(
                    risk_view.stale_inputs(score.components) if score is not None else None
                ),
                missing_inputs=(
                    risk_view.missing_inputs(score.components) if score is not None else None
                ),
            )
            for area_id, name_th, score in rows
        ]
    except SQLAlchemyError:
        logger.exception("status check could not query areas/risk_score")
        db.rollback()
    status_items = [*sources, *areas]
    return StatusResponse(
        checked_at=now,
        stale_threshold_minutes=settings.stale_threshold_minutes,
        computed_at=max(
            (item.computed_at for item in status_items),
            default=now.astimezone(UTC),
        ),
        is_simulated=any(item.is_simulated for item in status_items),
        sources=sources,
        areas=areas,
    )
