"""Push sent alerts to the subscriptions that follow their area (CLAUDE.md section 7).

One `dispatch` run (the worker's every-minute job, or `python -m app.scripts.alerts
dispatch`) looks at every alert in force with status "sent" and, for each subscription whose
area_ids contain the alert's area, asks the policy whether a push is due
(policy.delivery_due): the first push, a retry after a failure, or a resend of an urgent
alert nobody acknowledged on that device. What happened is kept in alert_delivery, one row
per alert and subscription, committed after every push so a crash never repeats one.

- Urgent (high): Urgency high, requireInteraction; medium: Urgency normal.
- 404/410 from the push service: the subscription is deleted.
- Any other failure: recorded, retried on the next run, within the same attempt limit.
- An endpoint the allowlist no longer accepts is never contacted (recorded as failed).
- Without a sender (no VAPID keys) nothing is pushed and the run says so in the log.

Endpoints are secret capabilities: logs name the push service host and the subscription
id, never the URL.
"""

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Alert, AlertAck, AlertDelivery, Area, PushSubscription, RiskScore
from app.services.alerts.policy import AlertTier, DeliveryStatus, PolicySettings, delivery_due
from app.services.alerts.subscriptions import InvalidSubscription, check_endpoint, endpoint_host
from app.services.alerts.templates_th import ActionTemplates, Message
from app.services.alerts.webpush import PushResult, PushSender, PushTarget, Urgency

logger = logging.getLogger(__name__)

# Push services take about 4 KB of encrypted data, about 3.9 KB of plain text. Longer
# texts are cut (with an ellipsis) to stay well below that.
MAX_PAYLOAD_BYTES = 3500
_ELLIPSIS = "…"

URGENCY: dict[AlertTier, Urgency] = {"high": "high", "medium": "normal"}
# The test notification is sent like an urgent one, so it proves that path works.
TEST_URGENCY: Urgency = "high"
TEST_URL = "/onboarding"
TEST_TAG = "test"


@dataclass(frozen=True)
class DeliverySettings:
    # ack_resend and max_resends come from here.
    policy: PolicySettings
    ttl_seconds: int
    allowed_hosts: tuple[str, ...]


@dataclass
class DispatchReport:
    alerts: int = 0
    sent: int = 0
    failed: int = 0
    gone: int = 0
    # Alerts in force that were not pushed at all because Web Push is off.
    not_configured: int = 0


@dataclass(frozen=True)
class _AlertView:
    """What a push needs from an alert, read once (rows expire at every commit)."""

    id: int
    tier: AlertTier
    area_id: int
    area_name: str
    message_th: str
    score: int
    computed_at: datetime
    is_simulated: bool


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _encode(fields: dict[str, Any]) -> str:
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


