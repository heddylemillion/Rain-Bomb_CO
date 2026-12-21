"""Community flood reports and the public/ML-facing CSV fields."""

from datetime import datetime

from app.schemas.common import ResponseMeta


class CommunityReportResponse(ResponseMeta):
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


class AdminReportList(ResponseMeta):
    items: list[AdminReportItem]
