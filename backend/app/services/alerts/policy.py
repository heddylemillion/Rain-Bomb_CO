"""Alert policy (CLAUDE.md section 7, docs/adr/007-alerts-and-push.md): pure decisions.

No database, no clock, no settings lookup: the caller passes everything in, so every rule
is tested on its own (tests/alerts/test_alert_policy.py).

The area's current tier is the highest tier among its alerts in force (sent or waiting for
review), or "low" when there are none. For each new risk score:

- Hysteresis: a tier never waits to go up, but it only comes down once the score is at
  least `hysteresis_points` below that tier's lower threshold (thresholds from
  risk_weights.yaml). A drop goes one tier at a time while that holds.
- Expiry: alerts in force above the tier after hysteresis expire.
- Raising: an alert of the score's own tier is raised when the tier after hysteresis is that
  tier, no alert of that tier is in force, and none was created within the cooldown (per
  area, per tier, whatever happened to it since). An alert is never raised above the tier
  the Risk Engine gave the score: hysteresis only keeps alerts alive.
- Review: a high alert waits for approval when `urgent_requires_approval`; a medium alert
  waits when the data behind the score is doubtful (any stale input, or
  REVIEW_MISSING_INPUTS_MIN or more inputs on fallback values).
- Resend (`delivery_due`): an urgent alert goes out again to each subscription that has
  not acknowledged it, every `ack_resend`, at most `max_resends` times. A failed attempt
  is retried on the next run and counts against the same limit. Medium alerts are never
  resent.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.services.risk_engine.types import Tier

AlertTier = Literal["medium", "high"]
AlertStatus = Literal[
    "pending", "acknowledged", "expired", "pending_review", "sent", "cancelled"
]
NewAlertStatus = Literal["pending_review", "sent"]
DeliveryStatus = Literal["sent", "failed", "gone"]
ReviewReason = Literal["approval_required", "stale_inputs", "missing_inputs"]

# Statuses of an alert that is still in force: it sets the area's current tier.
IN_FORCE: tuple[AlertStatus, ...] = ("pending_review", "sent")

# ASSUMPTION: with every feed down the fallbacks alone score both sample tambons "medium"
# (docs/RISK_METHOD.md section 6). A medium alert on a score with this many inputs on
# fallback values waits for a person instead of going out. 3 lets an area without a tide
# station (2 inputs always missing) alert normally. To be reviewed with the hydrologist.
REVIEW_MISSING_INPUTS_MIN = 3

_RANK: dict[Tier, int] = {"low": 0, "medium": 1, "high": 2}
_BELOW: dict[Tier, Tier] = {"high": "medium", "medium": "low"}


@dataclass(frozen=True)
class PolicySettings:
    """The policy's parameters: tier thresholds from risk_weights.yaml, the rest from .env."""

    medium_min: int
    high_min: int
    cooldown: timedelta
    hysteresis_points: int
    urgent_requires_approval: bool
    ack_resend: timedelta
    max_resends: int

    def __post_init__(self) -> None:
        if self.medium_min >= self.high_min:
            raise ValueError("medium_min must be below high_min")
        if self.hysteresis_points < 0:
            raise ValueError("hysteresis_points must not be negative")
        if self.cooldown < timedelta(0):
            raise ValueError("cooldown must not be negative")
        if self.ack_resend <= timedelta(0):
            raise ValueError("ack_resend must be positive")
        if self.max_resends < 0:
            raise ValueError("max_resends must not be negative")


@dataclass(frozen=True)
class ScoreFacts:
    """What the policy needs from a stored risk score."""

    score: int
    tier: Tier
    # Does not change any decision (drills must exercise the real path); the label goes
    # into the messages instead.
    is_simulated: bool
    stale_inputs: tuple[str, ...] = ()
    missing_inputs: tuple[str, ...] = ()


@dataclass(frozen=True)
class AlertFacts:
    """One of the area's alerts: those in force and those created within the cooldown."""

    id: int
    tier: AlertTier
    status: AlertStatus
    created_at: datetime


@dataclass(frozen=True)
class NewAlert:
    tier: AlertTier
    status: NewAlertStatus
    # Why it waits for a person; empty when it is sent directly.
    review_reasons: tuple[ReviewReason, ...]