def _cut(text: str, max_bytes: int) -> str:
    """`text` cut to at most `max_bytes` of UTF-8, ending in an ellipsis when cut."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    room = max(0, max_bytes - len(_ELLIPSIS.encode("utf-8")))
    return encoded[:room].decode("utf-8", errors="ignore") + _ELLIPSIS


def _fit(fields: dict[str, Any]) -> str:
    """The JSON payload, with body (then title) shortened until it fits."""
    for key in ("body", "title"):
        text = _encode(fields)
        excess = len(text.encode("utf-8")) - MAX_PAYLOAD_BYTES
        if excess <= 0:
            return text
        # JSON escaping can make the text longer than its characters: keep a margin.
        budget = len(str(fields[key]).encode("utf-8")) - excess - 64
        fields[key] = _cut(str(fields[key]), max(0, budget))
    text = _encode(fields)
    if len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:  # pragma: no cover - defensive
        raise ValueError("push payload does not fit even without title and body")
    return text


def _payload(view: _AlertView, attempt: int, templates: ActionTemplates) -> str:
    title = templates.alert_message(
        view.tier, area_name=view.area_name, computed_at=view.computed_at, score=view.score
    ).title
    message = templates.labelled(
        Message(title=title, body=view.message_th), is_simulated=view.is_simulated
    )
    return _fit(
        {
            "type": "alert",
            "alert_id": view.id,
            "area_id": view.area_id,
            "tier": view.tier,
            "title": message.title,
            "body": message.body,
            "tag": f"alert-{view.id}",
            "url": f"/alerts?alert={view.id}",
            "require_interaction": view.tier == "high",
            # A resend replaces the notification with the same tag and alerts again.
            "renotify": attempt > 1,
            "attempt": attempt,
            "is_simulated": view.is_simulated,
            "computed_at": _iso(view.computed_at),
        }
    )


def _view(alert: Alert, area_name: str, score: RiskScore) -> _AlertView:
    return _AlertView(
        id=alert.id,
        tier=alert.tier,  # type: ignore[arg-type]  # CHECK constraint: medium or high
        area_id=alert.area_id,
        area_name=area_name,
        message_th=alert.message_th,
        score=score.score,
        computed_at=score.computed_at,
        is_simulated=score.is_simulated,
    )


def alert_payload(
    alert: Alert, area_name: str, score: RiskScore, *, attempt: int, templates: ActionTemplates
) -> str:
    """The JSON a service worker receives for an alert (docs/API.md, "Push payload")."""
    return _payload(_view(alert, area_name, score), attempt, templates)


def notification_test_payload(sent_at: datetime, templates: ActionTemplates) -> str:
    message = templates.test_message(sent_at=sent_at)
    return _fit(
        {
            "type": "test",
            "title": message.title,
            "body": message.body,
            "tag": TEST_TAG,
            "url": TEST_URL,
            "require_interaction": False,
            "renotify": True,
            "sent_at": _iso(sent_at),
        }
    )


def _target(subscription: PushSubscription) -> PushTarget:
    return PushTarget(subscription.endpoint, subscription.p256dh, subscription.auth)


def _push(
    sender: PushSender,
    subscription_id: int,
    target: PushTarget,
    view: _AlertView,
    attempt: int,
    settings: DeliverySettings,
    templates: ActionTemplates,
) -> PushResult:
    try:
        check_endpoint(target.endpoint, settings.allowed_hosts)
    except InvalidSubscription as error:
        logger.warning(
            "alert %s not pushed to subscription %s: %s", view.id, subscription_id, error
        )
        return PushResult("failed", None, "endpoint not allowed")
    try:
        return sender.send(
            target,
            _payload(view, attempt, templates),
            urgency=URGENCY[view.tier],
            ttl=settings.ttl_seconds,
            topic=f"alert-{view.id}",
        )
    except Exception:
        logger.exception("push of alert %s to subscription %s crashed", view.id, subscription_id)
        return PushResult("failed", None, "exception")


def _record(
    session: Session, alert_id: int, subscription_id: int, result: PushResult, now: datetime
) -> None:
    """Count the attempt (an upsert: safe even if two dispatchers ever overlap)."""
    status: DeliveryStatus = result.outcome
    statement = insert(AlertDelivery).values(
        alert_id=alert_id,
        subscription_id=subscription_id,
        attempts=1,
        last_sent_at=now,
        last_status=status,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[AlertDelivery.alert_id, AlertDelivery.subscription_id],
            set_={
                "attempts": AlertDelivery.attempts + 1,
                "last_sent_at": statement.excluded.last_sent_at,
                "last_status": statement.excluded.last_status,
            },
        )
    )
    if status == "sent":
        session.execute(
            update(PushSubscription)
            .where(PushSubscription.id == subscription_id)
            .values(last_success_at=now)
        )
    elif status == "gone":
        # The delivery and acknowledgement rows keep their history (subscription_id NULL).
        session.execute(delete(PushSubscription).where(PushSubscription.id == subscription_id))


def _dispatch_alert(
    session: Session,
    sender: PushSender,
    view: _AlertView,
    *,
    now: datetime,
    settings: DeliverySettings,
    templates: ActionTemplates,
    report: DispatchReport,
    subscription_ids: set[int] | None,
) -> None:
    # Plain values, read once: rows expire at every commit and may be deleted meanwhile.
    subscription_query = select(
        PushSubscription.id,
        PushSubscription.endpoint,
        PushSubscription.p256dh,
        PushSubscription.auth,
    ).where(PushSubscription.area_ids.contains([view.area_id]))
    if subscription_ids is not None:
        subscription_query = subscription_query.where(
            PushSubscription.id.in_(subscription_ids)
        )
    subscriptions = session.execute(
        subscription_query
        # area_ids @> ARRAY[area]: served by the GIN index on area_ids.
        .order_by(PushSubscription.id)
    ).all()
    deliveries = {
        row.subscription_id: row
        for row in session.execute(
            select(
                AlertDelivery.subscription_id,
                AlertDelivery.attempts,
                AlertDelivery.last_status,
                AlertDelivery.last_sent_at,
            ).where(AlertDelivery.alert_id == view.id, AlertDelivery.subscription_id.is_not(None))
        )
    }
    acked = set(
        session.scalars(
            select(AlertAck.subscription_id).where(
                AlertAck.alert_id == view.id, AlertAck.subscription_id.is_not(None)
            )
        )
    )
    session.rollback()  # end the read; every push gets its own transaction
    for subscription_id, endpoint, p256dh, auth in subscriptions:
        delivery = deliveries.get(subscription_id)
        attempts = delivery.attempts if delivery else 0
        if not delivery_due(
            tier=view.tier,
            attempts=attempts,
            last_status=delivery.last_status if delivery else None,
            last_sent_at=delivery.last_sent_at if delivery else None,
            acked=subscription_id in acked,
            now=now,
            settings=settings.policy,
        ):
            continue
        attempt = attempts + 1
        target = PushTarget(endpoint, p256dh, auth)
        result = _push(sender, subscription_id, target, view, attempt, settings, templates)
        try:
            _record(session, view.id, subscription_id, result, now)
            session.commit()
        except Exception:
            session.rollback()
            logger.exception(
                "could not record the push of alert %s to subscription %s",
                view.id,
                subscription_id,
            )
        if result.outcome == "sent":
            report.sent += 1
        elif result.outcome == "gone":
            report.gone += 1
        else:
            report.failed += 1
        logger.info(
            "alert %s (%s) attempt %d to subscription %s at %s: %s%s",
            view.id,
            view.tier,
            attempt,
            subscription_id,
            endpoint_host(endpoint),
            result.outcome,
            f" ({result.status_code or result.detail})" if result.outcome != "sent" else "",
        )
        if result.outcome == "gone":
            logger.info("subscription %s is gone at its push service: deleted", subscription_id)


def dispatch(
    session: Session,
    sender: PushSender | None,
    *,
    now: datetime,
    settings: DeliverySettings,
    templates: ActionTemplates,
    alert_ids: set[int] | None = None,
    subscription_ids: set[int] | None = None,
) -> DispatchReport:
    """Push every sent alert to every subscription it is due for. Commits as it goes."""
    if now.utcoffset() is None:
        raise ValueError("now must carry a time zone")
    alert_query = (
        select(Alert, Area.name_th, RiskScore)
        .join(Area, Area.id == Alert.area_id)
        .join(RiskScore, RiskScore.id == Alert.risk_score_id)
        .where(Alert.status == "sent")
        # Urgent alerts first.
        .order_by(case((Alert.tier == "high", 0), else_=1), Alert.id)
    )
    if alert_ids is not None:
        alert_query = alert_query.where(Alert.id.in_(alert_ids))
    rows = session.execute(alert_query).all()
    views = [_view(alert, name, score) for alert, name, score in rows]
    session.rollback()  # end the read; every push gets its own transaction
    report = DispatchReport(alerts=len(views))
    if sender is None:
        if views:
            report.not_configured = len(views)
            logger.warning(
                "Web Push is off (VAPID keys not set or unusable): %d alert(s) in force are "
                "not pushed; see `python -m app.scripts.generate_vapid`",
                len(views),
            )
        return report
    for view in views:
        _dispatch_alert(
            session,
            sender,
            view,
            now=now,
            settings=settings,
            templates=templates,
            report=report,
            subscription_ids=subscription_ids,
        )
    if report.sent or report.failed or report.gone:
        logger.info(
            "dispatch done: %d pushed, %d failed, %d subscription(s) gone",
            report.sent,
            report.failed,
            report.gone,
        )
    return report


def send_test(
    session: Session,
    sender: PushSender,
    subscription: PushSubscription,
    *,
    now: datetime,
    ttl: int,
    templates: ActionTemplates,
    allowed_hosts: Iterable[str] | None = None,
) -> PushResult:
    """Push the test notification to one subscription. Flushes; the caller commits."""
    if allowed_hosts is not None:
        try:
            check_endpoint(subscription.endpoint, allowed_hosts)
        except InvalidSubscription:
            return PushResult("failed", None, "endpoint not allowed")
    try:
        result = sender.send(
            _target(subscription),
            notification_test_payload(now, templates),
            urgency=TEST_URGENCY,
            ttl=ttl,
            topic=TEST_TAG,
        )
    except Exception:
        logger.exception("test push to subscription %s crashed", subscription.id)
        result = PushResult("failed", None, "exception")
    if result.outcome == "sent":
        subscription.last_success_at = now
    elif result.outcome == "gone":
        session.delete(subscription)
    session.flush()
    return result
