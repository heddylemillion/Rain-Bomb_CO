"""Alerts that are in force."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ActiveAlert(BaseModel):
    """A warning that has been sent and not yet withdrawn."""

    id: int
    area_id: int
    name_th: str
    tier: Literal["medium", "high"] = Field(description="medium: advance, high: urgent")
    message_th: str = Field(description="Message from the reviewed action templates")
    created_at: datetime
    sent_at: datetime | None
    risk_score_id: int = Field(description="The score the alert was raised on")
    computed_at: datetime = Field(description="When that score was computed")
    is_simulated: bool = Field(description="That score was built from simulated data")
    is_stale: bool = Field(description="That score is stale (same rule as /risk)")


class ActiveAlerts(BaseModel):
    checked_at: datetime
    items: list[ActiveAlert] = Field(description="Newest first")
