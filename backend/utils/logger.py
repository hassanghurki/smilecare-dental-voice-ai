"""
utils/logger.py — Structured JSON logging for the Voice Booking backend.

Usage:
    from utils.logger import get_logger
    logger = get_logger(__name__)
    logger.info("message", extra={"call_sid": sid})
"""

import logging
import sys
from typing import Any

from config import settings

# JSON-like formatter that emits key=value pairs so log shippers can parse them.
_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class _ContextFilter(logging.Filter):
    """Inject default extra fields so formatters never crash on missing keys."""

    _defaults: dict[str, Any] = {"call_sid": None}

    def filter(self, record: logging.LogRecord) -> bool:
        for key, default in self._defaults.items():
            if not hasattr(record, key):
                setattr(record, key, default)
        return True


def _configure_root_logger() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    
    # Stream Handler
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(logging.Formatter(_FORMAT))
    stream_handler.addFilter(_ContextFilter())
    
    # File Handler
    import os
    log_file = os.path.join(os.path.dirname(__file__), "..", "app.log")
    file_handler = logging.FileHandler(log_file)
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    file_handler.addFilter(_ContextFilter())

    root = logging.getLogger()
    root.setLevel(level)
    # Avoid adding duplicate handlers if configure is called multiple times
    if not root.handlers:
        root.addHandler(stream_handler)
        root.addHandler(file_handler)


_configure_root_logger()


def get_logger(name: str) -> logging.Logger:
    """Return a named logger inheriting the root configuration."""
    return logging.getLogger(name)
