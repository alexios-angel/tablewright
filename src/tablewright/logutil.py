"""Logging: the package logger, the TRACE level and the stages of a run."""

import logging
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from itertools import count
from pathlib import Path

logger = logging.getLogger("tablewright")

# Below DEBUG, for messages about single symbols rather than whole stages.
TRACE = 5
logging.addLevelName(TRACE, "TRACE")


def trace(message: str, *args: object) -> None:
    """Log at the TRACE level."""
    logger.log(TRACE, message, *args)


def configure_logging(level: int, log_file: Path | None = None) -> None:
    """Log to standard output, and with timestamps to ``log_file`` if there is one."""
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(
        logging.Formatter("%(levelname)s: %(message)s" if level <= logging.DEBUG else "%(message)s")
    )
    handlers: list[logging.Handler] = [console]
    if log_file:
        file = logging.FileHandler(log_file, mode="w", encoding="utf-8")
        file.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        handlers.append(file)
    logging.basicConfig(level=level, handlers=handlers, force=True)
    logging.captureWarnings(True)


class StageLog:
    """Announces and times the stages of one run, and keeps what they produce."""

    def __init__(self, dump_directory: Path | None = None) -> None:
        self._seconds: dict[str, float] = {}
        self._dump_directory = dump_directory
        self._dump_numbers = count(1)

    @contextmanager
    def stage(self, title: str) -> Generator[None]:
        """Time the enclosed work, under a banner."""
        rule = "=" * 60
        logger.info("\n%s\n%s\n%s", rule, title, rule)
        start = time.perf_counter()
        try:
            yield
        finally:
            self._seconds[title] = time.perf_counter() - start
            logger.debug("  (%s: %.1f ms)", title, self._seconds[title] * 1000)

    def record(self, name: str, text: str) -> None:
        """Log what a stage produced, and write it to the dump directory if there is one."""
        logger.debug("%s:\n%s", name, text)
        if self._dump_directory:
            self._dump_directory.mkdir(parents=True, exist_ok=True)
            path = self._dump_directory / f"{next(self._dump_numbers)}-{name}"
            path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")

    def summarize(self) -> None:
        """Log how long each stage took."""
        total = sum(self._seconds.values())
        width = max(map(len, self._seconds), default=0)
        logger.info("\nTiming summary:")
        for title, seconds in self._seconds.items():
            share = seconds / total * 100
            logger.info("  %-*s  %8.1f ms  (%4.1f%%)", width, title, seconds * 1000, share)
        logger.info("  %-*s  %8.1f ms", width, "TOTAL", total * 1000)
