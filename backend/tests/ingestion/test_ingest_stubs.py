from datetime import UTC, datetime

import pytest

from app.models import Area
from app.services.ingestion.base import PendingAdapter
from app.services.ingestion.mock import MockAdapter
from app.services.ingestion.registry import ADAPTERS, build_adapters, source_names
from app.services.ingestion.thaiwater import ThaiWaterAdapter
from app.services.ingestion.tide import TideAdapter
from app.services.ingestion.tmd import TmdAdapter
from app.services.ingestion.xweather import XWeatherAdapter

SKELETONS = [XWeatherAdapter, TmdAdapter, TideAdapter, ThaiWaterAdapter]


@pytest.mark.parametrize("adapter", SKELETONS, ids=lambda a: a.name)
def test_skeletons_refuse_to_fetch_until_their_endpoint_is_confirmed(
    adapter: type[PendingAdapter],
) -> None:
    with pytest.raises(NotImplementedError, match="not confirmed"):
        adapter().fetch(Area(id=1), datetime(2026, 12, 9, tzinfo=UTC))


@pytest.mark.parametrize("adapter", SKELETONS, ids=lambda a: a.name)
def test_skeletons_document_what_is_still_needed(adapter: type[PendingAdapter]) -> None:
    doc = adapter.__doc__ or ""
    for needed in ("Base URL", "Authentication", "Request", "Response", "Station", "Rate limit"):
        assert needed in doc, f"{adapter.name}: docstring should list {needed!r}"
    assert "Provides:" in doc


def test_every_adapter_is_registered_under_its_name() -> None:
    assert {a.name: a for a in [MockAdapter, *SKELETONS]} == ADAPTERS


def test_build_adapters_passes_the_scenario_to_the_mock() -> None:
    (adapter,) = build_adapters(("mock",), scenario="rain_bomb")
    assert isinstance(adapter, MockAdapter)
    assert adapter.scenario == "rain_bomb"


@pytest.mark.parametrize(
    ("names", "message"),
    [
        ((), "at least one"),
        (("nope",), "unknown"),
        (("mock", "tmd"), "not implemented yet"),
        (("mock", "mock"), "more than once"),
    ],
)
def test_build_adapters_refuses_bad_lists(names: tuple[str, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build_adapters(names, scenario="normal")


@pytest.mark.parametrize(
    ("names", "scenario", "expected"),
    [
        (("mock",), "normal", ("mock",)),
        (("mock",), "rain_bomb", ("mock_rain_bomb",)),
        (("tmd", "mock", "unknown"), "rain_bomb", ("tmd", "mock_rain_bomb", "unknown")),
    ],
)
def test_source_names_match_what_the_adapters_write(
    names: tuple[str, ...], scenario: str, expected: tuple[str, ...]
) -> None:
    assert source_names(names, scenario=scenario) == expected  # type: ignore[arg-type]
    if "tmd" not in names:
        built = build_adapters(names, scenario=scenario)  # type: ignore[arg-type]
        assert tuple(a.name for a in built) == expected
