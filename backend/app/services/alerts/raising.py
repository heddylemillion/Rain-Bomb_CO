"""Apply the alert policy to an area after a new risk score: expire and raise alerts.

Called by the worker for every area it scores (app/workers/cycle.py). The decisions are
the pure policy's (policy.decide); this module only reads the rows it needs and writes the
outcome. The caller commits.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Alert, Area, RiskScore
from app.services import risk_view
from app.services.alerts.policy import (
    IN_FORCE,
    AlertFacts,
    Decision,
    PolicySettings,
    ScoreFacts,
    decide,
)
from app.services.alerts.templates_th import ActionTemplates


@dataclass(frozen=True)
class PolicyOutcome:
    decision: Decision
    raised: Alert | None
    expired: tuple[int, ...]


def score_facts(score: RiskScore) -> ScoreFacts:
    """What the policy reads from a stored score (staleness rule: services/risk_view.py)."""
    return ScoreFacts(
        score=score.score,
        tier=score.tier,  # type: ignore[arg-type]  # CHECK constraint: low, medium or high
        is_simulated=score.is_simulated,
        stale_inputs=tuple(risk_view.stale_inputs(score.components)),
        missing_inputs=tuple(risk_view.missing_inputs(score.components)),
    )


def apply_policy(
    session: Session,
    area: Area,
    score: RiskScore,
    *,
    now: datetime,
    settings: PolicySettings,
    templates: ActionTemplates,
) -> PolicyOutcome:
    """Expire and raise the area's alerts for the new `score`. Flushes; the caller commits."""
    # The alerts in force set the current tier; those created within the cooldown can hold
    # a new one back. Locked, so an approval running at the same time waits for this.
    rows = session.scalars(
        select(Alert)
        .where(
            Alert.area_id == area.id,
            or_(Alert.status.in_(IN_FORCE), Alert.created_at >= now - settings.cooldown),
        )
        .order_by(Alert.id)
        .with_for_update()
    ).all()
    facts = [
        AlertFacts(
            id=row.id,
            tier=row.tier,  # type: ignore[arg-type]  # CHECK constraint: medium or high
            status=row.status,  # type: ignore[arg-type]  # CHECK constraint
            created_at=row.created_at,
        )
        for row in rows
    ]
    decision = decide(score_facts(score), facts, now=now, settings=settings)

    for row in rows:
        if row.id in decision.expire_ids:
            row.status = "expired"

    raised: Alert | None = None
    if decision.raise_alert is not None:
        new = decision.raise_alert
        message = templates.alert_message(
            new.tier, area_name=area.name_th, computed_at=score.computed_at, score=score.score
        )
        raised = Alert(
            area_id=area.id,
            risk_score_id=score.id,
            tier=new.tier,
            message_th=message.body,
            status=new.status,
            created_at=now,
            sent_at=now if new.status == "sent" else None,
        )
        session.add(raised)
    session.flush()
    return PolicyOutcome(decision=decision, raised=raised, expired=decision.expire_ids)
