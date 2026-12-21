import json
from pathlib import Path
from typing import Any

import pytest

from app.main import app
from app.scripts.export_openapi import render

SNAPSHOT = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "openapi.json"
SCHEMAS: dict[str, Any] = app.openapi()["components"]["schemas"]


def _required(name: str) -> set[str]:
    return set(SCHEMAS[name].get("required", []))


def test_the_frontend_snapshot_matches_the_api() -> None:
    if not SNAPSHOT.parent.is_dir():
        pytest.skip("frontend/ is not available here (only backend/ is mounted in containers)")
    assert SNAPSHOT.is_file(), "missing frontend/lib/openapi.json"
    assert SNAPSHOT.read_text(encoding="utf-8") == render(), (
        "The API changed: regenerate the client with "
        "`uv run python -m app.scripts.export_openapi ../frontend/lib/openapi.json` "
        "and then `pnpm gen:api` in frontend/"
    )


def test_render_is_stable_sorted_json() -> None:
    text = render()
    assert text.endswith("\n")
    assert json.loads(text) == app.openapi()
    assert render() == text


@pytest.mark.parametrize("name", ["RiskSummary", "RiskDetail", "RiskHistoryItem", "ActiveAlert"])
def test_every_risk_and_alert_item_carries_computed_at_and_is_simulated(name: str) -> None:
    assert {"computed_at", "is_simulated"} <= _required(name)


@pytest.mark.parametrize("name", ["RiskSummary", "RiskDetail", "ActiveAlert", "AreaStatus"])
def test_items_shown_as_current_carry_is_stale(name: str) -> None:
    assert "is_stale" in _required(name)


@pytest.mark.parametrize("name", ["RiskSummary", "RiskDetail", "RiskHistoryItem", "AreaStatus"])
def test_scores_say_which_inputs_were_stale_or_missing(name: str) -> None:
    assert {"stale_inputs", "missing_inputs"} <= _required(name)


@pytest.mark.parametrize("name", ["AreaProperties", "AreaDetailProperties"])
def test_areas_carry_is_simulated(name: str) -> None:
    assert "is_simulated" in _required(name)


def _operations() -> list[tuple[str, str, dict[str, Any]]]:
    paths: dict[str, Any] = app.openapi()["paths"]
    return [(path, method, op) for path, ops in paths.items() for method, op in ops.items()]


def _api_operations() -> list[tuple[str, dict[str, Any]]]:
    return [
        (path, op)
        for path, method, op in _operations()
        if path.startswith("/api/v1/") and method == "get"
        and not path.startswith("/api/v1/admin")
        and not path.startswith("/api/v1/reports")
    ]


def test_operation_ids_are_unique() -> None:
    # The generated client keys every operation by its id: a duplicate would silently give
    # one endpoint another's types (FastAPI only warns).
    ids = [op["operationId"] for _, _, op in _operations()]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


def test_all_public_read_endpoints_exist() -> None:
    assert {path for path, _ in _api_operations()} >= {
        "/api/v1/areas",
        "/api/v1/areas/{area_id}",
        "/api/v1/risk/latest",
        "/api/v1/risk/{area_id}",
        "/api/v1/risk/{area_id}/history",
        "/api/v1/alerts/active",
        "/api/v1/status",
    }


@pytest.mark.parametrize(("path", "operation"), _api_operations(), ids=lambda v: str(v)[:40])
def test_every_endpoint_documents_its_responses(path: str, operation: dict[str, Any]) -> None:
    assert operation.get("summary"), f"{path}: add a summary"
    assert operation.get("description"), f"{path}: add a docstring"
    ok = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert ok["$ref"].startswith("#/components/schemas/")
    if "{area_id}" in path:
        not_found = operation["responses"]["404"]["content"]["application/json"]["schema"]
        assert not_found["$ref"].endswith("/ErrorResponse")


def test_operation_ids_are_the_route_function_names() -> None:
    ids = {path: op["operationId"] for path, op in _api_operations()}
    assert ids == {
        "/api/v1/areas": "list_areas",
        "/api/v1/areas/{area_id}": "get_area",
        "/api/v1/risk/latest": "get_latest_risk",
        "/api/v1/risk/{area_id}": "get_risk",
        "/api/v1/risk/{area_id}/history": "get_risk_history",
        "/api/v1/alerts/active": "list_active_alerts",
        "/api/v1/status": "get_status",
        "/api/v1/push/vapid-public-key": "get_vapid_public_key",
    }


def _write_operations() -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, op)
        for path, method, op in _operations()
        if path.startswith("/api/v1/") and method != "get"
    ]


def test_the_write_endpoints_and_their_operation_ids() -> None:
    ids = {(method, path): op["operationId"] for path, method, op in _write_operations()}
    assert ids == {
        ("post", "/api/v1/push/subscribe"): "subscribe_push",
        ("delete", "/api/v1/push/subscribe"): "unsubscribe_push",
        ("post", "/api/v1/push/test"): "send_test_push",
        ("post", "/api/v1/alerts/{alert_id}/ack"): "ack_alert",
        ("post", "/api/v1/chat"): "chat",
        ("post", "/api/v1/reports"): "create_report",
        ("post", "/api/v1/admin/login"): "login",
        ("post", "/api/v1/admin/alerts/{alert_id}/approve"): "approve",
        ("post", "/api/v1/admin/alerts/{alert_id}/cancel"): "cancel",
        ("post", "/api/v1/admin/reports/{report_id}/verify"): "verify_report",
    }


@pytest.mark.parametrize(
    ("path", "method", "operation"), _write_operations(), ids=lambda v: str(v)[:40]
)
def test_every_write_endpoint_documents_its_body_and_responses(
    path: str, method: str, operation: dict[str, Any]
) -> None:
    assert operation.get("summary"), f"{method} {path}: add a summary"
    assert operation.get("description"), f"{method} {path}: add a docstring"
    assert "requestBody" in operation
    if path == "/api/v1/chat":
        ok = operation["responses"]["200"]["content"]["text/event-stream"]["schema"]
        assert ok["type"] == "string"
        unavailable = operation["responses"]["503"]["content"]["application/json"]["schema"]
        assert unavailable["$ref"].endswith("/ErrorResponse")
    else:
        ok = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert ok["$ref"].startswith("#/components/schemas/")
    if "{alert_id}" in path:
        not_found = operation["responses"]["404"]["content"]["application/json"]["schema"]
        assert not_found["$ref"].endswith("/ErrorResponse")


def test_an_ack_needs_no_body() -> None:
    operation = app.openapi()["paths"]["/api/v1/alerts/{alert_id}/ack"]["post"]
    assert operation["requestBody"].get("required", False) is False
