"""Build the adapters named in INGEST_ADAPTERS."""

from collections.abc import Sequence

from app.services.ingestion.base import Adapter, PendingAdapter
from app.services.ingestion.mock import MockAdapter, Scenario
from app.services.ingestion.thaiwater import ThaiWaterAdapter
from app.services.ingestion.tide import TideAdapter
from app.services.ingestion.tmd import TmdAdapter
from app.services.ingestion.xweather import XWeatherAdapter

ADAPTERS: dict[str, type[Adapter]] = {
    adapter.name: adapter
    for adapter in (MockAdapter, XWeatherAdapter, TmdAdapter, TideAdapter, ThaiWaterAdapter)
}


def source_names(names: Sequence[str], *, scenario: Scenario) -> tuple[str, ...]:
    """The observation.source each named adapter writes (the mock renames itself per
    scenario). Unknown names are passed through unchanged."""
    return tuple(MockAdapter.source_name(scenario) if n == MockAdapter.name else n for n in names)


def build_adapters(names: Sequence[str], *, scenario: Scenario) -> list[Adapter]:
    """Adapters in the given order (the order is also the preference between sources).

    Raises ValueError for an empty list, an unknown or repeated name, or a source whose
    API is not confirmed yet.
    """
    if not names:
        raise ValueError("INGEST_ADAPTERS must name at least one adapter")
    adapters: list[Adapter] = []
    for name in names:
        if name not in ADAPTERS:
            raise ValueError(
                f"unknown adapter {name!r} in INGEST_ADAPTERS; known: {sorted(ADAPTERS)}"
            )
        if names.count(name) > 1:
            raise ValueError(f"adapter {name!r} is listed more than once in INGEST_ADAPTERS")
        adapter_class = ADAPTERS[name]
        if issubclass(adapter_class, PendingAdapter):
            raise ValueError(
                f"adapter {name!r} is not implemented yet (its API is not confirmed); "
                "remove it from INGEST_ADAPTERS"
            )
        if adapter_class is MockAdapter:
            adapters.append(MockAdapter(scenario))
        else:
            adapters.append(adapter_class())
    return adapters
