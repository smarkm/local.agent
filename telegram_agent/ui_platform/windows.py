"""
Windows UI automation via pywinauto + win32gui.
"""

from __future__ import annotations

import logging
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Tuple

import psutil
import win32gui
from pywinauto import Application, Desktop
from pywinauto.keyboard import send_keys

from telegram_agent.ui_common import (
    ALLOWED_ACTIONS,
    _CURSOR_FOCUS_ONLY,
    _extract_cursor_instruction,
    normalize_message_text,
)

logger = logging.getLogger(__name__)


def _process_exe_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name().lower()
    except (psutil.Error, ValueError, TypeError):
        return ""


def _normalize_exe(name: str) -> str:
    s = name.strip().lower()
    if not s:
        return ""
    return s if s.endswith(".exe") else f"{s}.exe"


def _find_top_window(
    backend: str,
    title_substring: Optional[str],
    process_name: Optional[str],
) -> Optional[Any]:
    title_sub = (title_substring or "").strip().lower()
    proc_want = _normalize_exe(process_name) if (process_name or "").strip() else ""

    if not title_sub and not proc_want:
        return None

    d = Desktop(backend=backend)
    process_only_candidate: Optional[Any] = None
    for w in d.windows(visible_only=True):
        try:
            if proc_want:
                pid = w.process_id()
                proc_name = _process_exe_name(pid)
                if proc_name != proc_want:
                    continue
                if process_only_candidate is None:
                    process_only_candidate = w
            if title_sub:
                title = w.window_text() or ""
                if title_sub not in title.lower():
                    continue
            return w
        except Exception:
            continue
    if process_only_candidate is not None:
        return process_only_candidate
    return None


def _foreground_window(backend: str):
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        raise RuntimeError("Unable to get foreground window")
    return Application(backend=backend).connect(handle=hwnd).top_window()


def _cursor_agent_focus_and_type(
    backend: str,
    process_exe: str,
    open_hotkey: str,
    after_open_keys: str,
    before_type_keys: str,
    panel_delay: float,
    instruction: Optional[str],
    send_enter_after_instruction: bool = True,
    submit_keys: str = "{ENTER}",
    after_type_delay: float = 0.22,
) -> str:
    w = _find_top_window(backend, None, process_exe)
    if w is None:
        raise RuntimeError(f"Window for process {process_exe} not found. Open Cursor first.")
    w.set_focus()
    time.sleep(0.08)
    send_keys(open_hotkey, pause=0.08)
    time.sleep(max(0.08, panel_delay))
    extra = (after_open_keys or "").strip()
    if extra:
        send_keys(extra, pause=0.05)
        time.sleep(0.15)
    if instruction:
        pre = (before_type_keys or "").strip()
        if pre:
            send_keys(pre, pause=0.05)
            time.sleep(0.12)
        send_keys(instruction, with_spaces=True, pause=0.02)
        sk = (submit_keys or "").strip()
        if send_enter_after_instruction and sk:
            time.sleep(max(0.0, float(after_type_delay)))
            send_keys(sk, pause=0.08)
        preview = instruction if len(instruction) <= 1200 else instruction[:1200] + "..."
        sent = (
            f"then submitted keys {sk!r}"
            if send_enter_after_instruction and sk
            else "without auto-submit (edit and send manually)"
        )
        return (
            f"Opened AI panel ({open_hotkey!r}"
            + (f", then {extra!r}" if extra else "")
            + (f", pre-type {pre!r}" if pre else "")
            + f"); {sent}. Raw instruction typed into current focus:\n"
            + preview
        )
    return (
        f"Focused Cursor and opened AI panel ({open_hotkey!r}"
        + (f", then {extra!r}" if extra else "")
        + "). If input still lands in editor, try CURSOR_AGENT_HOTKEY=^i for Composer, "
        + "or set CURSOR_AGENT_AFTER_OPEN_KEYS={TAB} in .env."
    )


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
    del clipboard_paste
    raw = (user_text or "").strip()
    t = normalize_message_text(raw)
    if not t:
        return None

    proc = _normalize_exe(process_exe) or "cursor.exe"

    if _CURSOR_FOCUS_ONLY.match(t):
        try:
            msg = _cursor_agent_focus_and_type(
                backend,
                proc,
                open_hotkey,
                after_open_keys,
                before_type_keys,
                panel_delay,
                instruction=None,
                send_enter_after_instruction=False,
                submit_keys=submit_keys,
                after_type_delay=after_type_delay,
            )
            logger.info("cursor direct dispatch succeeded (focus-only)")
            return (f"[Cursor Agent][Direct]\n{msg}", [])
        except Exception as exc:
            logger.exception("Cursor Agent focus-only failed")
            return (f"[Cursor Agent] Failed: {exc}", [])

    ins = _extract_cursor_instruction(t)
    if ins is None:
        if t.lower().startswith("cursor"):
            logger.warning(
                "Message starts with cursor but was not parsed as direct instruction, norm=%r raw_len=%s",
                t[:200],
                len(raw),
            )
        return None

    try:
        msg = _cursor_agent_focus_and_type(
            backend,
            proc,
            open_hotkey,
            after_open_keys,
            before_type_keys,
            panel_delay,
            instruction=ins,
            send_enter_after_instruction=send_enter_after_instruction,
            submit_keys=submit_keys,
            after_type_delay=after_type_delay,
        )
        logger.info("cursor direct dispatch succeeded instruction_chars=%s", len(ins))
        return (f"[Cursor Agent][Direct]\n{msg}", [])
    except Exception as exc:
        logger.exception("Cursor Agent input failed")
        return (f"[Cursor Agent] Failed: {exc}", [])


