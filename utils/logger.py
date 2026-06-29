"""
Structured logging via structlog + rich console output.
Every scanner component uses get_logger(__name__).
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog
from rich.console import Console
from rich.logging import RichHandler

_console = Console(stderr=True)
_configured = False


def configure_logging(level: str = "INFO") -> None:
    """Bootstrap structlog + stdlib logging. Call once at startup."""
    global _configured
    if _configured:
        return

    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(console=_console, rich_tracebacks=True, markup=True)],
    )
    # Suppress verbose Azure SDK HTTP wire logs and asyncpg teardown noise
    for noisy in ("azure.core.pipeline", "azure.identity", "urllib3", "httpx",
                  "sqlalchemy.pool", "asyncpg"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S"),
            structlog.processors.StackInfoRenderer(),
            structlog.dev.ConsoleRenderer(colors=True),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level, logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.WriteLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str = __name__) -> structlog.BoundLogger:
    """Return a bound structlog logger for the given module name."""
    return structlog.get_logger(name)


def bind_scan_context(**kwargs: Any) -> None:
    """Bind key=value pairs to the current async context (visible in all log lines)."""
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_scan_context() -> None:
    structlog.contextvars.clear_contextvars()
