from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ResponseMeta

ComponentName = Literal[
    "database", "scheduler", "rain_data", "llm", "push", "rate_limit_store"
]
ComponentDetail = Literal[
    "healthy",
    "stale",
    "unreachable",
    "not_checked",
    "not_configured",
    "failed",
    "provider_error",
    "dispatch_error",
]


class ComponentHealthStatus(BaseModel):
    """Safe, cached status for one named system component."""

    status: Literal["ok", "degraded", "down"]
    detail: ComponentDetail
    checked_at: datetime


class SourceStatus(ResponseMeta):
    """Freshness of one data source."""

    source: str = Field(description="Adapter name, as in observation.source")
    configured: bool = Field(
        description="Written by an adapter in INGEST_ADAPTERS under MOCK_SCENARIO "
        "(the mock writes mock_<scenario> during a drill)"
    )
    latest_observed_at: datetime | None = Field(description="Newest observed value")
    latest_forecast_issued_at: datetime | None = Field(description="Newest forecast issue")
    observed_is_stale: bool | None = Field(
        description="Newest observed value older than STALE_THRESHOLD_MINUTES; null if the "
        "source has never provided observed values"
    )
    forecast_is_stale: bool | None = Field(
        description="Newest forecast issue older than STALE_THRESHOLD_MINUTES; null if the "
        "source has never provided forecasts"
    )
    is_stale: bool = Field(
        description="No data at all, or any kind of data it provides (observed or forecast) "
        "is stale"
    )
    is_simulated: bool = Field(
        description="The source has stored simulated data", examples=[True, False]
    )


class AreaStatus(ResponseMeta):
    """Freshness of one area's risk score."""

    area_id: int
    name_th: str
    latest_computed_at: datetime | None = Field(description="When its latest score was computed")
    is_stale: bool = Field(
        description="Show 'ข้อมูลล่าช้า' (same rule as /risk): no score, the latest score is "
        "older than STALE_THRESHOLD_MINUTES, or some of its inputs were stale"
    )
    is_simulated: bool = Field(description="Latest score is simulated", examples=[True, False])
    stale_inputs: list[str] | None = Field(
        description="Inputs of the latest score whose data was too old; null if no score"
    )
    missing_inputs: list[str] | None = Field(
        description="Inputs of the latest score that were missing, stale or rejected (scored "
        "with a fallback): 'ข้อมูลไม่ครบ'; empty when all were live; null if no score"
    )


class StatusResponse(ResponseMeta):
    """System component health and freshness of each source and area's score."""

    mode: Literal["ok", "degraded", "down"]
    components: dict[ComponentName, ComponentHealthStatus]
    data_as_of: datetime | None
    checked_at: datetime
    stale_threshold_minutes: int
    sources: list[SourceStatus]
    areas: list[AreaStatus]
