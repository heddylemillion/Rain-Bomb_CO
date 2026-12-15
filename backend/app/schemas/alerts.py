"""Alerts that are in force, and acknowledging one."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ResponseMeta


class ActiveAlert(ResponseMeta):
    """A warning that has been sent and not yet withdrawn."""

    id: int
    area_id: int
    name_th: str
    tier: Literal["medium", "high"] = Field(description="medium: advance, high: urgent")
    message_th: str = Field(description="Message from the reviewed action templates")
    created_at: datetime
    sent_at: datetime | None
    risk_score_id: int = Field(description="The score the alert was raised on")
    computed_at: datetime = Field(
        description="When that score was computed", examples=["2026-12-12T08:30:00Z"]
    )
    is_simulated: bool = Field(
        description="That score was built from simulated data", examples=[True, False]
    )
    is_stale: bool = Field(description="That score is stale (same rule as /risk)")
    actions_th: list[str] = Field(
        description="Preparation checklist for this tier, from the reviewed action templates"
    )


class ActiveAlerts(ResponseMeta):
    checked_at: datetime
    items: list[ActiveAlert] = Field(description="Newest first")


class AckRequest(BaseModel):
    endpoint: str | None = Field(
        default=None,
        max_length=2048,
        description="This device's push subscription endpoint, if it has one. Only then is "
        "the acknowledgement recorded (and resends to it stop).",
    )


class AckResponse(ResponseMeta):
    alert_id: int
    recorded: bool = Field(
        description="An acknowledgement is stored for this device's subscription (now or "
        "earlier). False without a known subscription: remember it on the device."
    )
    acked_at: datetime | None = Field(description="When it was first recorded")
