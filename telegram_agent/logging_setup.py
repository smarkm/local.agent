"""
text:text Telegram Bot Token,URL text /bot<token>/ text.
"""

from __future__ import annotations

import logging
import re


def redact_secrets(text: str) -> str:
    if not text:
        return text
    # httpx: ... https://api.telegram.org/bot123456:AA.../getUpdates
    text = re.sub(
        r"(/bot)(\d+:[A-Za-z0-9_-]{20,})",
        r"\1***REDACTED***",
        text,
        flags=re.IGNORECASE,
    )
    # text bot token text(text:text-)
    text = re.sub(
        r"\b(\d{8,}:[A-Za-z0-9_-]{25,})\b",
        "***REDACTED***",
        text,
    )
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # text,text Formatter text;text WARNING
    logging.getLogger("httpx").setLevel(logging.INFO)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
