import json
import logging
from pathlib import Path
from typing import Any

import pytest
from conftest import require_test_engine, reset_database_caches
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models import Area
from app.scripts.seed import DATA_DIR, SeedError, load_cn_table, load_tambons, main, seed_areas

SQUARE = [[[100.0, 13.0], [100.01, 13.0], [100.01, 13.01], [100.0, 13.01], [100.0, 13.0]]]
# A "bow tie": the ring crosses itself, so the polygon is not valid.
BOW_TIE = [[[100.0, 13.0], [100.01, 13.01], [100.01, 13.0], [100.0, 13.01], [100.0, 13.0]]]
CN_TABLE = {("residential", "C"): 83, ("row_crops", "B"): 78}


def _feature(geometry: dict[str, Any] | None = None, **properties: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "id": 1,
        "name_th": "ตำบลหนึ่ง",
        "district_th": "อำเภอทดสอบ",
        "province_th": "จังหวัดทดสอบ",
        "land_use": "residential",
        "soil_group": "C",
        "elevation_pctile": 0.2,
        "drain_capacity_mm_hr": 40.0,
        "bank_height_m": 1.5,
        "exposure": 0.8,
        "is_simulated": True,
    }
    values.update(properties)
    return {
        "type": "Feature",
        "properties": {key: value for key, value in values.items() if value is not ...},
        "geometry": geometry or {"type": "Polygon", "coordinates": SQUARE},
    }


def _geojson(tmp_path: Path, *features: dict[str, Any]) -> Path:
    path = tmp_path / "pilot_tambon.geojson"
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": list(features)}), encoding="utf-8"
    )
    return path


def _seed(session: Session, tmp_path: Path, *features: dict[str, Any]) -> int:
    return seed_areas(session, load_tambons(_geojson(tmp_path, *features)), CN_TABLE)


def _area_count(session: Session) -> int:
    count = session.scalar(select(func.count()).select_from(Area))
    assert count is not None
    return count


# --- the sample files shipped with the repository ------------------------------------


@pytest.fixture
def seeded(db_session: Session) -> Session:
    seed_areas(
        db_session,
        load_tambons(DATA_DIR / "pilot_tambon.geojson"),
        load_cn_table(DATA_DIR / "cn_table.csv"),
    )
    return db_session


def test_sample_files_seed_two_simulated_tambons_with_geometry(seeded: Session) -> None:
    rows = seeded.execute(
        select(
            Area.id,
            Area.is_simulated,
            func.ST_GeometryType(Area.geom),
            func.ST_SRID(Area.geom),
            func.ST_IsValid(Area.geom),
        ).order_by(Area.id)
    ).all()

    assert [tuple(row) for row in rows] == [
        (990101, True, "ST_MultiPolygon", 4326, True),
        (990102, True, "ST_MultiPolygon", 4326, True),
    ]


def test_cn_of_each_sample_tambon_comes_from_the_lookup_table(seeded: Session) -> None:
    cn_by_id = dict(seeded.execute(select(Area.id, Area.cn)).all())

    assert cn_by_id == {990101: 83, 990102: 78}


# --- loading into the area table -----------------------------------------------------


def test_seeding_the_same_file_twice_keeps_one_row_per_tambon(
    db_session: Session, tmp_path: Path
) -> None:
    _seed(db_session, tmp_path, _feature())
    _seed(db_session, tmp_path, _feature())

    assert _area_count(db_session) == 1


def test_reseeding_after_an_edit_updates_the_existing_row(
    db_session: Session, tmp_path: Path
) -> None:
    _seed(db_session, tmp_path, _feature())
    _seed(
        db_session,
        tmp_path,
        _feature(name_th="ชื่อใหม่", land_use="row_crops", soil_group="B", exposure=0.1),
    )
    db_session.expire_all()

    area = db_session.scalars(select(Area)).one()

    assert (area.name_th, area.soil_group, area.cn, area.exposure) == ("ชื่อใหม่", "B", 78, 0.1)


def test_tambons_missing_from_the_file_are_left_in_place(
    db_session: Session, tmp_path: Path
) -> None:
    _seed(db_session, tmp_path, _feature(id=1), _feature(id=2))
    _seed(db_session, tmp_path, _feature(id=1))

    assert _area_count(db_session) == 2


def test_a_multipolygon_feature_is_accepted(db_session: Session, tmp_path: Path) -> None:
    _seed(db_session, tmp_path, _feature({"type": "MultiPolygon", "coordinates": [SQUARE]}))

    assert db_session.scalar(select(func.ST_NumGeometries(Area.geom))) == 1


def test_seed_reports_how_many_tambons_it_wrote(db_session: Session, tmp_path: Path) -> None:
    assert _seed(db_session, tmp_path, _feature(id=1), _feature(id=2)) == 2


