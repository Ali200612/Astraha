"""Structured rotating JSONL logging with API key redaction (AGENTS.md Rule 5)."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

REDACTED_TOKEN = "***REDACTED***"

_SECRET_QUERY_RE = re.compile(
    r"(?i)\b(api_key|apikey|token|secret|password|authorization)=([^&\s\"']+)"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}")


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Mask known secrets, bearer tokens, and secret query parameters in text."""
    result = _SECRET_QUERY_RE.sub(lambda m: f"{m.group(1)}={REDACTED_TOKEN}", text)
    result = _BEARER_RE.sub(f"Bearer {REDACTED_TOKEN}", result)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            result = result.replace(secret, REDACTED_TOKEN)
    return result


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips secrets from record messages and arguments."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(s for s in secrets if s and len(s) >= 4)

    def filter(self, record: logging.LogRecord) -> bool:
        rendered = record.getMessage()
        clean = redact_secrets(rendered, self._secrets)
        record.msg = clean
        record.args = ()
        return True


class JsonlFormatter(logging.Formatter):
    """Format log records as single-line UTF-8 JSON objects."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(s for s in secrets if s and len(s) >= 4)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage(), self._secrets),
        }
        if record.exc_info:
            formatted = self.formatException(record.exc_info)
            payload["exception"] = redact_secrets(formatted, self._secrets)
        return json.dumps(payload, ensure_ascii=False)


def setup_logger(
    name: str,
    log_dir: Path | None = None,
    *,
    level: str = "INFO",
    secrets: Iterable[str] = (),
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
) -> logging.Logger:
    """Configure and return a logger with rotating JSONL file output and secret redaction."""
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False

    secret_tuple = tuple(s for s in secrets if s and len(s) >= 4)
    redactor = SecretRedactingFilter(secret_tuple)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"{name.replace('.', '_')}.jsonl"
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(JsonlFormatter(secret_tuple))
        file_handler.addFilter(redactor)
        logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    return logger


__all__ = [
    "JsonlFormatter",
    "REDACTED_TOKEN",
    "SecretRedactingFilter",
    "redact_secrets",
    "setup_logger",
]
