"""Platform-specific UI automation entry points."""

from __future__ import annotations

import sys

if sys.platform == "win32":
    from telegram_agent.ui_platform.windows import execute_steps, try_cursor_agent_dispatch
elif sys.platform == "darwin":
    from telegram_agent.ui_platform.darwin import execute_steps, try_cursor_agent_dispatch
else:
    from telegram_agent.ui_platform.unsupported import execute_steps, try_cursor_agent_dispatch

__all__ = ["execute_steps", "try_cursor_agent_dispatch"]
