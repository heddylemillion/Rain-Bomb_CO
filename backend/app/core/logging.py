import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(level: str) -> None:
    """Send every log record to stderr as one plain line.

    force=True replaces handlers left by an earlier call, so calling this twice is safe.
    """
    logging.basicConfig(level=level, format=LOG_FORMAT, force=True)
