"""/api/v1/alerts: warnings currently in force, and acknowledging one."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.deps import AreaIdQuery, get_db, get_now
from app.core.config import get_settings
from app.models import Alert, AlertAck, Area, PushSubscription, RiskScore
from app.schemas.alerts import AckRequest, AckResponse, ActiveAlert, ActiveAlerts
from app.schemas.common import ErrorResponse
from app.services import risk_view
from app.services.alerts.templates_th import TemplateError, get_templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])

# alert.id is an 8-byte integer column: anything outside it is a 422, not a database error.
AlertIdPath = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807, description="Alert id")]
_NOT_ACTIVE: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "No such alert, or it is not in force"}
}


@router.get("/active", response_model=ActiveAlerts, summary="Alerts currently in force")
def list_active_alerts(
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    area_id: AreaIdQuery = None,
) -> ActiveAlerts:
    """Alerts with status `sent`, newest first. An alert leaves this list when the area's
    tier drops (with hysteresis) or a person cancels it; one waiting for review is not in
    it yet. Each carries the preparation checklist for its tier."""
    threshold = timedelta(minutes=get_settings().stale_threshold_minutes)
    try:
        templates = get_templates()
    except TemplateError:
        # The alerts themselves matter more than their checklist: list them without it.
        logger.exception("action templates unusable: alerts are listed without actions_th")
        templates = None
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
            # CHECK constraint: an alert's tier is medium or high.
            actions_th=list(templates.actions(alert.tier)) if templates else [],  # type: ignore[arg-type]
        )
        for alert, name_th, score in db.execute(query).all()
    ]
    return ActiveAlerts(
        checked_at=now,
        computed_at=max((item.computed_at for item in items), default=now.astimezone(UTC)),
        is_simulated=any(item.is_simulated for item in items),
        items=items,
    )


@router.post(
    "/{alert_id}/ack",
    response_model=AckResponse,
    summary="Acknowledge an alert on this device",
    responses=_NOT_ACTIVE,
)
def ack_alert(
    alert_id: AlertIdPath,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    request: Annotated[AckRequest | None, Body()] = None,
) -> AckResponse:
    """Stops the resends of an urgent alert to this device's push subscription (given by
    its endpoint). Safe to repeat. Without a known subscription nothing is stored
    (`recorded` false): the page remembers the acknowledgement on the device. 404 when the
    alert does not exist or is no longer in force (hide it then)."""
    alert_data = db.execute(
        select(Alert.status, RiskScore.computed_at, RiskScore.is_simulated)
        .join(RiskScore, RiskScore.id == Alert.risk_score_id)
        .where(Alert.id == alert_id)
    ).one_or_none()
    if alert_data is None or alert_data.status != "sent":
        raise HTTPException(status_code=404, detail=f"alert {alert_id} is not active")
    _, score_computed_at, score_is_simulated = alert_data
    endpoint = request.endpoint if request is not None else None
    subscription_id = (
        db.scalar(select(PushSubscription.id).where(PushSubscription.endpoint == endpoint))
        if endpoint
        else None
    )
    if subscription_id is None:
        return AckResponse(
            alert_id=alert_id,
            recorded=False,
            acked_at=None,
            computed_at=score_computed_at.astimezone(UTC),
            is_simulated=score_is_simulated,
        )
    db.execute(
        insert(AlertAck)
        .values(alert_id=alert_id, subscription_id=subscription_id, acked_at=now)
        .on_conflict_do_nothing(index_elements=[AlertAck.alert_id, AlertAck.subscription_id])
    )
    db.commit()
    acked_at = db.scalar(
        select(AlertAck.acked_at).where(
            AlertAck.alert_id == alert_id, AlertAck.subscription_id == subscription_id
        )
    )
    return AckResponse(
        alert_id=alert_id,
        recorded=True,
        acked_at=acked_at.astimezone(UTC) if acked_at is not None else None,
        computed_at=score_computed_at.astimezone(UTC),
        is_simulated=score_is_simulated,
    )
