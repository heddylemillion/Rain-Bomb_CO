import csv
from io import BytesIO, StringIO

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import AdminUser, CommunityReport


def _admin(db: Session) -> AdminUser:
    admin = AdminUser(
        email="operator@example.org",
        password_hash=hash_password("phase8-password"),
        role="admin",
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


def _login(client: TestClient, db: Session, monkeypatch) -> str:
    _admin(db)
    monkeypatch.setenv("JWT_SECRET", "test-only-jwt-secret-long-enough")
    get_settings.cache_clear()
    response = client.post(
        "/api/v1/admin/login",
        json={"email": "operator@example.org", "password": "phase8-password"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def test_report_upload_rounds_coordinates_and_links_latest_alert(
    client: TestClient, seeded: Session, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("REPORT_UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    response = client.post(
        "/api/v1/reports",
        data={
            "area_id": "990101",
            "flooded": "true",
            "depth_cm": "35",
            "lat": "13.123456",
            "lon": "100.123456",
        },
        files={"photo": ("flood.png", BytesIO(b"\x89PNG\r\n\x1a\n"), "image/png")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["lat"] == 13.123
    assert body["lon"] == 100.123
    assert body["photo_url"].startswith("/uploads/")
    assert body["verified"] is False
    assert body["alert_id"] is None


def test_admin_login_verify_export_and_metrics(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    token = _login(client, seeded, monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    report = CommunityReport(
        area_id=990101,
        alert_id=None,
        flooded=True,
        depth_cm=40,
        photo_url=None,
        lat=13.123,
        lon=100.123,
        verified=False,
    )
    seeded.add(report)
    seeded.commit()
    seeded.refresh(report)
    unverified_report = CommunityReport(
        area_id=990101,
        alert_id=None,
        flooded=False,
        verified=False,
    )
    seeded.add(unverified_report)
    seeded.commit()

    verify = client.post(f"/api/v1/admin/reports/{report.id}/verify", headers=headers)
    assert verify.status_code == 200
    assert verify.json()["verified"] is True

    listing = client.get("/api/v1/admin/reports", headers=headers)
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 2

    exported = client.get("/api/v1/admin/reports/export", headers=headers)
    assert exported.status_code == 200
    assert "text/csv" in exported.headers["content-type"]
    assert "verified-community-labels.csv" in exported.headers["content-disposition"]
    csv_rows = list(csv.DictReader(StringIO(exported.text)))
    assert [row["id"] for row in csv_rows] == [str(report.id)]

    metrics = client.get("/api/v1/admin/metrics", headers=headers)
    assert metrics.status_code == 200
    assert metrics.json()["verified_report_count"] == 1
    assert metrics.json()["flooded_report_count"] == 1
    assert metrics.json()["false_alarm_rate"] == 0
