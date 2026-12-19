from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


def _get(client: TestClient, path: str, status: int = 200) -> Any:
    response = client.get(path)
    assert response.status_code == status, response.text
    return response.json()


def _positions(coordinates: Any) -> list[list[float]]:
    if isinstance(coordinates[0], (int, float)):
        return [coordinates]
    return [p for part in coordinates for p in _positions(part)]


def test_areas_are_a_geojson_feature_collection(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/areas")
    assert body["type"] == "FeatureCollection"
    assert body["computed_at"] == "2026-12-09T10:07:00Z"
    assert body["is_simulated"] is True
    assert [f["id"] for f in body["features"]] == [990101, 990102]
    for feature in body["features"]:
        assert feature["type"] == "Feature"
        assert feature["computed_at"] == body["computed_at"]
        assert feature["is_simulated"] is True
        assert feature["geometry"]["type"] == "MultiPolygon"
        for lon, lat in _positions(feature["geometry"]["coordinates"]):
            assert -180 <= lon <= 180 and -90 <= lat <= 90
        assert set(feature["properties"]) == {
            "computed_at",
            "area_id",
            "name_th",
            "district_th",
            "province_th",
            "is_simulated",
        }
        assert feature["properties"]["area_id"] == feature["id"]
        assert feature["properties"]["computed_at"] == body["computed_at"]
        assert feature["properties"]["is_simulated"] is True  # the sample tambons are invented


def test_no_areas_gives_an_empty_collection(client: TestClient) -> None:
    assert _get(client, "/api/v1/areas") == {
        "type": "FeatureCollection",
        "computed_at": "2026-12-09T10:07:00Z",
        "is_simulated": False,
        "features": [],
    }


def test_area_detail_carries_its_parameters(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/areas/990101")
    assert body["type"] == "Feature"
    assert body["id"] == 990101
    assert body["computed_at"] == "2026-12-09T10:07:00Z"
    assert body["is_simulated"] is True
    assert body["geometry"]["type"] == "MultiPolygon"
    properties = body["properties"]
    assert properties["computed_at"] == body["computed_at"]
    assert properties["name_th"] == "พื้นที่ทดสอบ 1 (ใกล้วัดบางเตยใน)"
    assert properties["is_simulated"] is True
    assert properties["cn"] == 83
    assert properties["soil_group"] == "C"
    assert properties["elevation_pctile"] == 0.15
    assert properties["drain_capacity_mm_hr"] == 40
    assert properties["bank_height_m"] == 1.8
    assert properties["exposure"] == 0.8
    assert properties["tide_station_id"] is None
    assert properties["canal_station_id"] is None


def test_an_unknown_area_is_404(client: TestClient, seeded: Session) -> None:
    body = _get(client, "/api/v1/areas/1", status=404)
    assert body == {"detail": "area 1 not found"}


def test_an_area_id_must_be_an_integer(client: TestClient) -> None:
    _get(client, "/api/v1/areas/abc", status=422)
