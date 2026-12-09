"""Shared helpers for the alert tests: rows to start from, settings and a fake push sender."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models import Alert, PushSubscription, RiskScore
from app.services.alerts.dispatcher import DeliverySettings
from app.services.alerts.policy import PolicySettings
from app.services.alerts.webpush import Outcome, PushResult, PushTarget, Urgency

NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)

# A real P-256 public key and auth secret, as PushSubscription.toJSON() gives them.
P256DH = "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
AUTH = "90JfksiTGKEQ8Ew6nsQOdQ"

ALLOWED_HOSTS = ("fcm.googleapis.com", "web.push.apple.com", "*.notify.windows.com")


def endpoint(name: str, host: str = "fcm.googleapis.com") -> str:
    return f"https://{host}/fcm/send/{name}"


def policy_settings(**overrides: Any) -> PolicySettings:
    values: dict[str, Any] = {
        "medium_min": 40,
        "high_min": 70,
        "cooldown": timedelta(minutes=60),
        "hysteresis_points": 5,
        "urgent_requires_approval": True,
        "ack_resend": timedelta(minutes=10),
        "max_resends": 3,
    }
    values.update(overrides)
    return PolicySettings(**values)


def delivery_settings(**overrides: Any) -> DeliverySettings:
    values: dict[str, Any] = {
        "policy": policy_settings(),
        "ttl_seconds": 3600,
        "allowed_hosts": ALLOWED_HOSTS,
    }
    values.update(overrides)
    return DeliverySettings(**values)


def add_subscription(
    session: Session, name: str, area_ids: list[int], host: str = "fcm.googleapis.com"
) -> PushSubscription:
    subscription = PushSubscription(
        endpoint=endpoint(name, host), p256dh=P256DH, auth=AUTH, area_ids=area_ids
    )
    session.add(subscription)
    session.commit()
    return subscription


def add_score(
    session: Session,
    area_id: int,
    *,
    score: int = 85,
    tier: str = "high",
    computed_at: datetime = NOW,
    is_simulated: bool = True,
    components: dict[str, Any] | None = None,
) -> RiskScore:
    row = RiskScore(
        area_id=area_id,
        computed_at=computed_at,
        valid_for=computed_at,
        score=score,
        tier=tier,
        components=components if components is not None else {"missing_inputs": []},
        compound_flag=False,
        engine_version="rules-test",
        data_version="obs-test",
        is_simulated=is_simulated,
    )
    session.add(row)
    session.commit()
    return row


def add_alert(
    session: Session,
    score: RiskScore,
    *,
    tier: str | None = None,
    status: str = "sent",
    created_at: datetime = NOW,
    sent_at: datetime | None = NOW,
    message: str = "message body",
) -> Alert:
    alert = Alert(
        area_id=score.area_id,
        risk_score_id=score.id,
        tier=tier or score.tier,
        message_th=message,
        status=status,
        created_at=created_at,
        sent_at=sent_at if status != "pending_review" else None,
    )
    session.add(alert)
    session.commit()
    return alert


@dataclass
class SentPush:
    endpoint: str
    payload: dict[str, Any]
    urgency: Urgency
    ttl: int
    topic: str | None
    size: int


@dataclass
class FakeSender:
    """Records every push and answers with `outcomes[endpoint]` (default: sent)."""

    outcomes: dict[str, Outcome] = field(default_factory=dict)
    status_codes: dict[Outcome, int] = field(
        default_factory=lambda: {"sent": 201, "failed": 500, "gone": 410}
    )
    calls: list[SentPush] = field(default_factory=list)

    def send(
        self, target: PushTarget, payload: str, *, urgency: Urgency, ttl: int, topic: str | None
    ) -> PushResult:
        self.calls.append(
            SentPush(
                target.endpoint,
                json.loads(payload),
                urgency,
                ttl,
                topic,
                len(payload.encode("utf-8")),
            )
        )
        outcome = self.outcomes.get(target.endpoint, "sent")
        return PushResult(outcome, self.status_codes[outcome])

    def endpoints(self) -> list[str]:
        return [call.endpoint for call in self.calls]
