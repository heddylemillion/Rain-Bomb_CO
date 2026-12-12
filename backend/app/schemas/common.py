"""Schemas shared by several endpoints."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ResponseMeta(BaseModel):
    """Provenance shared by JSON responses that contain application data."""

    computed_at: datetime = Field(
        description="UTC timestamp associated with this data; risk uses the stored score time",
        examples=["2026-12-12T08:30:00Z"],
    )
    is_simulated: bool = Field(
        description="True when the represented data is simulated",
        examples=[True, False],
    )


class ErrorResponse(BaseModel):
    """Body of an error response (404 and the like)."""

    detail: str = Field(description="What went wrong, in English")


# A GeoJSON position: [longitude, latitude] in WGS 84 degrees.
Position = list[float]


class MultiPolygon(BaseModel):
    """GeoJSON MultiPolygon in WGS 84 (EPSG:4326), longitude first."""

    type: Literal["MultiPolygon"]
    coordinates: list[list[list[Position]]]
