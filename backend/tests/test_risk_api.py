from datetime import datetime, timedelta
from typing import Any

import pytest
from conftest import API_NOW
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Area, Observation, RiskScore
from app.services.ingestion.base import Adapter, AdapterError
from app.services.ingestion.mock import MockAdapter
from app.workers.cycle import run_cycle

STALE = timedelta(minutes=60)
INPUTS = ["rain_mm", "rain_intensity_mm_hr", "tide_max_next6h_m", "tide_pctile", "canal_level_m"]


class MockDown(Adapter):
    name = "mock"  # the same source, now unreachable

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        raise AdapterError("timeout")


def _cycle(session: Session, at: datetime, adapter: Adapter | None = None) -> None:
    run_cycle(session, [adapter or MockAdapter(clock=lambda: at)], now=at, stale_after=STALE)


def _get(client: TestClient, path: str, status: int = 200) -> Any:
    response = client.get(path)
    assert response.status_code == status, response.text
    return response.json()


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


# --- /risk/latest ------------------------------------------------------------------------


def test_latest_gives_one_fresh_summary_per_scored_area(
    client: TestClient, seeded: Session
) -> None:
    at = API_NOW - timedelta(minutes=5)
    _cycle(seeded, at)
    body = _get(client, "/api/v1/risk/latest")
    assert body["checked_at"] == _iso(API_NOW)
    assert body["computed_at"] == _iso(at)
    assert body["is_simulated"] is True
    assert body["stale_threshold_minutes"] == 90
    assert body["areas_without_score"] == []
    assert [item["area_id"] for item in body["items"]] == [990101, 990102]
    for item in body["items"]:
        assert item["name_th"]
        assert 0 <= item["score"] <= 100
        assert item["tier"] in ("low", "medium", "high")
        assert item["computed_at"] == _iso(at)
        assert item["valid_for"] == _iso(at)
        assert item["is_simulated"] is True
        assert item["is_stale"] is False
        assert item["stale_inputs"] == []
        assert item["missing_inputs"] == []
        assert item["engine_version"] == "rules-1.1.0"


def test_latest_uses_the_newest_score(client: TestClient, seeded: Session) -> None:
    _cycle(seeded, API_NOW - timedelta(hours=2))
    _cycle(seeded, API_NOW - timedelta(minutes=5))
    items = _get(client, "/api/v1/risk/latest")["items"]
    assert {item["computed_at"] for item in items} == {_iso(API_NOW - timedelta(minutes=5))}


