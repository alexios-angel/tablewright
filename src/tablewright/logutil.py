"""Logging: the package logger and the TRACE level."""

import logging

logger = logging.getLogger("tablewright")

# Below DEBUG, for messages about single symbols rather than whole stages.
TRACE = 5
logging.addLevelName(TRACE, "TRACE")


def trace(message: str, *args: object) -> None:
    """Log at the TRACE level."""
    logger.log(TRACE, message, *args)