# --- files that must be refused --------------------------------------------------------


def test_feature_without_is_simulated_is_refused_and_names_the_tambon(tmp_path: Path) -> None:
    path = _geojson(tmp_path, _feature(name_th="ตำบลไม่ระบุ", is_simulated=...))

    with pytest.raises(SeedError, match=r"ตำบลไม่ระบุ.*is_simulated"):
        load_tambons(path)


def test_is_simulated_must_be_true_or_false(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match="is_simulated"):
        load_tambons(_geojson(tmp_path, _feature(is_simulated="yes")))


@pytest.mark.parametrize(
    ("bad_property", "named_in_the_error"),
    [
        ({"soil_group": "E"}, "soil_group"),
        ({"exposure": 1.5}, "exposure"),
        ({"elevation_pctile": -0.1}, "elevation_pctile"),
        ({"drain_capacity_mm_hr": 0}, "drain_capacity_mm_hr"),
        ({"bank_height_m": 0}, "bank_height_m"),
        ({"land_use": ...}, "land_use"),
        ({"extra_column": "typo"}, "extra_column"),
    ],
)
def test_feature_with_an_unusable_property_is_refused_and_says_which(
    tmp_path: Path, bad_property: dict[str, Any], named_in_the_error: str
) -> None:
    with pytest.raises(SeedError, match=f"ตำบลหนึ่ง.*{named_in_the_error}"):
        load_tambons(_geojson(tmp_path, _feature(**bad_property)))


def test_feature_without_a_name_is_refused_and_identified_by_its_position(
    tmp_path: Path,
) -> None:
    with pytest.raises(SeedError, match=r"feature 2.*name_th"):
        load_tambons(_geojson(tmp_path, _feature(id=1), _feature(id=2, name_th="")))


def test_a_missing_file_is_reported_by_its_path(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match=r"pilot_tambon\.geojson"):
        load_tambons(tmp_path / "pilot_tambon.geojson")
    with pytest.raises(SeedError, match=r"cn_table\.csv"):
        load_cn_table(tmp_path / "cn_table.csv")


def test_two_features_with_the_same_id_are_refused_and_both_are_named(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match=r"id 7.*ตำบลหนึ่ง.*ตำบลสอง"):
        load_tambons(_geojson(tmp_path, _feature(id=7), _feature(id=7, name_th="ตำบลสอง")))


@pytest.mark.parametrize(
    "coordinates",
    [
        # Metres from a projected layer (UTM is common for Thai GIS data), not degrees.
        [[[660000, 1460000], [663000, 1460000], [663000, 1463000], [660000, 1460000]]],
        # Latitude written before longitude.
        [[[13.0, 100.0], [13.0, 100.01], [13.01, 100.01], [13.0, 100.0]]],
        # Nothing at all.
        [],
    ],
)
def test_coordinates_that_cannot_be_longitude_and_latitude_are_refused(
    tmp_path: Path, coordinates: list[Any]
) -> None:
    geometry = {"type": "Polygon", "coordinates": coordinates}

    with pytest.raises(SeedError, match="ตำบลหนึ่ง"):
        load_tambons(_geojson(tmp_path, _feature(geometry)))


def _geojson_with_crs(tmp_path: Path, crs_name: str) -> Path:
    path = tmp_path / "pilot_tambon.geojson"
    document = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": crs_name}},
        "features": [_feature()],
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_file_that_declares_another_coordinate_system_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match="32647"):
        load_tambons(_geojson_with_crs(tmp_path, "urn:ogc:def:crs:EPSG::32647"))


@pytest.mark.parametrize("crs_name", ["urn:ogc:def:crs:OGC:1.3:CRS84", "EPSG:4326"])
def test_file_that_declares_wgs84_is_accepted(tmp_path: Path, crs_name: str) -> None:
    assert len(load_tambons(_geojson_with_crs(tmp_path, crs_name))) == 1


def test_files_saved_with_a_byte_order_mark_are_read_normally(tmp_path: Path) -> None:
    # Spreadsheet programs add this invisible mark when they save "CSV UTF-8".
    csv_path = tmp_path / "cn_table.csv"
    csv_path.write_text("﻿land_use,soil_group,cn\nresidential,C,83\n", encoding="utf-8")
    geojson_path = _geojson(tmp_path, _feature())
    geojson_path.write_text("﻿" + geojson_path.read_text(encoding="utf-8"), encoding="utf-8")

    assert load_cn_table(csv_path) == {("residential", "C"): 83}
    assert len(load_tambons(geojson_path)) == 1


