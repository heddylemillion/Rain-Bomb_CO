import csv
from io import BytesIO, StringIO

from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    AdminUser,
    Alert,
    AlertAck,
    AlertDelivery,
    CommunityReport,
    PushSubscription,
    RiskScore,
)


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
    assert response.json()["computed_at"] == API_NOW.isoformat().replace("+00:00", "Z")
    assert response.json()["is_simulated"] is False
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
    assert body["computed_at"]
    assert body["is_simulated"] is False


def test_unknown_area_is_rejected_before_upload_is_written(
    client: TestClient, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("REPORT_UPLOAD_DIR", str(tmp_path))
    get_settings.cache_clear()

    response = client.post(
        "/api/v1/reports",
        data={"area_id": "999999", "flooded": "true"},
        files={"photo": ("flood.png", BytesIO(b"\x89PNG\r\n\x1a\n"), "image/png")},
    )

    assert response.status_code == 404
    assert not list(tmp_path.iterdir())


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
    assert verify.json()["computed_at"]
    assert verify.json()["is_simulated"] is False

    listing = client.get("/api/v1/admin/reports", headers=headers)
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 2
    assert listing.json()["computed_at"]
    assert listing.json()["is_simulated"] is False
    assert all(
        item["computed_at"] and item["is_simulated"] is False
        for item in listing.json()["items"]
    )

    exported = client.get("/api/v1/admin/reports/export", headers=headers)
    assert exported.status_code == 200
    assert "text/csv" in exported.headers["content-type"]
    assert "verified-community-labels.csv" in exported.headers["content-disposition"]
    csv_rows = list(csv.DictReader(StringIO(exported.text)))
    assert [row["id"] for row in csv_rows] == [str(report.id)]

    metrics = client.get("/api/v1/admin/metrics", headers=headers)
    assert metrics.status_code == 200
    assert metrics.json()["verified_report_count"] == 1
    assert metrics.json()["flooded_report_count"] == 0
    assert metrics.json()["false_alarm_rate"] == 0
    assert metrics.json()["computed_at"] == API_NOW.isoformat().replace("+00:00", "Z")
    assert metrics.json()["is_simulated"] is False


def test_metrics_use_alert_linked_labels_and_alert_delivery_pairs(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    token = _login(client, seeded, monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    score = RiskScore(
        area_id=990101,
        computed_at=API_NOW,
        valid_for=API_NOW,
        score=80,
        tier="high",
        components={},
        compound_flag=False,
        engine_version="test",
        data_version="test",
        is_simulated=True,
    )
    subscription = PushSubscription(
        endpoint="https://push.example.org/subscription",
        p256dh="p256dh",
        auth="auth",
        area_ids=[990101],
        created_at=API_NOW,
        last_success_at=API_NOW,
    )
    seeded.add_all([score, subscription])
    seeded.flush()
    alerts = [
        Alert(
            area_id=990101,
            risk_score_id=score.id,
            tier="high",
            message_th="test",
            status="sent",
            created_at=API_NOW,
            sent_at=API_NOW,
        )
        for _ in range(2)
    ]
    seeded.add_all(alerts)
    seeded.flush()
    seeded.add_all(
        [
            AlertDelivery(
                alert_id=alert.id,
                subscription_id=subscription.id,
                attempts=1,
                last_sent_at=API_NOW,
                last_status="sent",
            )
            for alert in alerts
        ]
    )
    seeded.add(
        AlertAck(
            alert_id=alerts[0].id,
            subscription_id=subscription.id,
            acked_at=API_NOW,
        )
    )
    seeded.add_all(
        [
            CommunityReport(
                area_id=990101,
                alert_id=alerts[0].id,
                flooded=True,
                verified=True,
            ),
            CommunityReport(
                area_id=990101,
                alert_id=alerts[1].id,
                flooded=False,
                verified=True,
            ),
            CommunityReport(
                area_id=990101,
                alert_id=None,
                flooded=True,
                verified=True,
            ),
        ]
    )
    seeded.commit()

    response = client.get("/api/v1/admin/metrics", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["verified_report_count"] == 3
    assert body["flooded_report_count"] == 1
    assert body["not_flooded_report_count"] == 1
    assert body["hit_rate"] == 0.5
    assert body["false_alarm_rate"] == 0.5
    assert body["ack_rate"] == 0.5
    assert body["is_simulated"] is True


def test_admin_pending_alerts_and_actions_carry_risk_provenance(
    client: TestClient, seeded: Session, monkeypatch
) -> None:
    token = _login(client, seeded, monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}
    score = RiskScore(
        area_id=990101,
        computed_at=API_NOW,
        valid_for=API_NOW,
        score=80,
        tier="high",
        components={},
        compound_flag=False,
        engine_version="test",
        data_version="test",
        is_simulated=True,
    )
    seeded.add(score)
    seeded.flush()
    alert = Alert(
        area_id=990101,
        risk_score_id=score.id,
        tier="high",
        message_th="test",
        status="pending_review",
        created_at=API_NOW,
        sent_at=None,
    )
    seeded.add(alert)
    seeded.commit()
    seeded.refresh(alert)

    pending = client.get("/api/v1/admin/alerts/pending", headers=headers)
    assert pending.status_code == 200
    assert pending.json()["is_simulated"] is True
    assert pending.json()["items"][0]["is_simulated"] is True
    assert pending.json()["items"][0]["computed_at"] == API_NOW.isoformat().replace(
        "+00:00", "Z"
    )
    rejected_report = client.post(
        "/api/v1/reports",
        data={"area_id": "990101", "flooded": "true", "alert_id": str(alert.id)},
    )
    assert rejected_report.status_code == 422

    approved = client.post(
        f"/api/v1/admin/alerts/{alert.id}/approve", headers=headers, json={}
    )
    assert approved.status_code == 200
    assert approved.json()["is_simulated"] is True
    assert approved.json()["computed_at"] == API_NOW.isoformat().replace("+00:00", "Z")

    cancelled = client.post(
        f"/api/v1/admin/alerts/{alert.id}/cancel", headers=headers, json={}
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["is_simulated"] is True