def _focus_window(
    backend: str,
    title_substring: Optional[str],
    process_name: Optional[str],
) -> str:
    w = _find_top_window(backend, title_substring, process_name)
    if w is None:
        raise RuntimeError(
            f"Window not found: title_substring={title_substring!r} process_name={process_name!r}"
        )
    w.set_focus()
    try:
        title = w.window_text()
    except Exception:
        title = title_substring or process_name or "?"
    return f"Focused: {title[:120]}"


def _type_text(
    backend: str,
    title_substring: Optional[str],
    process_name: Optional[str],
    text: str,
) -> str:
    if title_substring or process_name:
        w = _find_top_window(backend, title_substring, process_name)
        if w is None:
            raise RuntimeError(f"Window not found: title={title_substring!r} process={process_name!r}")
        w.set_focus()
        w.type_keys(text, with_spaces=True, pause=0.05)
    else:
        fg = _foreground_window(backend)
        fg.type_keys(text, with_spaces=True, pause=0.05)
    return "Typed text"


def _send_keys_raw(keys: str) -> str:
    send_keys(keys, pause=0.05)
    return f"Sent keys: {keys!r}"


def _click_button(backend: str, button: str) -> str:
    win = _foreground_window(backend)
    try:
        btn = win.child_window(title=button, control_type="Button")
        btn.wait("exists ready", timeout=5)
        btn.click_input()
    except Exception:
        btn = win.child_window(title_re=f".*{re.escape(button)}.*", control_type="Button")
        btn.wait("exists ready", timeout=5)
        btn.click_input()
    return f"Clicked button: {button!r}"


def _click_named(backend: str, name: str, control_type: Optional[str]) -> str:
    win = _foreground_window(backend)
    title_re = f".*{re.escape(name)}.*"
    types_order: List[Optional[str]]
    if control_type:
        types_order = [control_type.strip()]
    else:
        types_order = [
            "TabItem",
            "ListItem",
            "Hyperlink",
            "Button",
            "Edit",
            "Document",
            "Pane",
            "MenuItem",
            "TreeItem",
        ]
    last_err: Optional[Exception] = None
    for ct in types_order:
        try:
            cw = win.child_window(title_re=title_re, control_type=ct)
            cw.wait("exists ready", timeout=3)
            cw.click_input()
            return f"Clicked ({ct}): {name!r}"
        except Exception as e:
            last_err = e
            continue
    try:
        el = win.child_window(best_match=name)
        el.click_input()
        return f"Clicked (best_match): {name!r}"
    except Exception:
        if last_err:
            raise RuntimeError(f"Clickable control not found: {name!r} ({last_err})") from last_err
        raise RuntimeError(f"Clickable control not found: {name!r}")


