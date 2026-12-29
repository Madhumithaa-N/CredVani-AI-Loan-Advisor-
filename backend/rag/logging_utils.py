"""Structured logging setup with automatic credential redaction."""

from __future__ import annotations

import logging
import re
from typing import Pattern, Tuple

_REDACTION_PATTERNS: Tuple[Pattern[str], ...] = (
    re.compile(r"(AIza[0-9A-Za-z_\-]{10,})"),
    re.compile(r"(pcsk_[0-9A-Za-z_\-]{10,})"),
    re.compile(r"(sk-[0-9A-Za-z_\-]{10,})"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"((?:PWD|PASSWORD|API_KEY|SECRET|TOKEN)\s*=\s*)[^;\s'\"]+", re.IGNORECASE),
)


class SecretRedactionFilter(logging.Filter):
    """Scrub API keys, tokens, and connection passwords from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        redacted = redact_secrets(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def redact_secrets(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in _REDACTION_PATTERNS:
        if pat.groups >= 1 and ("Bearer" in pat.pattern or "PWD" in pat.pattern):
            out = pat.sub(r"\1[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out


def configure_rag_logging(level: str = "INFO") -> logging.Logger:
    """Configure root logger once with a secret-redacting formatter."""
    logger = logging.getLogger("credvani.rag")
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(resolved_level)

    if not any(isinstance(f, SecretRedactionFilter) for f in logger.filters):
        logger.addFilter(SecretRedactionFilter())

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(resolved_level)
        handler.addFilter(SecretRedactionFilter())
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False

    return logger
