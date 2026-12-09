"""Alembic environment: runs the project's migrations against the configured database."""

from logging.config import fileConfig
from typing import Any

from alembic import context
from geoalchemy2 import alembic_helpers
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Connection, create_engine, pool

from app.core.config import get_settings
from app.models import Base

config = context.config

# Logging comes from alembic.ini only when the `alembic` command line is used. Callers
# that build the configuration in code (the test suite) keep their own logging setup.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(obj_type: str, obj: Any, autogen_context: Any) -> str | bool:
    """Render PostGIS and pgvector column types, with their imports, in new migrations."""
    if obj_type == "type" and isinstance(obj, VECTOR):
        autogen_context.imports.add("from pgvector.sqlalchemy import VECTOR")
        return "VECTOR()" if obj.dim is None else f"VECTOR({obj.dim})"
    rendered: str | bool = alembic_helpers.render_item(obj_type, obj, autogen_context)
    return rendered


def _configure(**connection_arguments: Any) -> None:
    context.configure(
        target_metadata=target_metadata,
        # GeoAlchemy2 helpers: leave PostGIS' own tables alone and write geometry
        # columns and their spatial indexes correctly.
        include_object=alembic_helpers.include_object,
        process_revision_directives=alembic_helpers.writer,
        render_item=render_item,
        **connection_arguments,
    )


def run_migrations_offline() -> None:
    """Write the migration SQL to stdout instead of running it (`alembic upgrade --sql`)."""
    _configure(
        url=get_settings().database_url.render_as_string(hide_password=False),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_migrations(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run the migrations on a connection.

    A caller may hand over its own connection through `config.attributes` (the test suite
    does); otherwise the database named by the application settings is used.
    """
    provided: Connection | None = config.attributes.get("connection")
    if provided is not None:
        _run_migrations(provided)
        return
    engine = create_engine(get_settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        _run_migrations(connection)
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
