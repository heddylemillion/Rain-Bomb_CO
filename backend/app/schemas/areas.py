"""Areas (tambons) as GeoJSON: the map's boundaries and each area's fixed parameters."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import MultiPolygon, ResponseMeta


class AreaProperties(ResponseMeta):
    computed_at: datetime = Field(examples=["2026-12-12T08:30:00Z"])
    area_id: int = Field(description="Tambon code (same as the feature id)")
    name_th: str
    district_th: str
    province_th: str
    is_simulated: bool = Field(
        description="Invented sample data, not a real tambon", examples=[True, False]
    )


class AreaDetailProperties(AreaProperties):
    cn: float = Field(description="SCS Curve Number")
    soil_group: Literal["A", "B", "C", "D"] = Field(description="Hydrologic soil group")
    elevation_pctile: float = Field(description="Elevation percentile, 0 = lowest")
    drain_capacity_mm_hr: float = Field(description="Drainage capacity (mm/hr)")
    bank_height_m: float = Field(description="Canal bank height (m)")
    exposure: float = Field(description="Vulnerability of the area, 0-1")
    tide_station_id: str | None = Field(description="Nearest tide station, if known")
    canal_station_id: str | None = Field(description="Nearest canal gauge, if known")


class AreaFeature(ResponseMeta):
    """One area as a GeoJSON Feature."""

    computed_at: datetime = Field(examples=["2026-12-12T08:30:00Z"])
    type: Literal["Feature"]
    id: int
    geometry: MultiPolygon
    properties: AreaProperties


class AreaCollection(ResponseMeta):
    """Every area as a GeoJSON FeatureCollection (ready for MapLibre)."""

    type: Literal["FeatureCollection"]
    features: list[AreaFeature]


class AreaDetail(AreaFeature):
    """One area as a GeoJSON Feature, with its parameters."""

    properties: AreaDetailProperties
