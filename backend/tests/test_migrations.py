from typing import Any

from alembic import command
from conftest import alembic_config, downgrade, upgrade
from sqlalchemy import Engine, text

from app.models import Base

EXPECTED_TABLES = {
    "admin_user",
    "alert",
    "alert_ack",
    "alert_delivery",
    "area",
    "chat_log",
    "chat_audit",
    "community_report",
    "component_health",
    "observation",
    "push_subscription",
    "rag_document",
    "risk_score",
}

# Created by PostGIS and by Alembic itself, not by the application's migration.
INFRASTRUCTURE_TABLES = {"spatial_ref_sys", "alembic_version"}

# Everything PostgreSQL knows about the application's tables: exact column types,
# nullability, defaults, identity, every constraint definition and every index definition.
SCHEMA_QUERIES = {
    "columns": """
        SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
               pg_get_expr(d.adbin, d.adrelid), a.attidentity
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY(:tables)
          AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY 1, 2
    """,
    "constraints": """
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE connamespace = 'public'::regnamespace AND conrelid::regclass::text = ANY(:tables)
        ORDER BY 1, 2
    """,
    "indexes": """
        SELECT tablename, indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = ANY(:tables)
        ORDER BY 1, 2
    """,
}


def _application_tables(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        names = connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).all()
    return set(names) - INFRASTRUCTURE_TABLES


def _extensions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.scalars(text("SELECT extname FROM pg_extension")).all())


def _schema(engine: Engine) -> dict[str, list[tuple[Any, ...]]]:
    with engine.connect() as connection:
        return {
            part: [
                tuple(row)
                for row in connection.execute(text(query), {"tables": sorted(EXPECTED_TABLES)})
            ]
            for part, query in SCHEMA_QUERIES.items()
        }


def test_upgrade_on_an_empty_database_creates_the_extensions_and_every_table(
    migration_database: Engine,
) -> None:
    assert _extensions(migration_database) == {"plpgsql"}  # really empty to begin with

    upgrade(migration_database)

    assert {"postgis", "vector"} <= _extensions(migration_database)
    assert _application_tables(migration_database) == EXPECTED_TABLES


def test_downgrade_to_base_then_upgrade_again_works(migration_database: Engine) -> None:
    upgrade(migration_database)

    downgrade(migration_database, "base")
    assert _application_tables(migration_database) == set()

    upgrade(migration_database)
    assert _application_tables(migration_database) == EXPECTED_TABLES


def test_alert_status_migration_can_be_downgraded_and_upgraded(
    migration_database: Engine,
) -> None:
    upgrade(migration_database)
    downgrade(migration_database, "-1")
    upgrade(migration_database)


def test_autogenerate_finds_nothing_to_add_to_the_migrations(test_engine: Engine) -> None:
    config = alembic_config()

    with test_engine.connect() as connection:
        config.attributes["connection"] = connection
        # Raises if `alembic revision --autogenerate` would produce any operation.
        command.check(config)


def test_models_and_migrations_describe_exactly_the_same_schema(
    test_engine: Engine, migration_database: Engine
) -> None:
    # Autogenerate does not compare CHECK constraints, and much of this schema's meaning
    # is in them. So build the schema a second time straight from the models and compare
    # what PostgreSQL itself reports for both.
    with migration_database.begin() as connection:
        connection.execute(text("CREATE EXTENSION postgis"))
        connection.execute(text("CREATE EXTENSION vector"))
        Base.metadata.create_all(connection)

    from_models = _schema(migration_database)
    from_migrations = _schema(test_engine)

    assert from_models["columns"] == from_migrations["columns"]
    assert from_models["constraints"] == from_migrations["constraints"]
    assert from_models["indexes"] == from_migrations["indexes"]


def test_0002_keeps_one_row_per_reading_when_duplicates_already_exist(
    migration_database: Engine,
) -> None:
    # A worker that ran before 0002 may have stored the same reading twice.
    upgrade(migration_database, "0001")
    with migration_database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO area (id, name_th, district_th, province_th, geom, cn, soil_group,"
                " elevation_pctile, drain_capacity_mm_hr, bank_height_m, exposure, is_simulated)"
                " VALUES (1, 'x', 'x', 'x', ST_GeomFromText("
                "'MULTIPOLYGON(((100 13,100.1 13,100.1 13.1,100 13)))', 4326),"
                " 80, 'C', 0.5, 40, 2, 0.5, true)"
            )
        )
        insert = text(
            "INSERT INTO observation (area_id, source, variable, value, observed_at,"
            " is_forecast, valid_for, is_simulated)"
            " VALUES (1, 'mock', :variable, :value, '2026-12-09T10:00Z', :forecast, :valid,"
            " true)"
        )
        for value in (1.0, 2.0):  # the same observed reading twice
            connection.execute(
                insert, {"variable": "rain_mm", "value": value, "forecast": False, "valid": None}
            )
        for value in (3.0, 4.0):  # the same forecast value twice
            connection.execute(
                insert,
                {
                    "variable": "tide_m",
                    "value": value,
                    "forecast": True,
                    "valid": "2026-12-09T12:00Z",
                },
            )
    upgrade(migration_database)
    with migration_database.connect() as connection:
        values = connection.execute(
            text("SELECT variable, value FROM observation ORDER BY variable")
        ).all()
    assert [tuple(v) for v in values] == [("rain_mm", 1.0), ("tide_m", 3.0)]  # oldest kept
