"""Schemas for JWT admin login, alert review and metrics."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ResponseMeta


class AdminLoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=8, max_length=1024)


class AdminLoginResponse(ResponseMeta):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    email: str
    role: str


class AdminAlertAction(BaseModel):
    pass


class AdminActionResponse(ResponseMeta):
    id: int
    status: str | None = None
    approved_by: int | None = None
    verified: bool | None = None


class AdminPendingAlert(ResponseMeta):
    id: int
    area_id: int
    risk_score_id: int
    tier: Literal["medium", "high"]
    message_th: str
    created_at: datetime


class AdminPendingAlerts(ResponseMeta):
    items: list[AdminPendingAlert]


class AdminMetrics(ResponseMeta):
    report_count: int
    verified_report_count: int
    flooded_report_count: int = Field(
        description="Verified flooded reports linked to an alert that was sent"
    )
    not_flooded_report_count: int = Field(
        description="Verified not-flooded reports linked to an alert that was sent"
    )
    hit_rate: float = Field(
        description="Share of linked verified reports that confirm flooding"
    )
    false_alarm_rate: float = Field(
        description="Share of linked verified reports that report no flooding"
    )
    ack_rate: float
    average_ack_minutes: float | None
