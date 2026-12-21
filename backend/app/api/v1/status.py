"""GET /api/v1/status: freshness of every data source and of every area's risk score."""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from redis.exceptions import RedisError
from sqlalchemy import Boolean, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core import rate_limit
from app.core.config import get_settings
from app.models import Area, ComponentHealth, Observation, RiskScore
from app.models.component_health import HealthComponent
from app.schemas.status import (
    AreaStatus,
    ComponentDetail,
    ComponentHealthStatus,
    SourceStatus,
    StatusResponse,
)
from app.services import risk_view
from app.services.ingestion.registry import source_names

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["status"])


def _utc(moment: datetime | None) -> datetime | None:
    return None if moment is None else moment.astimezone(UTC)


def _is_stale(moment: datetime | None, now: datetime, threshold: timedelta) -> bool:
    return moment is None or now - moment > threshold


def _cached_component(
    records: Mapping[HealthComponent, ComponentHealth],
    name: HealthComponent,
    now: datetime,
    stale_after: timedelta,
    *,
    configured: bool = True,
) -> ComponentHealthStatus:
    record = records.get(name)
    if not configured:
        return ComponentHealthStatus(status="degraded", detail="not_configured", checked_at=now)
    if record is None:
        return ComponentHealthStatus(status="degraded", detail="not_checked", checked_at=now)
    checked_at = _utc(record.checked_at) or now
    status = record.status
    detail: ComponentDetail = record.detail
    if status == "ok" and _is_stale(checked_at, now, stale_after):
        status = "degraded"
        detail = "stale"
    return ComponentHealthStatus(status=status, detail=detail, checked_at=checked_at)


def _rate_limit_store_status(now: datetime) -> ComponentHealthStatus:
    settings = get_settings()
    checked_at = now.astimezone(UTC)
    if settings.chat_rate_limit_requests == 0 and settings.report_rate_limit_requests == 0:
        return ComponentHealthStatus(
            status="degraded", detail="not_configured", checked_at=checked_at
        )
    try:
        rate_limit.get_redis_client().ping()
    except (RedisError, OSError, ValueError):
        logger.warning(
            "rate-limit Redis health check failed",
            extra={"event": "rate_limit_store_unreachable"},
        )
        return ComponentHealthStatus(
            status="down", detail="unreachable", checked_at=checked_at
        )
    return ComponentHealthStatus(status="ok", detail="healthy", checked_at=checked_at)


@router.get(
    "/status",
    response_model=StatusResponse,
    responses={503: {"model": StatusResponse, "description": "Database is unavailable"}},
    summary="System health and freshness of sources and scores",
)
def get_status(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    response: Response,
) -> StatusResponse:
    """Freshness of each source and each area's latest score. Needs no login."""
    settings = get_settings()
    threshold = timedelta(minutes=settings.stale_threshold_minutes)
    health_threshold = timedelta(minutes=settings.scheduler_stale_minutes)
    rate_limit_store = _rate_limit_store_status(now)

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
        latest_rain = db.scalar(
            select(func.max(Observation.observed_at)).where(
                Observation.variable == "rain_mm",
                Observation.is_forecast.is_(False),
            )
        )
        health_records = {
            record.component: record for record in db.scalars(select(ComponentHealth)).all()
        }
        rows = db.execute(
            select(Area.id, Area.name_th, RiskScore)
            .outerjoin(
                RiskScore,
                (RiskScore.area_id == Area.id) & RiskScore.id.in_(risk_view.latest_score_ids()),
            )
            .order_by(Area.id)
        ).all()
    except SQLAlchemyError:
        logger.warning(
            "status check database query failed",
            extra={"event": "status_database_down"},
        )
        db.rollback()
        response.status_code = 503
        unavailable = ComponentHealthStatus(
            status="degraded", detail="not_checked", checked_at=now
        )
        return StatusResponse(
            mode="down",
            components={
                "database": ComponentHealthStatus(
                    status="down", detail="unreachable", checked_at=now
                ),
                "scheduler": unavailable,
                "rain_data": unavailable,
                "llm": unavailable,
                "push": unavailable,
                "rate_limit_store": rate_limit_store,
            },
            data_as_of=None,
            checked_at=now,
            stale_threshold_minutes=settings.stale_threshold_minutes,
            computed_at=now,
            is_simulated=False,
            sources=[],
            areas=[],
        )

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

    checked_at = now.astimezone(UTC)
    rain_is_stale = _is_stale(
        _utc(latest_rain), now, timedelta(minutes=settings.rain_data_stale_minutes)
    )
    components: dict[str, ComponentHealthStatus] = {
        "database": ComponentHealthStatus(status="ok", detail="healthy", checked_at=checked_at),
        "scheduler": _cached_component(
            health_records, "scheduler", checked_at, health_threshold
        ),
        "rain_data": ComponentHealthStatus(
            status="degraded" if rain_is_stale else "ok",
            detail="stale" if rain_is_stale else "healthy",
            checked_at=checked_at,
        ),
        "llm": _cached_component(
            health_records,
            "llm",
            checked_at,
            health_threshold,
            configured=bool(
                settings.openrouter_api_key.get_secret_value() and settings.openrouter_model.strip()
            ),
        ),
        "push": _cached_component(
            health_records,
            "push",
            checked_at,
            health_threshold,
            configured=bool(
                settings.vapid_public_key and settings.vapid_private_key.get_secret_value()
            ),
        ),
        "rate_limit_store": rate_limit_store,
    }
    mode = "degraded" if any(item.status != "ok" for item in components.values()) else "ok"
    status_items = [*sources, *areas]
    return StatusResponse(
        mode=mode,
        components=components,
        data_as_of=_utc(latest_rain),
        checked_at=checked_at,
        stale_threshold_minutes=settings.stale_threshold_minutes,
        computed_at=max(
            (item.computed_at for item in status_items),
            default=checked_at,
        ),
        is_simulated=any(item.is_simulated for item in status_items),
        sources=sources,
        areas=areas,
    )
