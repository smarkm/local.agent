"""Non-Windows / non-macOS hosts: UI automation is unavailable."""

from __future__ import annotations

import logging
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)


def try_cursor_agent_dispatch(
    user_text: str,
    backend: str,
    process_exe: str,
    open_hotkey: str,
    after_open_keys: str,
    before_type_keys: str,
    panel_delay: float,
    send_enter_after_instruction: bool = True,
    submit_keys: str = "{ENTER}",
    after_type_delay: float = 0.22,
    clipboard_paste: bool = False,
) -> Optional[Tuple[str, list[str]]]:
    del (
        user_text,
        backend,
        process_exe,
        open_hotkey,
        after_open_keys,
        before_type_keys,
        panel_delay,
        send_enter_after_instruction,
        submit_keys,
        after_type_delay,
        clipboard_paste,
    )
    return None


def execute_steps(backend: str, steps: list[dict[str, Any]]) -> Tuple[str, list[str]]:
    del backend, steps
    logger.warning("UI automation is only available on Windows and macOS.")
    return (
        "[UI] Desktop automation is not implemented on this platform (use Windows or macOS).",
        [],
    )
