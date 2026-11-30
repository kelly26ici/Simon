"""Centralized Loguru configuration."""

from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

from src.configs.settings import LOG_FILE, LOG_LEVEL

CONSOLE_LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)

FILE_LOG_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | "
    "{level: <8} | "
    "{name}:{function}:{line} - "
    "{message}"
)


def configure_logging(
    level: str | None = None,
    log_file: str | Path | None = LOG_FILE,
) -> None:
    """Configure Loguru sinks using validated application settings."""
    active_level = (level or LOG_LEVEL).upper()

    # Invalid levels should raise immediately instead of being hidden.
    logger.level("SUCCESS", color="<bold><green>")
    logger.level("WARNING", color="<bold><yellow>")
    logger.level("ERROR", color="<bold><red>")
    logger.level("CRITICAL", color="<bold><white><bg red>")
    logger.level("INFO", color="<bold><blue>")
    logger.level("DEBUG", color="<blue>")

    logger.remove()
    logger.add(
        sys.stderr,
        format=CONSOLE_LOG_FORMAT,
        level=active_level,
        colorize=True,
        backtrace=True,
        diagnose=False,
    )

    if log_file is not None:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        logger.add(
            str(path),
            format=FILE_LOG_FORMAT,
            level=active_level,
            rotation="100 MB",
            retention="14 days",
            compression="zip",
            enqueue=True,
            diagnose=False,
        )


configure_logging()
