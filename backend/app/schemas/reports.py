"""Community flood reports and the public/ML-facing CSV fields."""

from datetime import datetime

from pydantic import BaseModel


class CommunityReportResponse(BaseModel):
    id: int
    area_id: int
    alert_id: int | None
    flooded: bool
    depth_cm: int | None
    photo_url: str | None
    lat: float | None
    lon: float | None
    created_at: datetime
    verified: bool


class AdminReportItem(CommunityReportResponse):
    pass


class AdminReportList(BaseModel):
    items: list[AdminReportItem]
