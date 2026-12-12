from datetime import datetime, timedelta
from typing import Any

import pytest
from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Area, Observation
from app.services.ingestion.base import AdapterError
from app.services.ingestion.mock import MockAdapter
from app.workers.cycle import run_cycle

NOW = API_NOW


def _cycle(session: Session, at: datetime) -> None:
    adapter = MockAdapter(clock=lambda: at)
    run_cycle(session, [adapter], now=at, stale_after=timedelta(minutes=60))


def _status(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/v1/status")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_with_no_data_the_configured_source_is_listed_as_stale(client: TestClient) -> None:
    body = _status(client)
    assert body["checked_at"] == "2026-12-09T10:07:00Z"
    assert body["computed_at"] == "2026-12-09T10:07:00Z"
    assert body["is_simulated"] is False
    assert body["stale_threshold_minutes"] == 90
    assert body["sources"] == [
        {
            "source": "mock",
            "configured": True,
            "latest_observed_at": None,
            "latest_forecast_issued_at": None,
            "observed_is_stale": None,
            "forecast_is_stale": None,
            "is_stale": True,
            "computed_at": "2026-12-09T10:07:00Z",
            "is_simulated": False,
        }
    ]
    assert body["areas"] == []


def test_fresh_data_is_reported_per_source_and_area(client: TestClient, seeded: Session) -> None:
    _cycle(seeded, NOW - timedelta(minutes=10))
    body = _status(client)
    (mock,) = body["sources"]
    assert mock["latest_observed_at"] == "2026-12-09T09:00:00Z"
    assert mock["latest_forecast_issued_at"] == "2026-12-09T09:00:00Z"
    assert mock["observed_is_stale"] is False
    assert mock["forecast_is_stale"] is False
    assert mock["is_stale"] is False
    assert mock["is_simulated"] is True
    assert mock["computed_at"] == "2026-12-09T09:00:00Z"
    assert body["computed_at"] == "2026-12-09T09:57:00Z"
    assert body["is_simulated"] is True
    assert [a["area_id"] for a in body["areas"]] == [990101, 990102]
    for area in body["areas"]:
        assert area["name_th"]
        assert area["latest_computed_at"] == "2026-12-09T09:57:00Z"
        assert area["is_stale"] is False
        assert area["is_simulated"] is True
        assert area["missing_inputs"] == []
        assert area["stale_inputs"] == []


def test_old_data_is_reported_as_stale(client: TestClient, seeded: Session) -> None:
    _cycle(seeded, NOW - timedelta(hours=3))
    body = _status(client)
    assert body["sources"][0]["is_stale"] is True
    assert all(area["is_stale"] is True for area in body["areas"])


def test_an_area_never_scored_is_stale_with_no_time(client: TestClient, seeded: Session) -> None:
    body = _status(client)
    assert [a["latest_computed_at"] for a in body["areas"]] == [None, None]
    assert all(
        a["is_stale"] is True and a["is_simulated"] is False for a in body["areas"]
    )
    assert all(a["computed_at"] == "2026-12-09T10:07:00Z" for a in body["areas"])
    assert all(a["missing_inputs"] is None for a in body["areas"])
    assert all(a["stale_inputs"] is None for a in body["areas"])


def test_a_source_that_is_no_longer_configured_is_still_shown(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cycle(seeded, NOW - timedelta(minutes=10))
    monkeypatch.setenv("INGEST_ADAPTERS", "xweather")
    get_settings.cache_clear()
    body = _status(client)
    # Configured sources first (in configured order), then the others.
    assert [(s["source"], s["configured"]) for s in body["sources"]] == [
        ("xweather", True),
        ("mock", False),
    ]


def test_the_status_schema_is_documented() -> None:
    spec = TestClient(app).get("/openapi.json").json()
    ok = spec["paths"]["/api/v1/status"]["get"]["responses"]["200"]
    assert ok["content"]["application/json"]["schema"]["$ref"].endswith("/StatusResponse")


def test_during_a_drill_the_drill_source_is_the_configured_one(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = NOW - timedelta(minutes=10)
    adapter = MockAdapter("rain_bomb", clock=lambda: at)
    run_cycle(seeded, [adapter], now=at, stale_after=timedelta(minutes=60))
    monkeypatch.setenv("MOCK_SCENARIO", "rain_bomb")
    get_settings.cache_clear()
    body = _status(client)
    assert [(s["source"], s["configured"], s["is_stale"]) for s in body["sources"]] == [
        ("mock_rain_bomb", True, False)
    ]


def test_a_score_from_fallbacks_only_lists_its_missing_inputs(
    client: TestClient, seeded: Session
) -> None:
    class Down(MockAdapter):
        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            raise AdapterError("down")

    at = NOW - timedelta(minutes=5)
    run_cycle(seeded, [Down(clock=lambda: at)], now=at, stale_after=timedelta(minutes=60))
    body = _status(client)
    for area in body["areas"]:
        assert area["is_stale"] is False  # the worker is alive ...
        assert len(area["missing_inputs"]) == 5  # ... but no input behind the score is live


def test_staleness_is_judged_per_kind_of_data(client: TestClient, seeded: Session) -> None:
    # Fresh forecasts but observations that stopped 3 hours ago: the source is stale.
    def row(**values: Any) -> Observation:
        base: dict[str, Any] = {
            "area_id": 990101,
            "source": "mock",
            "variable": "rain_mm",
            "value": 1.0,
            "is_simulated": True,
        }
        return Observation(**{**base, **values})

    seeded.add(row(observed_at=NOW - timedelta(hours=3), is_forecast=False))
    seeded.add(
        row(
            observed_at=NOW - timedelta(minutes=5),
            is_forecast=True,
            valid_for=NOW + timedelta(hours=1),
        )
    )
    seeded.commit()
    (mock,) = _status(client)["sources"]
    assert (mock["observed_is_stale"], mock["forecast_is_stale"]) == (True, False)
    assert mock["is_stale"] is True


def test_status_and_risk_agree_on_staleness(client: TestClient, seeded: Session) -> None:
    # One rule (app/services/risk_view.py): a fresh score from stale data is "ข้อมูลล่าช้า".
    _cycle(seeded, NOW - timedelta(hours=3))

    class MockDown(MockAdapter):
        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            raise AdapterError("timeout")

    at = NOW - timedelta(minutes=5)
    run_cycle(seeded, [MockDown(clock=lambda: at)], now=at, stale_after=timedelta(minutes=60))
    risk = _status_items(client.get("/api/v1/risk/latest").json()["items"])
    status = _status_items(_status(client)["areas"])
    assert risk == status
    assert all(stale and len(stale_inputs) == 5 for stale, stale_inputs in status.values())


def _status_items(items: list[dict[str, Any]]) -> dict[int, tuple[bool, list[str]]]:
    return {i["area_id"]: (i["is_stale"], i["stale_inputs"]) for i in items}
