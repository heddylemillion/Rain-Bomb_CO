"""GET /api/v1/areas and /api/v1/areas/{area_id}: tambon boundaries and parameters."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.api.deps import AreaIdPath, get_db
from app.models import Area
from app.schemas.areas import (
    AreaCollection,
    AreaDetail,
    AreaDetailProperties,
    AreaFeature,
    AreaProperties,
)
from app.schemas.common import ErrorResponse

router = APIRouter(prefix="/api/v1", tags=["areas"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorResponse}}


def _summary(area: Area) -> AreaProperties:
    return AreaProperties(
        area_id=area.id,
        name_th=area.name_th,
        district_th=area.district_th,
        province_th=area.province_th,
        is_simulated=area.is_simulated,
    )


@router.get("/areas", response_model=AreaCollection, summary="All areas as GeoJSON")
def list_areas(db: Annotated[Session, Depends(get_db)]) -> AreaCollection:
    """Every tambon with its boundary, for the map. Fixed data: no risk numbers here."""
    rows = db.execute(
        # The boundary is read once, as GeoJSON (not also as the mapped binary geometry).
        select(Area, func.ST_AsGeoJSON(Area.geom)).options(defer(Area.geom)).order_by(Area.id)
    ).all()
    return AreaCollection(
        type="FeatureCollection",
        features=[
            AreaFeature(
                type="Feature",
                id=area.id,
                geometry=json.loads(geometry),
                properties=_summary(area),
            )
            for area, geometry in rows
        ],
    )


@router.get(
    "/areas/{area_id}",
    response_model=AreaDetail,
    responses=_NOT_FOUND,
    summary="One area with its parameters",
)
def get_area(area_id: AreaIdPath, db: Annotated[Session, Depends(get_db)]) -> AreaDetail:
    """A tambon's boundary and the fixed parameters the Risk Engine uses."""
    row = db.execute(
        select(Area, func.ST_AsGeoJSON(Area.geom))
        .options(defer(Area.geom))
        .where(Area.id == area_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"area {area_id} not found")
    area, geometry = row
    return AreaDetail(
        type="Feature",
        id=area.id,
        geometry=json.loads(geometry),
        properties=AreaDetailProperties(
            **_summary(area).model_dump(),
            cn=area.cn,
            soil_group=area.soil_group,
            elevation_pctile=area.elevation_pctile,
            drain_capacity_mm_hr=area.drain_capacity_mm_hr,
            bank_height_m=area.bank_height_m,
            exposure=area.exposure,
            tide_station_id=area.tide_station_id,
            canal_station_id=area.canal_station_id,
        ),
    )
