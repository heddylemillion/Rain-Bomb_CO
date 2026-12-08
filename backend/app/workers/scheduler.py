"""Background worker entrypoint: `python -m app.workers.scheduler`.

No jobs are registered yet. The process only provides the lifecycle the scheduler
will need: start, stay up, and stop cleanly when asked to.
"""

import logging
import signal
import threading
from types import FrameType

from app.core.config import get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


def main() -> None:
    configure_logging(get_settings().log_level)
    stop = threading.Event()

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    # Logged only once the handlers are installed: from here on a stop request is honoured.
    logger.info("worker started (no jobs registered yet)")
    stop.wait()
    logger.info("worker stopped")


if __name__ == "__main__":
    main()
