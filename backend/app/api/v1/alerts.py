"""GET /api/v1/alerts/active: warnings currently in force."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AreaIdQuery, get_db, get_now
from app.core.config import get_settings
from app.models import Alert, Area, RiskScore
from app.schemas.alerts import ActiveAlert, ActiveAlerts
from app.services import risk_view

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


@router.get("/active", response_model=ActiveAlerts, summary="Alerts currently in force")
def list_active_alerts(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    area_id: AreaIdQuery = None,
) -> ActiveAlerts:
    """Alerts with status `sent`, newest first. Expiry rules arrive with the alert policy
    (Phase 6); until then an alert stays active until its status changes."""
    threshold = timedelta(minutes=get_settings().stale_threshold_minutes)
    query = (
        select(Alert, Area.name_th, RiskScore)
        .join(Area, Area.id == Alert.area_id)
        .join(RiskScore, RiskScore.id == Alert.risk_score_id)
        .where(Alert.status == "sent")
        .order_by(Alert.sent_at.desc().nulls_last(), Alert.id.desc())
    )
    if area_id is not None:
        query = query.where(Alert.area_id == area_id)
    items = [
        ActiveAlert(
            id=alert.id,
            area_id=alert.area_id,
            name_th=name_th,
            tier=alert.tier,
            message_th=alert.message_th,
            created_at=alert.created_at.astimezone(UTC),
            sent_at=alert.sent_at.astimezone(UTC) if alert.sent_at is not None else None,
            risk_score_id=alert.risk_score_id,
            computed_at=score.computed_at.astimezone(UTC),
            is_simulated=score.is_simulated,
            is_stale=risk_view.is_stale(score, now, threshold),
        )
        for alert, name_th, score in db.execute(query).all()
    ]
    return ActiveAlerts(checked_at=now, items=items)
