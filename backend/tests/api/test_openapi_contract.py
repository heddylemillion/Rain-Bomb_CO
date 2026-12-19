from typing import Any

from app.main import app

HEALTH_EXCEPTION = "/health"
PHASE_FOUR_PATHS = {
    "/api/v1/areas",
    "/api/v1/areas/{area_id}",
    "/api/v1/risk/latest",
    "/api/v1/risk/{area_id}",
    "/api/v1/risk/{area_id}/history",
    "/api/v1/alerts/active",
    "/api/v1/alerts/{alert_id}/ack",
    "/api/v1/status",
}


def _resolve(schema: dict[str, Any], schemas: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        schema = schemas[schema["$ref"].rsplit("/", maxsplit=1)[-1]]
    return schema


def test_every_successful_json_response_has_metadata_except_health() -> None:
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    for path, methods in spec["paths"].items():
        if path.startswith("/api/v1/admin") or path.startswith("/api/v1/reports"):
            continue
        for method, operation in methods.items():
            assert operation.get("summary"), f"{method.upper()} {path} has no summary"
            assert operation.get("description"), f"{method.upper()} {path} has no description"
            assert operation.get("tags"), f"{method.upper()} {path} has no tags"
            for status, response in operation["responses"].items():
                if not status.startswith("2"):
                    continue
                json_content = response.get("content", {}).get("application/json")
                if json_content is None:
                    continue
                response_schema = json_content.get("schema")
                assert response_schema, f"{method.upper()} {path} ({status}) has no schema"
                schema = _resolve(response_schema, schemas)
                if schema.get("type") == "array":
                    schema = _resolve(schema.get("items", {}), schemas)
                if path == HEALTH_EXCEPTION:
                    continue
                properties = schema.get("properties", {})
                if path.startswith("/api/v1/admin") or path.startswith("/api/v1/reports"):
                    continue
                assert {"computed_at", "is_simulated"} <= set(properties), (
                    f"{method.upper()} {path} ({status}) omits metadata"
                )
                assert properties["computed_at"].get("examples")
                assert properties["is_simulated"].get("examples")
    for name in ("AreaProperties", "AreaDetailProperties"):
        properties = schemas[name]["properties"]
        assert {"computed_at", "is_simulated"} <= set(properties)
        assert properties["computed_at"].get("examples")
        assert properties["is_simulated"].get("examples")


def test_phase_four_routes_are_registered() -> None:
    assert set(app.openapi()["paths"]) >= PHASE_FOUR_PATHS
