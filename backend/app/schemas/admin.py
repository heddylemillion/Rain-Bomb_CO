"""Schemas for JWT admin login, alert review and metrics."""

from typing import Literal

from pydantic import BaseModel, Field


class AdminLoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=8, max_length=1024)


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    email: str
    role: str


class AdminAlertAction(BaseModel):
    pass


class AdminActionResponse(BaseModel):
    id: int
    status: str | None = None
    approved_by: int | None = None
    verified: bool | None = None


class AdminMetrics(BaseModel):
    report_count: int
    verified_report_count: int
    flooded_report_count: int
    not_flooded_report_count: int
    hit_rate: float
    false_alarm_rate: float
    ack_rate: float
    average_ack_minutes: float | None
