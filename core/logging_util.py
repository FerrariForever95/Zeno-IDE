"""
logging_util.py — Structured logging for Zeno IDE.

Every module gets a logger via get_logger(name). Logs go to both a
rotating file under ~/.zeno_ide/logs and (optionally) a callback so the
UI's "Build Output Console" can mirror log lines live.
"""

import logging
import logging.handlers
from pathlib import Path
from typing import Callable, Optional

from core.paths import IDE_LOG_DIR, ensure_ide_home

_UI_SINKS: list[Callable[[str, str], None]] = []  # (level, message)


class UISinkHandler(logging.Handler):
    """Forwards log records to any registered UI console callbacks."""

    def emit(self, record: logging.LogRecord):
        try:
            msg = self.format(record)
            for sink in _UI_SINKS:
                sink(record.levelname, msg)
        except Exception:
            pass


def register_ui_sink(callback: Callable[[str, str], None]):
    """UI panels call this to receive (level, formatted_message) live."""
    _UI_SINKS.append(callback)


def unregister_ui_sink(callback: Callable[[str, str], None]):
    if callback in _UI_SINKS:
        _UI_SINKS.remove(callback)


_configured = False


def _configure_root():
    global _configured
    if _configured:
        return
    ensure_ide_home()
    root = logging.getLogger("zeno_ide")
    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        IDE_LOG_DIR / "zeno_ide.log", maxBytes=5 * 1024 * 1024, backupCount=5
    )
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.DEBUG)
    root.addHandler(file_handler)

    ui_handler = UISinkHandler()
    ui_handler.setFormatter(fmt)
    ui_handler.setLevel(logging.INFO)
    root.addHandler(ui_handler)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    _configure_root()
    return logging.getLogger(f"zeno_ide.{name}")
