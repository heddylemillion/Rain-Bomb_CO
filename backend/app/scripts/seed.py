"""Load the pilot tambons into the `area` table: `python -m app.scripts.seed`.

Reads `pilot_tambon.geojson` and `cn_table.csv` from backend/data/seed (the README there
describes both files). Safe to run again: areas are updated by id, and nothing is written
unless every tambon in the file is usable.
"""

import csv
import json
import logging
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from psycopg import errors as pg_errors
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.logging import configure_logging
from app.models import Area

logger = logging.getLogger("app.scripts.seed")

# backend/data/seed, on the host and in the container alike (backend/ is mounted at /app).
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"

# "utf-8-sig" also accepts the byte order mark that spreadsheet programs put at the start
# of a file they save as "CSV UTF-8"; with plain utf-8 it would end up in the first value.
FILE_ENCODING = "utf-8-sig"

SOIL_GROUPS = ("A", "B", "C", "D")
CN_TABLE_HEADER = ["land_use", "soil_group", "cn"]
# How a GeoJSON file may name WGS 84 in its optional "crs" member.
WGS84_NAMES = ("CRS84", "EPSG::4326", "EPSG:4326")
# The schema has not been migrated, or is older than this code.
SCHEMA_MISSING = (
    pg_errors.UndefinedTable,
    pg_errors.UndefinedColumn,
    pg_errors.UndefinedFunction,
)

# (land_use, soil_group) -> curve number
CnTable = dict[tuple[str, str], int]


class SeedError(ValueError):
    """The seed cannot be loaded as things are. The message says what to fix."""


class TambonProperties(BaseModel):
    """The `properties` of one GeoJSON feature. Unknown keys are refused, to catch typos."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(gt=0)
    name_th: str = Field(min_length=1)
    district_th: str = Field(min_length=1)
    province_th: str = Field(min_length=1)
    land_use: str = Field(min_length=1)
    soil_group: Literal["A", "B", "C", "D"]
    elevation_pctile: float = Field(ge=0, le=1)
    drain_capacity_mm_hr: float = Field(gt=0)
    bank_height_m: float = Field(gt=0)
    exposure: float = Field(ge=0, le=1)
    tide_station_id: str | None = None
    canal_station_id: str | None = None
    # Required and strict: a file has to say outright whether its data is real.
    is_simulated: StrictBool


class Tambon(BaseModel):
    """One GeoJSON feature that passed validation."""

    properties: TambonProperties
    geometry: dict[str, Any]


def load_cn_table(path: Path) -> CnTable:
    """Read the curve number lookup table."""
    try:
        with path.open(encoding=FILE_ENCODING, newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != CN_TABLE_HEADER:
                raise SeedError(f"{path.name}: the header must be {','.join(CN_TABLE_HEADER)}")
            table: CnTable = {}
            for line, row in enumerate(reader, start=2):
                land_use = (row["land_use"] or "").strip()
                soil_group = (row["soil_group"] or "").strip()
                try:
                    cn = int(row["cn"] or "")
                except ValueError:
                    cn = 0
                if not land_use or soil_group not in SOIL_GROUPS or not 0 < cn <= 100:
                    raise SeedError(
                        f"{path.name} line {line}: need a land use, a soil group from "
                        f"{'/'.join(SOIL_GROUPS)} and a whole-number CN from 1 to 100"
                    )
                if (land_use, soil_group) in table:
                    raise SeedError(
                        f"{path.name} line {line}: {land_use} with soil group {soil_group} "
                        "appears more than once"
                    )
                table[(land_use, soil_group)] = cn
    except OSError as error:
        raise SeedError(f"cannot read {path}: {error.strerror}") from error
    if not table:
        raise SeedError(f"{path.name}: the table has no rows")
    return table


def _label(feature: object, position: int) -> str:
    """How to refer to a feature in an error message: its position and, if any, its name."""
    name = None
    if isinstance(feature, dict) and isinstance(feature.get("properties"), dict):
        name = feature["properties"].get("name_th")
    if isinstance(name, str) and name:
        return f"feature {position} ({name})"
    return f"feature {position}"


def _explain(error: ValidationError) -> str:
    """Pydantic's findings as one line: `field: what is wrong; ...`."""
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'] if part != 'properties')}: {item['msg']}"
        for item in error.errors()
    )