def _list_visible_windows(backend: str, max_count: int) -> str:
    lines: list[str] = []
    d = Desktop(backend=backend)
    for w in d.windows(visible_only=True):
        try:
            pid = w.process_id()
            pname = _process_exe_name(pid) or "?"
            title = (w.window_text() or "").replace("\n", " ").replace("\r", "").strip()
            if not title:
                continue
            lines.append(f"[{pname}] {title[:240]}")
            if len(lines) >= max_count:
                break
        except Exception:
            continue
    return "\n".join(lines) if lines else "(no visible windows or cannot enumerate)"


def _take_screenshot(
    backend: str,
    title_substring: Optional[str],
    process_name: Optional[str],
    all_monitors: bool,
) -> Tuple[str, str]:
    import mss
    import mss.tools

    out = Path(tempfile.gettempdir()) / f"agent_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"
    with mss.mss() as sct:
        if title_substring or process_name:
            w = _find_top_window(backend, title_substring, process_name)
            if w is None:
                raise RuntimeError(f"Window not found: title={title_substring!r} process={process_name!r}")
            hwnd = w.handle
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            region = {
                "left": int(left),
                "top": int(top),
                "width": max(1, int(right - left)),
                "height": max(1, int(bottom - top)),
            }
            shot = sct.grab(region)
        elif all_monitors:
            shot = sct.grab(sct.monitors[0])
        else:
            shot = sct.grab(sct.monitors[1])
        mss.tools.to_png(shot.rgb, shot.size, output=str(out))
    path = str(out)
    return path, f"Captured screenshot: {path}"


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    s = str(val).strip().lower()
    return s in ("1", "true", "yes", "y", "on")


def execute_steps(backend: str, steps: list[dict[str, Any]]) -> Tuple[str, list[str]]:
    lines: list[str] = []
    media_paths: list[str] = []
    for i, step in enumerate(steps, 1):
        action = str(step.get("action", "")).lower().strip()
        if action not in ALLOWED_ACTIONS:
            lines.append(f"Step {i}: skipped invalid action {action!r}")
            continue
        try:
            if action == "focus_window":
                ts = str(step.get("title_substring", "")).strip() or None
                pn = str(step.get("process_name", "")).strip() or None
                if not ts and not pn:
                    raise RuntimeError("focus_window requires title_substring or process_name")
                lines.append(f"Step {i}: {_focus_window(backend, ts, pn)}")
            elif action == "type_text":
                txt = str(step.get("text", ""))
                ts = str(step.get("title_substring", "")).strip() or None
                pn = str(step.get("process_name", "")).strip() or None
                lines.append(f"Step {i}: {_type_text(backend, ts, pn, txt)}")
            elif action == "send_keys":
                keys = str(step.get("keys", ""))
                if not keys:
                    raise RuntimeError("send_keys requires keys")
                lines.append(f"Step {i}: {_send_keys_raw(keys)}")
            elif action == "click_button":
                btn = str(step.get("button", "")).strip()
                if not btn:
                    raise RuntimeError("click_button requires button")
                lines.append(f"Step {i}: {_click_button(backend, btn)}")
            elif action == "click_named":
                nm = str(step.get("name", "")).strip()
                if not nm:
                    raise RuntimeError("click_named requires name")
                ct = str(step.get("control_type", "")).strip() or None
                lines.append(f"Step {i}: {_click_named(backend, nm, ct)}")
            elif action == "screenshot":
                ts = str(step.get("title_substring", "")).strip() or None
                pn = str(step.get("process_name", "")).strip() or None
                all_mon_raw = step.get("all_monitors")
                if all_mon_raw is None and not ts and not pn:
                    all_mon = True
                else:
                    all_mon = _parse_bool(all_mon_raw)
                path, msg = _take_screenshot(backend, ts, pn, all_mon)
                media_paths.append(path)
                lines.append(f"Step {i}: {msg}")
            elif action == "list_windows":
                mc = step.get("max_count", 40)
                try:
                    mc_i = int(mc)
                except (TypeError, ValueError):
                    mc_i = 40
                mc_i = max(1, min(80, mc_i))
                lines.append(f"Step {i}:\n{_list_visible_windows(backend, mc_i)}")
        except Exception as exc:
            logger.exception("UI step failed")
            lines.append(f"Step {i} failed ({action}): {exc}")
    text = "\n".join(lines) if lines else "(no valid steps)"
    return text, media_paths
