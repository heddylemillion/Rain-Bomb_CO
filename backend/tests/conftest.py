import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.logging import HANDLER_NAME

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_SUFFIX = "_test"


def database_name_for_tests(configured_name: str) -> str:
    """The database tests may use: the configured one with the test suffix."""
    if configured_name.endswith(TEST_DATABASE_SUFFIX):
        return configured_name
    return configured_name + TEST_DATABASE_SUFFIX


def require_test_database(name: str) -> None:
    """Stop before anything is created, migrated or dropped in a non-test database."""
    if not name.endswith(TEST_DATABASE_SUFFIX):
        raise RuntimeError(
            f"Refusing to run tests against database {name!r}: "
            f"its name must end with {TEST_DATABASE_SUFFIX!r}."
        )


def reset_database_caches() -> None:
    """Forget the application's cached settings, engine and session factory."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    get_settings.cache_clear()


def require_test_engine() -> None:
    """Stop if the application's own engine would connect to anything but a test database.

    The engine is created once and cached, so one made before the tests switched the
    environment (a module-level `get_engine()` call, say) would still point at the
    developer's database.
    """
    require_test_database(str(get_engine().url.database))


def _connection_environment() -> dict[str, str]:
    """POSTGRES_* values for the test run: the developer's server, but the test database."""
    try:
        configured = Settings()
    except ValidationError:
        # Nothing configured (no .env): tests that need no database still run, and the
        # ones that do fail to connect with a clear message.
        return {
            "POSTGRES_USER": "rainburst",
            "POSTGRES_PASSWORD": "not-configured",
            "POSTGRES_DB": database_name_for_tests("rainburst"),
            "POSTGRES_HOST": "localhost",
            "POSTGRES_PORT": "5432",
        }
    return {
        "POSTGRES_USER": configured.postgres_user,
        "POSTGRES_PASSWORD": configured.postgres_password.get_secret_value(),
        "POSTGRES_DB": database_name_for_tests(configured.postgres_db),
        "POSTGRES_HOST": configured.postgres_host,
        "POSTGRES_PORT": str(configured.postgres_port),
    }


# Read once, before any test changes the environment.
_TEST_ENVIRONMENT = _connection_environment()


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        **{key.lower(): value for key, value in _TEST_ENVIRONMENT.items()},
    )


def _run_on_server(settings: Settings, *statements: str) -> None:
    """Run statements outside a transaction on the server's maintenance database."""
    server = create_engine(
        settings.database_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with server.connect() as connection:
            for statement in statements:
                connection.execute(text(statement))
    except OperationalError as error:
        pytest.fail(
            f"Cannot reach PostgreSQL at {settings.postgres_host}:{settings.postgres_port}. "
            f"Start the database first: docker compose up -d db\n{error.orig}",
            pytrace=False,
        )
    finally:
        server.dispose()


def _recreate_database(settings: Settings, name: str) -> None:
    """Drop the named test database if it exists and create it again, empty."""
    require_test_database(name)
    _run_on_server(
        settings,
        f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)',
        f'CREATE DATABASE "{name}"',
    )


def _drop_database(settings: Settings, name: str) -> None:
    require_test_database(name)
    _run_on_server(settings, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def alembic_config() -> Config:
    """Alembic configuration for the project's migrations, without alembic.ini."""
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def upgrade(engine: Engine, revision: str = "head") -> None:
    """Run the project's migrations up to a revision on the given database."""
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def downgrade(engine: Engine, revision: str) -> None:
    """Run the project's migrations down to a revision on the given database."""
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)


@pytest.fixture(autouse=True)
def _isolate_settings_and_logging(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point every test at the test database and undo what it did to global state.

    Starting the app configures logging and reads settings once per process. Without this,
    a level or a handler set by one test would leak into every test that runs after it.
    """
    for key, value in _TEST_ENVIRONMENT.items():
        monkeypatch.setenv(key, value)
    root = logging.getLogger()
    level = root.level
    get_settings.cache_clear()
    require_test_engine()
    get_settings.cache_clear()  # the guard read them; the test may still change the env
    from app.core import rate_limit

    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: fake_redis)
    yield
    root.setLevel(level)
    for handler in [h for h in root.handlers if h.get_name() == HANDLER_NAME]:
        root.removeHandler(handler)
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """Engine on the test database, rebuilt from the migrations once per test run."""
    settings = _test_settings()
    _recreate_database(settings, settings.postgres_db)
    engine = create_engine(settings.database_url)
    upgrade(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def migration_database() -> Iterator[Engine]:
    """Engine on a separate, completely empty database for tests that run migrations."""
    settings = _test_settings()
    name = settings.postgres_db.removesuffix(TEST_DATABASE_SUFFIX) + "_migration_test"
    _recreate_database(settings, name)
    engine = create_engine(settings.database_url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        _drop_database(settings, name)


@pytest.fixture
def db_session(test_engine: Engine) -> Iterator[Session]:
    """A session whose work, commits included, is rolled back when the test ends."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


# The fixed "current time" of API tests (get_now is overridden with it).
API_NOW = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)


@pytest.fixture
def seeded(db_session: Session) -> Session:
    """db_session with the two sample tambons from data/seed loaded."""
    from app.scripts.seed import DATA_DIR, load_cn_table, load_tambons, seed_areas

    seed_areas(
        db_session,
        load_tambons(DATA_DIR / "pilot_tambon.geojson"),
        load_cn_table(DATA_DIR / "cn_table.csv"),
    )
    db_session.commit()
    return db_session


@pytest.fixture
def client(db_session: Session) -> Iterator["TestClient"]:
    """API client on db_session, with the current time fixed at API_NOW."""
    from fastapi.testclient import TestClient

    from app.api.deps import get_db, get_now
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_now] = lambda: API_NOW
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
