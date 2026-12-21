"""Public community flood reports. No name or phone is collected."""

import secrets
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.rate_limit import enforce_rate_limit
from app.models import Alert, Area, CommunityReport
from app.schemas.common import ErrorResponse
from app.schemas.reports import CommunityReportResponse

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])
MAX_PHOTO_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}


@router.post(
    "",
    response_model=CommunityReportResponse,
    responses={429: {"model": ErrorResponse}},
    summary="Submit a flood report",
)
async def create_report(
    http_request: Request,
    db: Annotated[Session, Depends(get_db)],
    area_id: Annotated[int, Form(ge=1, le=2_147_483_647)],
    flooded: Annotated[bool, Form()],
    depth_cm: Annotated[int | None, Form(ge=0, le=32767)] = None,
    lat: Annotated[float | None, Form(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Form(ge=-180, le=180)] = None,
    alert_id: Annotated[int | None, Form(ge=1)] = None,
    photo: Annotated[UploadFile | None, File()] = None,
) -> CommunityReportResponse:
    """Create one resident flood report, optionally linked to the latest alert."""
    settings = get_settings()
    enforce_rate_limit(
        "reports",
        http_request,
        max_requests=settings.report_rate_limit_requests,
        window_seconds=settings.report_rate_limit_window_seconds,
    )
    if (lat is None) != (lon is None):
        raise HTTPException(status_code=422, detail="lat and lon must be supplied together")

    if db.get(Area, area_id) is None:
        raise HTTPException(status_code=404, detail="area not found")

    if alert_id is not None:
        alert = db.get(Alert, alert_id)
        if (
            alert is None
            or alert.area_id != area_id
            or alert.status not in ("sent", "acknowledged")
        ):
            raise HTTPException(
                status_code=422,
                detail="alert_id must be an active alert for the selected area",
            )
    else:
        alert_id = db.scalar(
            select(Alert.id)
            .where(Alert.area_id == area_id, Alert.status.in_(("sent", "acknowledged")))
            .order_by(Alert.sent_at.desc().nulls_last(), Alert.id.desc())
            .limit(1)
        )

    photo_url: str | None = None
    photo_path: Path | None = None
    if photo is not None:
        if photo.content_type not in ALLOWED_TYPES:
            raise HTTPException(status_code=422, detail="photo must be JPEG, PNG or WebP")
        content = await photo.read(MAX_PHOTO_BYTES + 1)
        if len(content) > MAX_PHOTO_BYTES:
            raise HTTPException(status_code=422, detail="photo exceeds 5 MB")
        suffix = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
        }[photo.content_type]
        upload_dir = Path(get_settings().report_upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{secrets.token_hex(16)}{suffix}"
        photo_path = upload_dir / filename
        photo_path.write_bytes(content)
        photo_url = f"/uploads/{filename}"

    report = CommunityReport(
        area_id=area_id,
        alert_id=alert_id,
        flooded=flooded,
        depth_cm=depth_cm,
        photo_url=photo_url,
        lat=Decimal(str(round(lat, 3))) if lat is not None else None,
        lon=Decimal(str(round(lon, 3))) if lon is not None else None,
        verified=False,
    )
    db.add(report)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        if photo_path is not None:
            photo_path.unlink(missing_ok=True)
        raise
    db.refresh(report)
    return CommunityReportResponse(
        id=report.id,
        area_id=report.area_id,
        alert_id=report.alert_id,
        flooded=report.flooded,
        depth_cm=report.depth_cm,
        photo_url=report.photo_url,
        lat=float(report.lat) if report.lat is not None else None,
        lon=float(report.lon) if report.lon is not None else None,
        created_at=report.created_at,
        verified=report.verified,
        computed_at=report.created_at,
        is_simulated=False,
    )
