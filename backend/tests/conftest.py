import logging
from collections.abc import Iterator

import pytest

from app.core.config import get_settings
from app.core.logging import HANDLER_NAME


@pytest.fixture(autouse=True)
def _isolate_logging_and_settings() -> Iterator[None]:
    """Undo what a test did to the root logger and to the cached settings.

    Starting the app configures logging and reads settings once per process. Without this,
    a level or a handler set by one test would leak into every test that runs after it.
    """
    root = logging.getLogger()
    level = root.level
    get_settings.cache_clear()
    yield
    root.setLevel(level)
    for handler in [h for h in root.handlers if h.get_name() == HANDLER_NAME]:
        root.removeHandler(handler)
    get_settings.cache_clear()
