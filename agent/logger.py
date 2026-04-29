"""
agent/logger.py

Structured logging with two output modes:
  - "json"  → machine-parseable JSON lines (production / log aggregators)
  - "text"  → human-readable colored output  (development)

Features:
  - Rotating file handler (size-based)
  - Stdout handler always active
  - Singleton: call get_logger() anywhere after setup_logging() is called once
"""

import logging
import logging.handlers
import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path


_STANDARD_LOG_RECORD_FIELDS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName", "processName",
    "process", "taskName", "message", "asctime",
}


class _JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level":     record.levelname,
            "logger":    record.name,
            "message":   record.getMessage(),
        }
        # Attach exception info if present
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # Attach any extra fields passed via the 'extra' kwarg
        for key, value in record.__dict__.items():
            if key not in logging.LogRecord.__dict__ and not key.startswith("_"):
                payload[key] = value
        return json.dumps(payload, default=str)


class _TextFormatter(logging.Formatter):
    """Human-readable format for development terminals."""

    _LEVEL_COLORS = {
        "DEBUG":    "\033[36m",   # cyan
        "INFO":     "\033[32m",   # green
        "WARNING":  "\033[33m",   # yellow
        "ERROR":    "\033[31m",   # red
        "CRITICAL": "\033[35m",   # magenta
    }
    _RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self._LEVEL_COLORS.get(record.levelname, "")
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        msg = record.getMessage()
        line = f"{ts} {color}{record.levelname:<8}{self._RESET} [{record.name}] {msg}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def setup_logging(config: dict) -> None:
    """
    Configure the root logger based on the [logging] section of the config.
    Call this once at application startup before any get_logger() calls.
    """
    log_cfg = config.get("logging", {})
    level_name = log_cfg.get("level", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    fmt = log_cfg.get("format", "json").lower()

    formatter: logging.Formatter = (
        _TextFormatter() if fmt == "text" else _JsonFormatter()
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    # Remove any default handlers (e.g. set by imported libraries)
    root_logger.handlers.clear()

    # --- Stdout handler (always on) ---
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(formatter)
    root_logger.addHandler(stdout_handler)

    # --- Rotating file handler (optional) ---
    log_file = log_cfg.get("file", "")
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        backup_count = int(log_cfg.get("backup_count", 5))
        rotation_mode = str(log_cfg.get("rotation_mode", "size")).lower()

        if rotation_mode == "time":
            rotate_when = str(log_cfg.get("rotate_when", "midnight"))
            rotate_interval = int(log_cfg.get("rotate_interval", 1))
            file_handler = logging.handlers.TimedRotatingFileHandler(
                filename=log_path,
                when=rotate_when,
                interval=rotate_interval,
                backupCount=backup_count,
                encoding="utf-8",
                utc=True,
                delay=True,
            )
        else:
            max_bytes = int(log_cfg.get("max_size_mb", 10)) * 1024 * 1024
            file_handler = logging.handlers.RotatingFileHandler(
                filename=log_path,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
                delay=True,
            )

        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger. Always use module-level names, e.g. 'agent.main'."""
    return logging.getLogger(name)


class _BackendLogHandler(logging.Handler):
    """Ships structured warning/error logs to backend via a caller-provided sender."""

    def __init__(self, sender, level: int) -> None:
        super().__init__(level=level)
        self._sender = sender
        self._local = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        # Prevent recursion if sender code itself logs.
        if getattr(self._local, "sending", False):
            return
        if record.name.startswith("agent.api_client") or record.name.startswith("agent.logger"):
            return

        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "funcName": record.funcName,
            "filename": record.filename,
            "lineno": record.lineno,
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
        }

        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_RECORD_FIELDS or key.startswith("_"):
                continue
            payload[key] = value

        try:
            self._local.sending = True
            self._sender(payload)
        except Exception:
            # Best effort only; never crash app because of log shipping.
            pass
        finally:
            self._local.sending = False


def enable_backend_log_shipping(client, config: dict) -> bool:
    """
    Attach a backend log shipping handler to root logger.

    Returns True when handler was attached, False when disabled.
    """
    log_cfg = config.get("logging", {})
    if not bool(log_cfg.get("ship_to_backend", True)):
        return False

    level_name = str(log_cfg.get("ship_level", "WARNING")).upper()
    ship_level = getattr(logging, level_name, logging.WARNING)
    root_logger = logging.getLogger()

    for handler in root_logger.handlers:
        if isinstance(handler, _BackendLogHandler):
            return True

    handler = _BackendLogHandler(sender=client.send_log, level=ship_level)
    root_logger.addHandler(handler)
    return True
