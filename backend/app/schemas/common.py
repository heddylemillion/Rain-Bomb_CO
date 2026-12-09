"""Schemas shared by several endpoints."""

from typing import Literal

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Body of an error response (404 and the like)."""

    detail: str = Field(description="What went wrong, in English")


# A GeoJSON position: [longitude, latitude] in WGS 84 degrees.
Position = list[float]


class MultiPolygon(BaseModel):
    """GeoJSON MultiPolygon in WGS 84 (EPSG:4326), longitude first."""

    type: Literal["MultiPolygon"]
    coordinates: list[list[list[Position]]]