def test_areas_never_scored_are_listed_separately(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/risk/latest")
    assert body["computed_at"] == _iso(API_NOW)
    assert body["is_simulated"] is False
    assert body["items"] == []
    assert body["areas_without_score"] == [990101, 990102]


def test_an_old_score_is_stale(client: TestClient, seeded: Session) -> None:
    _cycle(seeded, API_NOW - timedelta(hours=3))
    for item in _get(client, "/api/v1/risk/latest")["items"]:
        assert item["is_stale"] is True
        assert item["stale_inputs"] == []  # its inputs were fresh at the time


def test_a_fresh_score_from_stale_inputs_is_stale(client: TestClient, seeded: Session) -> None:
    # Iron rule 3: "ข้อมูลล่าช้า" is about the data, not only about when it was scored.
    _cycle(seeded, API_NOW - timedelta(hours=3))
    _cycle(seeded, API_NOW - timedelta(minutes=5), MockDown())
    for item in _get(client, "/api/v1/risk/latest")["items"]:
        assert item["computed_at"] == _iso(API_NOW - timedelta(minutes=5))
        assert item["is_stale"] is True
        assert item["stale_inputs"] == INPUTS
        assert item["missing_inputs"] == INPUTS


def test_missing_but_not_stale_inputs_do_not_make_a_score_stale(
    client: TestClient, seeded: Session
) -> None:
    class NoSource(Adapter):
        name = "nothing"

        def fetch(self, area: Area, since: datetime) -> list[Observation]:
            return []

    _cycle(seeded, API_NOW - timedelta(minutes=5), NoSource())
    for item in _get(client, "/api/v1/risk/latest")["items"]:
        assert item["is_stale"] is False  # nothing is late: there was never any data
        assert item["stale_inputs"] == []
        assert item["missing_inputs"] == INPUTS


def test_a_rain_bomb_shows_as_high(client: TestClient, seeded: Session) -> None:
    at = API_NOW - timedelta(minutes=5)
    _cycle(seeded, at, MockAdapter("rain_bomb", clock=lambda: at))
    for item in _get(client, "/api/v1/risk/latest")["items"]:
        assert item["tier"] == "high"
        assert item["compound_flag"] is True


# --- /risk/{area_id} ----------------------------------------------------------------------


def test_detail_carries_the_full_explanation(client: TestClient, seeded: Session) -> None:
    _cycle(seeded, API_NOW - timedelta(minutes=5))
    body = _get(client, "/api/v1/risk/990101")
    stored = seeded.scalars(select(RiskScore).where(RiskScore.area_id == 990101)).one()
    assert body["area_id"] == 990101
    assert body["computed_at"] == _iso(API_NOW - timedelta(minutes=5))
    assert body["score"] == stored.score
    assert body["data_version"] == stored.data_version
    assert body["components"] == stored.components  # nothing lost or added on the way
    assert set(body["components"]["factors"]) == {"runoff", "drainage", "tide", "canal", "lowland"}
    assert body["components"]["input_sources"]["canal_level_m"]["status"] == "ok"
    assert body["is_simulated"] is True
    assert body["is_stale"] is False


def test_detail_of_an_unknown_area_is_404(client: TestClient, seeded: Session) -> None:
    assert _get(client, "/api/v1/risk/1", status=404) == {"detail": "area 1 not found"}


def test_detail_of_an_area_without_a_score_is_404(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/risk/990101", status=404)
    assert body == {"detail": "area 990101 has no risk score yet"}


# --- /risk/{area_id}/history --------------------------------------------------------------


def test_history_lists_scores_in_the_window_oldest_first(
    client: TestClient, seeded: Session
) -> None:
    moments = [API_NOW - timedelta(hours=h) for h in (50, 30, 2, 1)]
    for moment in moments:
        _cycle(seeded, moment)
    body = _get(client, "/api/v1/risk/990101/history")
    assert body["area_id"] == 990101
    assert body["hours"] == 48
    assert body["since"] == _iso(API_NOW - timedelta(hours=48))
    assert body["until"] == _iso(API_NOW)
    assert [item["computed_at"] for item in body["items"]] == [_iso(m) for m in moments[1:]]
    for item in body["items"]:
        assert set(item) == {
            "computed_at",
            "valid_for",
            "score",
            "tier",
            "compound_flag",
            "is_simulated",
            "engine_version",
            "stale_inputs",
            "missing_inputs",
        }
        assert item["is_simulated"] is True


def test_history_window_is_adjustable(client: TestClient, seeded: Session) -> None:
    for hours in (50, 2):
        _cycle(seeded, API_NOW - timedelta(hours=hours))
    assert len(_get(client, "/api/v1/risk/990101/history?hours=3")["items"]) == 1
    assert len(_get(client, "/api/v1/risk/990101/history?hours=720")["items"]) == 2


def test_history_since_until_and_limit_keep_the_newest_matches(
    client: TestClient, seeded: Session
) -> None:
    moments = [API_NOW - timedelta(hours=h) for h in (6, 4, 2, 1)]
    for moment in moments:
        _cycle(seeded, moment)

    since = (API_NOW - timedelta(hours=4)).isoformat().replace("+00:00", "Z")
    until = (API_NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    body = _get(
        client,
        f"/api/v1/risk/990101/history?since={since}&until={until}&limit=2",
    )
    assert body["since"] == _iso(API_NOW - timedelta(hours=4))
    assert body["until"] == _iso(API_NOW - timedelta(hours=1))
    assert body["hours"] == 3
    assert [item["computed_at"] for item in body["items"]] == [
        _iso(API_NOW - timedelta(hours=2)),
        _iso(API_NOW - timedelta(hours=1)),
    ]
    assert body["computed_at"] == _iso(API_NOW - timedelta(hours=1))
    assert body["is_simulated"] is True


@pytest.mark.parametrize("hours", [0, 721, -1])
def test_history_window_is_bounded(client: TestClient, seeded: Session, hours: int) -> None:
    _get(client, f"/api/v1/risk/990101/history?hours={hours}", status=422)


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=501",
        "since=2026-12-09T10:00:00",
        "since=2026-12-09T10:00:00Z&until=2026-12-09T09:00:00Z",
    ],
)
def test_history_rejects_invalid_filters(
    client: TestClient, seeded: Session, query: str
) -> None:
    _get(client, f"/api/v1/risk/990101/history?{query}", status=422)


def test_history_of_an_unknown_area_is_404(client: TestClient, seeded: Session) -> None:
    _get(client, "/api/v1/risk/1/history", status=404)


def test_history_of_an_area_without_scores_is_empty(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/risk/990101/history")
    assert body["computed_at"] == _iso(API_NOW)
    assert body["is_simulated"] is False
    assert body["items"] == []


def test_a_long_outage_stays_stale(client: TestClient, seeded: Session) -> None:
    # Iron rule 3 must hold however long a source has been down (was lost after ~42 h).
    _cycle(seeded, API_NOW - timedelta(hours=60))
    _cycle(seeded, API_NOW - timedelta(minutes=5), MockDown())
    for item in _get(client, "/api/v1/risk/latest")["items"]:
        assert item["is_stale"] is True
        assert item["stale_inputs"] == INPUTS


def test_history_points_say_which_inputs_were_stale_or_missing(
    client: TestClient, seeded: Session
) -> None:
    _cycle(seeded, API_NOW - timedelta(hours=3))
    _cycle(seeded, API_NOW - timedelta(minutes=5), MockDown())
    good, degraded = _get(client, "/api/v1/risk/990101/history")["items"]
    assert (good["stale_inputs"], good["missing_inputs"]) == ([], [])
    assert degraded["stale_inputs"] == INPUTS
    assert degraded["missing_inputs"] == INPUTS


def _copy_score(session: Session, area_id: int, **changes: Any) -> RiskScore:
    original = session.scalars(select(RiskScore).where(RiskScore.area_id == area_id)).first()
    assert original is not None
    columns = {c.name: getattr(original, c.name) for c in RiskScore.__table__.columns}
    columns.pop("id")
    copy = RiskScore(**{**columns, **changes})
    session.add(copy)
    session.commit()
    return copy


def test_a_tie_prefers_the_simulated_score_everywhere(client: TestClient, seeded: Session) -> None:
    # Two scores at the same instant, one of them simulated: show the safer label (iron rule 2).
    at = API_NOW - timedelta(minutes=5)
    _cycle(seeded, at)
    _copy_score(seeded, 990101, is_simulated=False, score=1, tier="low")
    latest = _get(client, "/api/v1/risk/latest")["items"][0]
    detail = _get(client, "/api/v1/risk/990101")
    status = _get(client, "/api/v1/status")["areas"][0]
    assert latest["is_simulated"] is detail["is_simulated"] is status["is_simulated"] is True
    assert latest["score"] == detail["score"] != 1


def test_scores_stored_without_input_sources_still_load(
    client: TestClient, seeded: Session
) -> None:
    # Engine-only components (no worker provenance), as an older row may have.
    _cycle(seeded, API_NOW - timedelta(hours=1))
    stored = seeded.scalars(select(RiskScore).where(RiskScore.area_id == 990101)).one()
    components = {k: v for k, v in stored.components.items() if k != "input_sources"}
    _copy_score(seeded, 990101, computed_at=API_NOW - timedelta(minutes=5), components=components)
    body = _get(client, "/api/v1/risk/990101")
    assert body["components"]["input_sources"] == {}
    assert body["stale_inputs"] == []


def test_a_malformed_input_source_does_not_take_down_the_map(
    client: TestClient, seeded: Session
) -> None:
    _cycle(seeded, API_NOW - timedelta(hours=1))
    stored = seeded.scalars(select(RiskScore).where(RiskScore.area_id == 990101)).one()
    broken = {**stored.components, "input_sources": {"canal_level_m": "oops", "rain_mm": None}}
    _copy_score(seeded, 990101, computed_at=API_NOW - timedelta(minutes=5), components=broken)
    items = _get(client, "/api/v1/risk/latest")["items"]
    assert [item["area_id"] for item in items] == [990101, 990102]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/areas/2147483648",
        "/api/v1/risk/2147483648",
        "/api/v1/risk/2147483648/history",
        "/api/v1/alerts/active?area_id=2147483648",
        "/api/v1/areas/0",
        "/api/v1/risk/-5",
    ],
)
def test_area_ids_outside_the_column_range_are_422(
    client: TestClient, seeded: Session, path: str
) -> None:
    _get(client, path, status=422)
