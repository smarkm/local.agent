"""
Intent routing and planner entry points; OS-specific execution lives in ui_platform.
"""

from __future__ import annotations

from telegram_agent.ui_common import (
    classify_intent,
    normalize_message_text,
    plan_ui_steps,
    should_force_ui,
)
from telegram_agent.ui_platform import execute_steps, try_cursor_agent_dispatch

__all__ = [
    "classify_intent",
    "execute_steps",
    "normalize_message_text",
    "plan_ui_steps",
    "should_force_ui",
    "try_cursor_agent_dispatch",
]