@dataclass(frozen=True)
class Decision:
    # The area's tier after hysteresis.
    tier: Tier
    raise_alert: NewAlert | None
    # Alerts in force above `tier`, in the order they were given.
    expire_ids: tuple[int, ...]
    # The score's own tier is below `tier`: hysteresis kept the area up.
    held_by_hysteresis: bool
    # An alert of this tier would have been raised but for the cooldown (for the log).
    suppressed_by_cooldown: AlertTier | None


def current_tier(alerts: Sequence[AlertFacts]) -> Tier:
    """The highest tier among alerts in force, or "low"."""
    tiers: list[Tier] = [a.tier for a in alerts if a.status in IN_FORCE]
    return max(tiers, key=_RANK.__getitem__, default="low")


def _lower_threshold(tier: Tier, settings: PolicySettings) -> int:
    return settings.high_min if tier == "high" else settings.medium_min


def tier_after_hysteresis(current: Tier, score: ScoreFacts, settings: PolicySettings) -> Tier:
    """Up at once; down one tier at a time, each only `hysteresis_points` below its threshold."""
    if _RANK[score.tier] >= _RANK[current]:
        return score.tier
    tier = current
    while _RANK[tier] > _RANK[score.tier]:
        if score.score > _lower_threshold(tier, settings) - settings.hysteresis_points:
            break
        tier = _BELOW[tier]
    return tier


def review_reasons(
    tier: AlertTier, score: ScoreFacts, settings: PolicySettings
) -> tuple[ReviewReason, ...]:
    reasons: list[ReviewReason] = []
    if tier == "high":
        if settings.urgent_requires_approval:
            reasons.append("approval_required")
        return tuple(reasons)
    if score.stale_inputs:
        reasons.append("stale_inputs")
    if len(score.missing_inputs) >= REVIEW_MISSING_INPUTS_MIN:
        reasons.append("missing_inputs")
    return tuple(reasons)


def _in_cooldown(
    tier: AlertTier, alerts: Sequence[AlertFacts], now: datetime, settings: PolicySettings
) -> bool:
    return any(a.tier == tier and now - a.created_at < settings.cooldown for a in alerts)


def decide(
    score: ScoreFacts,
    alerts: Sequence[AlertFacts],
    *,
    now: datetime,
    settings: PolicySettings,
) -> Decision:
    """What to do with an area's alerts now that `score` has been stored."""
    current = current_tier(alerts)
    tier = tier_after_hysteresis(current, score, settings)
    expire_ids = tuple(a.id for a in alerts if a.status in IN_FORCE and _RANK[a.tier] > _RANK[tier])

    new_alert: NewAlert | None = None
    suppressed: AlertTier | None = None
    own = score.tier
    if own != "low" and own == tier:
        already_in_force = any(a.status in IN_FORCE and a.tier == own for a in alerts)
        if already_in_force:
            pass
        elif _in_cooldown(own, alerts, now, settings):
            suppressed = own
        else:
            reasons = review_reasons(own, score, settings)
            status: NewAlertStatus = "pending_review" if reasons else "sent"
            new_alert = NewAlert(tier=own, status=status, review_reasons=reasons)

    return Decision(
        tier=tier,
        raise_alert=new_alert,
        expire_ids=expire_ids,
        held_by_hysteresis=_RANK[tier] > _RANK[own],
        suppressed_by_cooldown=suppressed,
    )


def delivery_due(
    *,
    tier: AlertTier,
    attempts: int,
    last_status: DeliveryStatus | None,
    last_sent_at: datetime | None,
    acked: bool,
    now: datetime,
    settings: PolicySettings,
) -> bool:
    """Should a sent alert be pushed to one subscription now?

    `attempts` counts every push tried for this alert and subscription, failed ones
    included; `last_status` and `last_sent_at` describe the latest (None: never tried).
    """
    if acked or last_status == "gone":
        return False
    if attempts == 0 or last_sent_at is None:
        return True
    if attempts >= 1 + settings.max_resends:
        return False
    if last_status == "failed":
        return True
    return tier == "high" and now - last_sent_at >= settings.ack_resend
