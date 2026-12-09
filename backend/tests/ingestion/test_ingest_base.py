import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.models import Area, Observation
from app.services.ingestion.base import (
    KNOWN_VARIABLES,
    Adapter,
    AdapterError,
    validate_observations,
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
AREA = Area(id=990101, is_simulated=True)


class Fixed(Adapter):
    name = "fixed"

    def __init__(self, rows: list[Observation]) -> None:
        self.rows = rows

    def fetch(self, area: Area, since: datetime) -> list[Observation]:
        return self.rows


def _row(**changes: Any) -> Observation:
    values: dict[str, Any] = {
        "area_id": 990101,
        "source": "fixed",
        "variable": "rain_mm",
        "value": 3.0,
        "observed_at": NOW,
        "is_forecast": False,
        "valid_for": None,
        "is_simulated": True,
    }
    values.update(changes)
    return Observation(**values)


def test_an_adapter_must_implement_fetch() -> None:
    class Incomplete(Adapter):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


def test_the_engine_variables_are_known() -> None:
    assert {"rain_mm", "tide_m", "tide_pctile", "canal_level_m"} <= KNOWN_VARIABLES


def test_valid_rows_pass_through_unchanged() -> None:
    rows = [
        _row(),
        _row(variable="tide_m", is_forecast=True, valid_for=NOW + timedelta(hours=2)),
        _row(variable="canal_level_m", value=-0.2),
    ]
    assert validate_observations(Fixed(rows), AREA, rows) == rows


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"source": "other"}, "source"),
        ({"area_id": 990102}, "area_id"),
        ({"variable": "wind_kmh"}, "variable"),
        ({"value": math.nan}, "value"),
        ({"value": math.inf}, "value"),
        ({"observed_at": datetime(2026, 12, 9, 10, 0)}, "observed_at"),
        ({"is_forecast": True, "valid_for": None}, "valid_for"),
        ({"is_forecast": False, "valid_for": NOW}, "valid_for"),
        (
            {"is_forecast": True, "valid_for": datetime(2026, 12, 9, 12, 0)},
            "valid_for",
        ),
        ({"is_simulated": None}, "is_simulated"),
        ({"is_forecast": None}, "is_forecast"),
    ],
)
def test_invalid_rows_are_refused_with_the_reason(changes: dict[str, Any], message: str) -> None:
    rows = [_row(), _row(**changes)]
    with pytest.raises(AdapterError, match=message) as caught:
        validate_observations(Fixed(rows), AREA, rows)
    assert "fixed" in str(caught.value)
    assert "990101" in str(caught.value)


def test_something_other_than_an_observation_is_refused() -> None:
    rows: list[Any] = [{"variable": "rain_mm"}]
    with pytest.raises(AdapterError, match="Observation"):
        validate_observations(Fixed(rows), AREA, rows)
