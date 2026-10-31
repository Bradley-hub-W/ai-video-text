"""Structured, redacted logging suitable for local diagnostics."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_URL_QUERY_RE = re.compile(r"(https?://[^\s?#]+)\?[^\s#]*", re.IGNORECASE)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(authorization|cookie|set-cookie|x-api-key|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|token|secret|password|signature|sig)\b\s*[:=]\s*([^\s,;&]+)"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_COOKIE_HEADER_RE = re.compile(r"(?i)\b(cookie|set-cookie)\s*:\s*[^\n\r]+")

_ALLOWED_EXTRA = {
    "task_id",
    "stage",
    "platform",
    "error_code",
    "duration_ms",
    "event",
    "task_status",
    "retry_count",
    "file_size",
    "video_duration",
    "language",
    "output_format",
    "item_count",
}


def sanitize_text(value: str) -> str:
    text = _URL_QUERY_RE.sub(r"\1?<redacted>", value)
    text = _BEARER_RE.sub("Bearer <redacted>", text)
    text = _COOKIE_HEADER_RE.sub(lambda match: f"{match.group(1)}: <redacted>", text)
    text = _SECRET_ASSIGNMENT_RE.sub(lambda match: f"{match.group(1)}=<redacted>", text)
    return text


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = sanitize_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    sanitize_text(str(arg)) if isinstance(arg, str) else arg for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    key: sanitize_text(str(value)) if isinstance(value, str) else value
                    for key, value in record.args.items()
                }
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_text(record.getMessage()),
        }
        for key in _ALLOWED_EXTRA:
            if hasattr(record, key):
                value = getattr(record, key)
                payload[key] = sanitize_text(value) if isinstance(value, str) else value
        if record.exc_info:
            payload["exception"] = sanitize_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(log_dir: Path, level: str = "INFO", console: bool = False) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    root.setLevel(level.upper())
    redactor = RedactionFilter()

    file_handler = RotatingFileHandler(
        log_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    file_handler.addFilter(redactor)
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(JsonFormatter())
        console_handler.addFilter(redactor)
        root.addHandler(console_handler)

    # Third-party libraries are noisy and may include URLs.
    for noisy in ("httpx", "httpcore", "urllib3", "faster_whisper", "yt_dlp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