def test_seed_warns_about_areas_the_file_no_longer_contains(
    db_session: Session, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(db_session, tmp_path, _feature(id=1), _feature(id=2, name_th="ตำบลที่ถูกถอดออก"))

    with caplog.at_level(logging.WARNING):
        _seed(db_session, tmp_path, _feature(id=1))

    assert "ตำบลที่ถูกถอดออก" in caplog.text


def test_geometry_that_is_not_an_area_is_refused(tmp_path: Path) -> None:
    point = {"type": "Point", "coordinates": [100.0, 13.0]}

    with pytest.raises(SeedError, match=r"ตำบลหนึ่ง.*Polygon"):
        load_tambons(_geojson(tmp_path, _feature(point)))


def test_a_file_without_features_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match="no features"):
        load_tambons(_geojson(tmp_path))


def test_land_use_and_soil_pair_missing_from_the_cn_table_is_refused(
    db_session: Session, tmp_path: Path
) -> None:
    with pytest.raises(SeedError, match=r"ตำบลหนึ่ง.*woods.*C"):
        _seed(db_session, tmp_path, _feature(land_use="woods"))


def test_self_intersecting_geometry_is_refused_and_names_the_tambon(
    db_session: Session, tmp_path: Path
) -> None:
    bow_tie = {"type": "Polygon", "coordinates": BOW_TIE}

    with pytest.raises(SeedError, match="ตำบลเสีย"):
        _seed(db_session, tmp_path, _feature(bow_tie, name_th="ตำบลเสีย"))


def test_nothing_is_written_when_one_feature_is_bad(db_session: Session, tmp_path: Path) -> None:
    bow_tie = {"type": "Polygon", "coordinates": BOW_TIE}

    with pytest.raises(SeedError):
        _seed(db_session, tmp_path, _feature(id=1), _feature(bow_tie, id=2, name_th="ตำบลเสีย"))

    assert _area_count(db_session) == 0


# --- the CN lookup table -------------------------------------------------------------


def _cn_csv(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "cn_table.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_cn_table_is_read_as_a_lookup_by_land_use_and_soil_group(tmp_path: Path) -> None:
    path = _cn_csv(tmp_path, "land_use,soil_group,cn", "residential,C,83", "row_crops,B,78")

    assert load_cn_table(path) == CN_TABLE


@pytest.mark.parametrize(
    "lines",
    [
        ["land_use,soil,cn", "residential,C,83"],  # wrong header
        ["land_use,soil_group,cn", "residential,E,83"],  # not a soil group
        ["land_use,soil_group,cn", "residential,C,0"],  # CN out of range
        ["land_use,soil_group,cn", "residential,C,101"],
        ["land_use,soil_group,cn", "residential,C,abc"],
        ["land_use,soil_group,cn", "residential,C,83", "residential,C,84"],  # same pair twice
        ["land_use,soil_group,cn"],  # no rows
    ],
)
def test_cn_table_that_cannot_be_trusted_is_refused(tmp_path: Path, lines: list[str]) -> None:
    with pytest.raises(SeedError):
        load_cn_table(_cn_csv(tmp_path, *lines))


# --- the command ----------------------------------------------------------------------


@pytest.mark.usefixtures("test_engine")
def test_seed_command_commits_the_sample_tambons_to_the_configured_database() -> None:
    try:
        main()

        with get_engine().connect() as connection:
            ids = connection.scalars(text("SELECT id FROM area ORDER BY id")).all()
        assert ids == [990101, 990102]
    finally:
        require_test_engine()
        with get_engine().begin() as connection:
            connection.execute(text("DELETE FROM area"))


@pytest.mark.usefixtures("test_engine")
def test_seed_command_exits_with_an_error_and_writes_nothing_for_a_bad_file(
    tmp_path: Path,
) -> None:
    _geojson(tmp_path, _feature(is_simulated=...))
    _cn_csv(tmp_path, "land_use,soil_group,cn", "residential,C,83")

    with pytest.raises(SystemExit) as exit_info:
        main(tmp_path)

    assert exit_info.value.code not in (0, None)
    with get_engine().connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM area")) == 0


@pytest.mark.usefixtures("test_engine")
def test_seed_command_says_so_when_the_database_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("POSTGRES_PORT", "1")  # nothing listens there
    reset_database_caches()
    try:
        with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as exit_info:
            main()
    finally:
        reset_database_caches()

    assert exit_info.value.code not in (0, None)
    assert "cannot reach the database" in caplog.text
    assert "ตำบลสมมติ" not in caplog.text  # the tambons are not what is wrong


def test_seed_command_points_to_the_migrations_when_the_tables_are_missing(
    monkeypatch: pytest.MonkeyPatch,
    migration_database: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert migration_database.url.database is not None
    monkeypatch.setenv("POSTGRES_DB", migration_database.url.database)
    reset_database_caches()
    try:
        with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as exit_info:
            main()
    finally:
        reset_database_caches()

    assert exit_info.value.code not in (0, None)
    assert "alembic upgrade head" in caplog.text
