"""/api/v1/push: Web Push subscriptions and the test notification (docs/API.md).

No login: a subscription holds only the browser's push endpoint, its keys and the tambons
it follows (CLAUDE.md iron rule 8). Endpoints must point at an allowed push service
(PUSH_ENDPOINT_HOSTS), so the dispatcher cannot be made to call anything else.
"""

import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.config import get_settings
from app.models import Area, PushSubscription
from app.schemas.common import ErrorResponse
from app.schemas.push import (
    PushEndpointRequest,
    PushSubscribeRequest,
    PushSubscribeResponse,
    PushTestResponse,
    PushUnsubscribeResponse,
    VapidPublicKey,
)
from app.services.alerts.dispatcher import send_test
from app.services.alerts.subscriptions import InvalidSubscription, check_endpoint
from app.services.alerts.templates_th import get_templates
from app.services.alerts.webpush import (
    PushSender,
    VapidConfigError,
    VapidKeys,
    build_sender,
    load_vapid,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/push", tags=["push"])

PUSH_OFF = "push notifications are not configured on this server"
_PUSH_OFF_RESPONSE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "Web Push is not configured (no VAPID keys)"}
}


def get_vapid_keys() -> VapidKeys | None:
    """The configured VAPID keys, or None when push is off (unusable keys are logged)."""
    try:
        return load_vapid(get_settings())
    except VapidConfigError as error:
        logger.error("Web Push is off: %s", error)
        return None


def get_push_sender() -> PushSender | None:
    """The Web Push sender, or None when push is off. Tests replace it with a fake."""
    return build_sender(get_settings())


def _invalid(field: str, message: str) -> HTTPException:
    """A 422 shaped like FastAPI's own validation errors."""
    return HTTPException(
        status_code=422,
        detail=[{"loc": ["body", field], "msg": message, "type": "value_error"}],
    )


@router.get(
    "/vapid-public-key",
    response_model=VapidPublicKey,
    summary="Public key for PushManager.subscribe()",
    responses=_PUSH_OFF_RESPONSE,
)
def get_vapid_public_key(
    keys: Annotated[VapidKeys | None, Depends(get_vapid_keys)],
    now: Annotated[datetime, Depends(get_now)],
) -> VapidPublicKey:
    """The VAPID public key a browser passes as `applicationServerKey`. 503 when Web Push is
    not configured on the server (the page should say notifications are unavailable)."""
    if keys is None:
        raise HTTPException(status_code=503, detail=PUSH_OFF)
    return VapidPublicKey(
        public_key=keys.public_key,
        computed_at=now,
        is_simulated=False,
    )


@router.post(
    "/subscribe",
    response_model=PushSubscribeResponse,
    summary="Save a push subscription and the tambons it follows",
)
def subscribe_push(
    request: PushSubscribeRequest,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PushSubscribeResponse:
    """Create the subscription, or update its keys and tambons if the endpoint is already
    known. 422 for an endpoint that is not an https URL on an allowed push service,
    malformed keys, or tambon codes that do not exist."""
    try:
        check_endpoint(request.endpoint, get_settings().push_endpoint_host_patterns)
    except InvalidSubscription as error:
        raise _invalid("endpoint", str(error)) from None
    area_ids = sorted(set(request.area_ids))
    known = set(db.scalars(select(Area.id).where(Area.id.in_(area_ids))))
    unknown = [area_id for area_id in area_ids if area_id not in known]
    if unknown:
        raise _invalid("area_ids", f"unknown area id(s): {', '.join(map(str, unknown))}")
    existed = (
        db.scalar(select(PushSubscription.id).where(PushSubscription.endpoint == request.endpoint))
        is not None
    )
    statement = insert(PushSubscription).values(
        endpoint=request.endpoint,
        p256dh=request.keys.p256dh,
        auth=request.keys.auth,
        area_ids=area_ids,
        created_at=now,
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[PushSubscription.endpoint],
            set_={
                "p256dh": statement.excluded.p256dh,
                "auth": statement.excluded.auth,
                "area_ids": statement.excluded.area_ids,
            },
        )
    )
    db.commit()
    return PushSubscribeResponse(
        area_ids=area_ids,
        created=not existed,
        computed_at=now,
        is_simulated=False,
    )


@router.delete(
    "/subscribe",
    response_model=PushUnsubscribeResponse,
    summary="Delete a push subscription",
)
def unsubscribe_push(
    request: PushEndpointRequest,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PushUnsubscribeResponse:
    """Delete the subscription with this endpoint. Safe to repeat: `deleted` is false when
    there was none."""
    result = db.execute(
        delete(PushSubscription)
        .where(PushSubscription.endpoint == request.endpoint)
        .returning(PushSubscription.id)
    ).all()
    db.commit()
    return PushUnsubscribeResponse(
        deleted=bool(result),
        computed_at=now,
        is_simulated=False,
    )


@router.post(
    "/test",
    response_model=PushTestResponse,
    summary="Send a test notification to one subscription",
    responses={
        404: {"model": ErrorResponse, "description": "No subscription with this endpoint"},
        410: {"model": ErrorResponse, "description": "The push service dropped it; removed"},
        502: {"model": ErrorResponse, "description": "The push service refused the push"},
        **_PUSH_OFF_RESPONSE,
    },
)
def send_test_push(
    request: PushEndpointRequest,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    sender: Annotated[PushSender | None, Depends(get_push_sender)],
) -> PushTestResponse:
    """Push the test notification (Thai text from the action templates) to this
    subscription only, for the onboarding page. 410 means the subscription no longer
    exists at its push service and was removed: subscribe again."""
    if sender is None:
        raise HTTPException(status_code=503, detail=PUSH_OFF)
    subscription = db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == request.endpoint)
    )
    if subscription is None:
        raise HTTPException(status_code=404, detail="subscription not found: subscribe first")
    settings = get_settings()
    result = send_test(
        db,
        sender,
        subscription,
        now=now,
        ttl=settings.push_ttl_seconds,
        templates=get_templates(),
        allowed_hosts=settings.push_endpoint_host_patterns,
    )
    db.commit()
    if result.outcome == "gone":
        raise HTTPException(
            status_code=410,
            detail="the push service no longer knows this subscription; it was removed: "
            "subscribe again",
        )
    if result.outcome == "failed":
        reason = result.status_code or result.detail
        raise HTTPException(
            status_code=502, detail=f"the push service refused the test push ({reason})"
        )
    return PushTestResponse(sent_at=now, computed_at=now, is_simulated=False)
