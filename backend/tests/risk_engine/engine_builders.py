"""Shared builders for the risk engine tests.

Deliberately not a conftest.py: a second conftest module would replace the top-level
one in sys.modules and break the `from conftest import ...` lines in tests/test_db.py,
tests/test_migrations.py and tests/test_seed.py. pytest puts this directory on
sys.path, so the test modules here import this file by its bare name.
"""

from dataclasses import dataclass
from typing import Any

from app.services.risk_engine.config import RiskConfig, load_config, parse_config
from app.services.risk_engine.types import RiskInputs


@dataclass(frozen=True)
class AreaStub:
    """Plain stand-in for the ORM Area: only the parameters the engine reads."""

    cn: float = 80.0
    elevation_pctile: float = 0.5
    drain_capacity_mm_hr: float = 40.0
    bank_height_m: float = 2.0
    exposure: float = 0.5


# The two sample tambons in data/seed (cn from cn_table.csv by land use and soil group).
TAMBON_990101 = AreaStub(
    cn=83.0, elevation_pctile=0.15, drain_capacity_mm_hr=40.0, bank_height_m=1.8, exposure=0.8
)
TAMBON_990102 = AreaStub(
    cn=78.0, elevation_pctile=0.45, drain_capacity_mm_hr=25.0, bank_height_m=2.5, exposure=0.4
)


def raw_shipped_config() -> dict[str, Any]:
    """The shipped YAML as a plain dict, for tests that alter one value."""
    return load_config().model_dump()


def make_config(**sections: dict[str, Any] | Any) -> RiskConfig:
    """The shipped config with whole top-level values or single keys of a section replaced.

    make_config(weights={"lowland": 1.0, ...}) merges into the weights section;
    make_config(max_score=90) replaces a scalar.
    """
    data = raw_shipped_config()
    for name, value in sections.items():
        if isinstance(value, dict) and isinstance(data.get(name), dict):
            data[name] = {**data[name], **value}
        else:
            data[name] = value
    return parse_config(data, source="test")


def make_inputs(**values: float | None) -> RiskInputs:
    """Inputs with every value 0.0 unless given."""
    defaults: dict[str, float | None] = {
        "rain_mm": 0.0,
        "rain_intensity_mm_hr": 0.0,
        "tide_max_next6h_m": 0.0,
        "tide_pctile": 0.0,
        "canal_level_m": 0.0,
    }
    defaults.update(values)
    return RiskInputs(**defaults)