def _positions(coordinates: object) -> Iterator[tuple[float, float]]:
    """Every (longitude, latitude) pair in a GeoJSON coordinates array, however nested."""
    if not isinstance(coordinates, list):
        return
    if len(coordinates) >= 2 and all(
        isinstance(value, int | float) and not isinstance(value, bool) for value in coordinates[:2]
    ):
        yield float(coordinates[0]), float(coordinates[1])
        return
    for item in coordinates:
        yield from _positions(item)


def _require_wgs84_declaration(document: dict[str, Any], path: Path) -> None:
    """Refuse a file whose optional "crs" member names another coordinate system."""
    crs = document.get("crs")
    if crs is None:
        return
    name = crs.get("properties", {}).get("name") if isinstance(crs, dict) else None
    if not isinstance(name, str) or not any(known in name for known in WGS84_NAMES):
        raise SeedError(
            f"{path.name}: coordinates must be WGS 84 longitude and latitude (EPSG:4326), "
            f"but the file declares {name!r}. Reproject the file first"
        )


def _require_plausible_geometry(tambon: Tambon, label: str) -> None:
    """Refuse a geometry that cannot be an area given as longitude and latitude in degrees.

    This catches the mistakes that produce a valid polygon in the wrong place: projected
    coordinates in metres, latitude written before longitude, and an empty shape.
    """
    geometry_type = tambon.geometry.get("type")
    if geometry_type not in ("Polygon", "MultiPolygon"):
        raise SeedError(
            f"{label}: the geometry must be a Polygon or a MultiPolygon, not {geometry_type!r}"
        )
    positions = list(_positions(tambon.geometry.get("coordinates")))
    if not positions:
        raise SeedError(f"{label}: the geometry has no coordinates")
    for longitude, latitude in positions:
        if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
            raise SeedError(
                f"{label}: coordinates must be longitude then latitude in degrees "
                f"(WGS 84), but found {longitude}, {latitude}. Check the order of the two "
                "numbers and the coordinate system of the file"
            )


def load_tambons(path: Path) -> list[Tambon]:
    """Read and validate the GeoJSON file of tambons."""
    try:
        document = json.loads(path.read_text(encoding=FILE_ENCODING))
    except OSError as error:
        raise SeedError(f"cannot read {path}: {error.strerror}") from error
    except json.JSONDecodeError as error:
        raise SeedError(f"{path.name}: not valid JSON ({error})") from error

    features = document.get("features") if isinstance(document, dict) else None
    if not isinstance(features, list) or document.get("type") != "FeatureCollection":
        raise SeedError(f"{path.name}: expected a GeoJSON FeatureCollection")
    if not features:
        raise SeedError(f"{path.name}: the file has no features")
    _require_wgs84_declaration(document, path)

    tambons: list[Tambon] = []
    for position, feature in enumerate(features, start=1):
        label = _label(feature, position)
        try:
            tambon = Tambon.model_validate(feature)
        except ValidationError as error:
            raise SeedError(f"{label}: {_explain(error)}") from error
        _require_plausible_geometry(tambon, label)
        tambons.append(tambon)

    names_by_id: dict[int, list[str]] = defaultdict(list)
    for tambon in tambons:
        names_by_id[tambon.properties.id].append(tambon.properties.name_th)
    for id_, names in names_by_id.items():
        if len(names) > 1:
            raise SeedError(
                f"{path.name}: id {id_} is used by more than one tambon: {', '.join(names)}"
            )
    return tambons


