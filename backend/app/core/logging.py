import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
HANDLER_NAME = "rainburst-stderr"


def configure_logging(level: str) -> None:
    """Send every log record to stderr as one plain line, at the given level.

    Safe to call more than once. Handlers installed by others (pytest's log capture,
    for example) are left in place.
    """
    root = logging.getLogger()
    root.setLevel(level)
    if any(handler.get_name() == HANDLER_NAME for handler in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.set_name(HANDLER_NAME)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(handler)
