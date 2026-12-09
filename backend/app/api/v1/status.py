"""GET /api/v1/status: freshness of every data source and of every area's risk score."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import Boolean, false, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.config import get_settings
from app.models import Area, Observation, RiskScore
from app.schemas.status import AreaStatus, SourceStatus, StatusResponse
from app.services.ingestion.registry import source_names

router = APIRouter(prefix="/api/v1", tags=["status"])


def _utc(moment: datetime | None) -> datetime | None:
    return None if moment is None else moment.astimezone(UTC)


def _is_stale(moment: datetime | None, now: datetime, threshold: timedelta) -> bool:
    return moment is None or now - moment > threshold


@router.get("/status", response_model=StatusResponse)
def status(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> StatusResponse:
    """Freshness of each source and each area's latest score. Needs no login."""
    settings = get_settings()
    threshold = timedelta(minutes=settings.stale_threshold_minutes)

    per_source = db.execute(
        select(
            Observation.source,
            func.max(Observation.observed_at).filter(Observation.is_forecast.is_(False)),
            func.max(Observation.observed_at).filter(Observation.is_forecast.is_(True)),
            func.bool_or(Observation.is_simulated, type_=Boolean),
        ).group_by(Observation.source)
    ).all()
    stored = {row[0]: row for row in per_source}
    # The names the worker writes. The API cannot see a worker's --scenario flag, only
    # MOCK_SCENARIO.
    configured = list(source_names(settings.ingest_adapter_names, scenario=settings.mock_scenario))
    names = configured + sorted(set(stored) - set(configured))
    sources = []
    for name in names:
        row = stored.get(name)
        observed = _utc(row[1]) if row is not None else None
        issued = _utc(row[2]) if row is not None else None
        observed_stale = None if observed is None else _is_stale(observed, now, threshold)
        forecast_stale = None if issued is None else _is_stale(issued, now, threshold)
        kinds = [k for k in (observed_stale, forecast_stale) if k is not None]
        sources.append(
            SourceStatus(
                source=name,
                configured=name in configured,
                latest_observed_at=observed,
                latest_forecast_issued_at=issued,
                observed_is_stale=observed_stale,
                forecast_is_stale=forecast_stale,
                is_stale=not kinds or any(kinds),
                is_simulated=row[3] if row is not None else None,
            )
        )

    latest = (
        select(RiskScore.area_id, func.max(RiskScore.computed_at).label("computed_at"))
        .group_by(RiskScore.area_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Area.id,
            Area.name_th,
            latest.c.computed_at,
            RiskScore.is_simulated,
            RiskScore.components,
        )
        .outerjoin(latest, latest.c.area_id == Area.id)
        .outerjoin(
            RiskScore,
            (RiskScore.area_id == Area.id) & (RiskScore.computed_at == latest.c.computed_at),
        )
        # If two scores share the latest time, a simulated one comes first (safer label).
        .order_by(Area.id, RiskScore.is_simulated.is_(false()))
    ).all()
    areas: list[AreaStatus] = []
    for area_id, name_th, computed_at, is_simulated, components in rows:
        if areas and areas[-1].area_id == area_id:
            continue
        areas.append(
            AreaStatus(
                area_id=area_id,
                name_th=name_th,
                latest_computed_at=_utc(computed_at),
                is_stale=_is_stale(computed_at, now, threshold),
                is_simulated=is_simulated,
                missing_inputs=(
                    None if components is None else list(components.get("missing_inputs", []))
                ),
            )
        )
    return StatusResponse(
        checked_at=now,
        stale_threshold_minutes=settings.stale_threshold_minutes,
        sources=sources,
        areas=areas,
    )