def _row(tambon: Tambon, cn_table: CnTable) -> dict[str, Any]:
    """Column values for one area, with the curve number looked up from the table."""
    properties = tambon.properties
    try:
        cn = cn_table[(properties.land_use, properties.soil_group)]
    except KeyError:
        raise SeedError(
            f"{properties.name_th}: the CN table has no row for land use "
            f"{properties.land_use!r} with soil group {properties.soil_group!r}"
        ) from None
    return {
        "id": properties.id,
        "name_th": properties.name_th,
        "district_th": properties.district_th,
        "province_th": properties.province_th,
        # Converted by PostGIS; a Polygon becomes a MultiPolygon with one part.
        "geom": func.ST_Multi(
            func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(tambon.geometry)), 4326)
        ),
        "cn": cn,
        "soil_group": properties.soil_group,
        "elevation_pctile": properties.elevation_pctile,
        "drain_capacity_mm_hr": properties.drain_capacity_mm_hr,
        "bank_height_m": properties.bank_height_m,
        "exposure": properties.exposure,
        "tide_station_id": properties.tide_station_id,
        "canal_station_id": properties.canal_station_id,
        "is_simulated": properties.is_simulated,
    }


def seed_areas(session: Session, tambons: list[Tambon], cn_table: CnTable) -> int:
    """Insert or update one area per tambon, all or nothing. Returns how many were written.

    Areas already in the table that are not in `tambons` are left alone (other tables may
    refer to them) and reported in a warning. The caller decides when to commit.
    """
    rows = [_row(tambon, cn_table) for tambon in tambons]
    ids = [row["id"] for row in rows]
    with session.begin_nested():
        for tambon, row in zip(tambons, rows, strict=True):
            statement = insert(Area).values(**row)
            statement = statement.on_conflict_do_update(
                index_elements=[Area.id],
                set_={column: statement.excluded[column] for column in row if column != "id"},
            )
            try:
                session.execute(statement)
            except OperationalError:
                raise  # the connection failed, not this tambon; main() reports it
            except DBAPIError as error:
                if isinstance(error.orig, SCHEMA_MISSING):
                    raise SeedError(
                        "the database has no up-to-date `area` table: "
                        "run `alembic upgrade head` first"
                    ) from error
                raise SeedError(
                    f"{tambon.properties.name_th}: the database refused this tambon "
                    f"({str(error.orig).strip()})"
                ) from error
        invalid = session.scalars(
            select(Area.name_th).where(Area.id.in_(ids), ~func.ST_IsValid(Area.geom))
        ).all()
        if invalid:
            raise SeedError(
                f"{', '.join(invalid)}: the geometry is not valid "
                "(for example, a boundary that crosses itself)"
            )
        left_over = session.execute(
            select(Area.id, Area.name_th).where(Area.id.not_in(ids)).order_by(Area.id)
        ).all()
    if left_over:
        logger.warning(
            "%d area(s) in the database are not in the seed file and were left untouched: %s",
            len(left_over),
            ", ".join(f"{id_} ({name})" for id_, name in left_over),
        )
    return len(rows)


def main(data_dir: Path = DATA_DIR) -> None:
    """Seed the configured database from the files in `data_dir`."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        cn_table = load_cn_table(data_dir / "cn_table.csv")
        tambons = load_tambons(data_dir / "pilot_tambon.geojson")
        with get_sessionmaker().begin() as session:
            written = seed_areas(session, tambons, cn_table)
    except SeedError as error:
        logger.error("seed failed, nothing was written: %s", error)
        raise SystemExit(1) from error
    except OperationalError as error:
        logger.error(
            "seed failed, nothing was written: cannot reach the database at %s:%s (%s)",
            settings.postgres_host,
            settings.postgres_port,
            str(error.orig).strip().splitlines()[0],
        )
        raise SystemExit(1) from error
    simulated = sum(tambon.properties.is_simulated for tambon in tambons)
    logger.info("seeded %d area(s) from %s (%d simulated)", written, data_dir, simulated)


if __name__ == "__main__":
    main()
