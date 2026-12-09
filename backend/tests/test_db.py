import pytest
from conftest import require_test_database, require_test_engine, reset_database_caches
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker


def test_engine_uses_the_configured_database_through_psycopg() -> None:
    url = get_engine().url

    assert url.drivername == "postgresql+psycopg"
    assert url.database is not None and url.database.endswith("_test")


@pytest.mark.usefixtures("test_engine")
def test_sessions_from_the_factory_can_query_the_database() -> None:
    with get_sessionmaker()() as session:
        assert session.scalar(text("SELECT 1")) == 1


def test_tests_run_in_a_database_whose_name_ends_with_test(db_session: Session) -> None:
    name = db_session.scalar(text("SELECT current_database()"))

    assert name is not None and name.endswith("_test")


def test_guard_refuses_a_database_that_is_not_for_tests() -> None:
    with pytest.raises(RuntimeError, match="rainburst"):
        require_test_database("rainburst")

    require_test_database("rainburst_test")  # accepted: no exception


def test_what_a_test_commits_never_reaches_the_database(db_session: Session) -> None:
    db_session.execute(text("CREATE TABLE isolation_probe (id integer)"))
    db_session.commit()
    assert db_session.scalar(text("SELECT to_regclass('isolation_probe')")) is not None

    with get_engine().connect() as outside:
        assert outside.scalar(text("SELECT to_regclass('isolation_probe')")) is None


def test_guard_refuses_an_engine_that_points_at_a_non_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # What a module-level get_engine() call made before the tests start would look like.
    monkeypatch.setenv("POSTGRES_DB", "rainburst")
    get_settings.cache_clear()
    reset_database_caches()
    try:
        with pytest.raises(RuntimeError, match="rainburst"):
            require_test_engine()
    finally:
        reset_database_caches()


@pytest.mark.usefixtures("test_engine")
def test_sessions_use_utc_whatever_the_server_default() -> None:
    # Timestamps then come back in UTC: no daylight-saving ambiguity when comparing them.
    with get_sessionmaker()() as session:
        assert session.scalar(text("SHOW TimeZone")) == "UTC"
