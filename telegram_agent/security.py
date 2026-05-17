"""
text Telegram Bot text(text UI / LLM).
"""

from __future__ import annotations

import re
from typing import FrozenSet, Optional


def parse_user_id_allowlist(raw: Optional[str]) -> Optional[FrozenSet[int]]:
    """
    text TELEGRAM_ALLOWED_USER_IDS.
    text None text;text frozenset text Telegram user_id.
    """
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    out: list[int] = []
    for part in re.split(r"[\s,;]+", s):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as e:
            raise RuntimeError(
                f"TELEGRAM_ALLOWED_USER_IDS text: {part!r}(text/text user id)"
            ) from e
    return frozenset(out) if out else None


def user_is_allowed(user_id: Optional[int], allowed: Optional[FrozenSet[int]]) -> bool:
    """allowed text None text;text allowed text user_id text."""
    if allowed is None:
        return True
    if user_id is None:
        return False
    return user_id in allowed
