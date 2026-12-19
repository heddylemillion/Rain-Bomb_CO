"""JWT-protected alert review, report verification and metrics."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_now
from app.core.security import create_access_token, require_admin, verify_password
from app.models import AdminUser, Alert, AlertAck, AlertDelivery, CommunityReport
from app.schemas.admin import (
    AdminActionResponse,
    AdminAlertAction,
    AdminLoginRequest,
    AdminLoginResponse,
    AdminMetrics,
)
from app.schemas.common import ErrorResponse
from app.schemas.reports import AdminReportItem, AdminReportList
from app.services.alerts.review import ReviewError, approve_alert, cancel_alert

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.post("/login", response_model=AdminLoginResponse, summary="Admin login")
def login(
    request: AdminLoginRequest, db: Annotated[Session, Depends(get_db)]
) -> AdminLoginResponse:
    """Verify an admin password and issue a short-lived bearer JWT."""
    admin = db.scalar(
        select(AdminUser).where(AdminUser.email == request.email.strip().lower())
    )
    if admin is None or not verify_password(request.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return AdminLoginResponse(
        access_token=create_access_token(admin), email=admin.email, role=admin.role
    )


@router.get("/alerts/pending", summary="Pending alert reviews")
def pending_alerts(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
) -> list[dict[str, object]]:
    """List urgent alerts waiting for human approval."""
    alerts = db.scalars(
        select(Alert).where(Alert.status == "pending_review").order_by(Alert.created_at.desc())
    ).all()
    return [
        {
            "id": alert.id,
            "area_id": alert.area_id,
            "risk_score_id": alert.risk_score_id,
            "tier": alert.tier,
            "message_th": alert.message_th,
            "created_at": alert.created_at,
        }
        for alert in alerts
    ]


@router.post(
    "/alerts/{alert_id}/approve",
    response_model=AdminActionResponse,
    summary="Approve alert",
    responses={
        404: {"model": ErrorResponse, "description": "Alert not found"},
        409: {"model": ErrorResponse, "description": "Alert cannot be approved"},
    },
)
def approve(
    alert_id: int,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    admin: Annotated[AdminUser, Depends(require_admin)],
    _action: Annotated[AdminAlertAction | None, Body()] = None,
) -> AdminActionResponse:
    """Move a pending-review alert to sent and record the approving admin."""
    try:
        alert = approve_alert(db, alert_id, now=now, approved_by=admin.id)
        db.commit()
    except ReviewError as error:
        if "not found" in str(error):
            raise HTTPException(status_code=404, detail=str(error)) from None
        raise HTTPException(status_code=409, detail=str(error)) from None
    return AdminActionResponse(
        id=alert.id, status=alert.status, approved_by=alert.approved_by
    )


@router.post(
    "/alerts/{alert_id}/cancel",
    response_model=AdminActionResponse,
    summary="Cancel alert",
    responses={
        404: {"model": ErrorResponse, "description": "Alert not found"},
        409: {"model": ErrorResponse, "description": "Alert cannot be cancelled"},
    },
)
def cancel(
    alert_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
    _action: Annotated[AdminAlertAction | None, Body()] = None,
) -> AdminActionResponse:
    """Cancel a pending or sent alert and remove it from active delivery."""
    try:
        alert = cancel_alert(db, alert_id)
        db.commit()
    except ReviewError as error:
        if "not found" in str(error):
            raise HTTPException(status_code=404, detail=str(error)) from None
        raise HTTPException(status_code=409, detail=str(error)) from None
    return AdminActionResponse(id=alert.id, status=alert.status)


@router.get("/reports", response_model=AdminReportList, summary="Community reports")
def reports(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
) -> AdminReportList:
    """List all community reports, newest first."""
    rows = db.scalars(select(CommunityReport).order_by(CommunityReport.created_at.desc())).all()
    return AdminReportList(
        items=[
            AdminReportItem(
                id=row.id,
                area_id=row.area_id,
                alert_id=row.alert_id,
                flooded=row.flooded,
                depth_cm=row.depth_cm,
                photo_url=row.photo_url,
                lat=float(row.lat) if row.lat is not None else None,
                lon=float(row.lon) if row.lon is not None else None,
                created_at=row.created_at,
                verified=row.verified,
            )
            for row in rows
        ]
    )


@router.post(
    "/reports/{report_id}/verify",
    response_model=AdminActionResponse,
    summary="Verify report",
    responses={404: {"model": ErrorResponse, "description": "Report not found"}},
)
def verify_report(
    report_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
    _action: Annotated[AdminAlertAction | None, Body()] = None,
) -> AdminActionResponse:
    """Mark one community report as verified for use as a label."""
    report = db.get(CommunityReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    report.verified = True
    db.commit()
    return AdminActionResponse(id=report.id, verified=True)


@router.get(
    "/reports/export",
    summary="Export verified report labels",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string"}}},
            "description": "Verified community labels in CSV format",
        }
    },
)
def export_reports(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
) -> StreamingResponse:
    """Download verified community reports as CSV labels."""
    import csv
    import io

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["id", "area_id", "alert_id", "flooded", "depth_cm", "lat", "lon", "created_at"]
    )
    rows = db.scalars(
        select(CommunityReport).where(CommunityReport.verified.is_(True))
        .order_by(CommunityReport.created_at)
    ).all()
    for row in rows:
        writer.writerow([
            row.id, row.area_id, row.alert_id, row.flooded, row.depth_cm,
            row.lat, row.lon, row.created_at.isoformat(),
        ])
    output.seek(0)
    return StreamingResponse(
        iter(output.getvalue().splitlines(keepends=True)),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="verified-community-labels.csv"'},
    )


@router.get("/metrics", response_model=AdminMetrics, summary="Admin metrics")
def metrics(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[AdminUser, Depends(require_admin)],
) -> AdminMetrics:
    """Calculate verified report, hit/false-alarm, acknowledgement and latency metrics."""
    report_count = db.scalar(select(func.count()).select_from(CommunityReport)) or 0
    verified_count = db.scalar(
        select(func.count()).select_from(CommunityReport).where(CommunityReport.verified.is_(True))
    ) or 0
    flooded_count = db.scalar(
        select(func.count()).select_from(CommunityReport).where(
            CommunityReport.verified.is_(True), CommunityReport.flooded.is_(True)
        )
    ) or 0
    not_flooded_count = db.scalar(
        select(func.count()).select_from(CommunityReport).where(
            CommunityReport.verified.is_(True), CommunityReport.flooded.is_(False)
        )
    ) or 0
    denominator = flooded_count + not_flooded_count
    hit_rate = flooded_count / denominator if denominator else 0.0
    false_alarm_rate = not_flooded_count / denominator if denominator else 0.0

    delivered_count = db.scalar(
        select(func.count(func.distinct(AlertDelivery.subscription_id)))
        .where(AlertDelivery.subscription_id.is_not(None))
    ) or 0
    ack_count = db.scalar(
        select(func.count(func.distinct(AlertAck.subscription_id)))
        .where(AlertAck.subscription_id.is_not(None))
    ) or 0
    ack_rate = ack_count / delivered_count if delivered_count else 0.0

    ack_times = db.execute(
        select(Alert.sent_at, AlertAck.acked_at)
        .join(AlertAck, AlertAck.alert_id == Alert.id)
        .where(Alert.sent_at.is_not(None))
    ).all()
    elapsed_minutes = [
        (acked_at - sent_at).total_seconds() / 60
        for sent_at, acked_at in ack_times
        if sent_at is not None and acked_at is not None
    ]
    average_ack_minutes = (
        sum(elapsed_minutes) / len(elapsed_minutes) if elapsed_minutes else None
    )

    return AdminMetrics(
        report_count=report_count,
        verified_report_count=verified_count,
        flooded_report_count=flooded_count,
        not_flooded_report_count=not_flooded_count,
        hit_rate=round(hit_rate, 4),
        false_alarm_rate=round(false_alarm_rate, 4),
        ack_rate=round(ack_rate, 4),
        average_ack_minutes=(
            round(average_ack_minutes, 2) if average_ack_minutes is not None else None
        ),
    )
