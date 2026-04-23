"""
Controlled Windows UI automation via pywinauto.
Only allowlisted actions are executed to reduce risk.
"""

from __future__ import annotations

import logging
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
import win32gui
from pywinauto import Application, Desktop
from pywinauto.keyboard import send_keys

from telegram_agent.jsonutil import parse_json_object

logger = logging.getLogger(__name__)


def normalize_message_text(s: str) -> str:
    """Remove BOM/bidi/NBSP-like chars to keep cursor-matching stable."""
    t = (s or "").replace("\ufeff", "").replace("\u00a0", " ").replace("\u3000", " ")
    t = re.sub(r"^[\u200b-\u200f\u202a-\u202e\u2060]+", "", t)
    t = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060]+$", "", t)
    t = re.sub(r"[ \t\u00a0]+", " ", t).strip()
    return t


ALLOWED_ACTIONS = frozenset(
    {
        "focus_window",
        "type_text",
        "send_keys",
        "click_button",
        "click_named",
        "screenshot",
        "list_windows",
    }
)

# Strong direct-to-UI signals to avoid misrouting to casual chat.
_UI_FORCE_PATTERNS = [
    re.compile(r"find\s*.+\s*and\s*click", re.I),
    re.compile(r"(switch|go to|open)\s*.{0,20}(tab|browser)", re.I),
    re.compile(r"browser\s*tab", re.I),
    re.compile(r"(click|double click|right click)\s*.{0,30}(button|link|file|tab|menu item|entry)", re.I),
    re.compile(r"(focus|activate)\s*.{0,15}window", re.I),
    re.compile(r"^\s*(press|hit)\s*(Ctrl|Alt|Shift|shortcut)", re.I),
    re.compile(r"(screen\s*shot|screenshot)", re.I),
    # Chinese screenshot keywords.
    re.compile(r"(截屏|截图|截个图|拍屏)", re.I),
    re.compile(r"(list|enumerate).{0,8}(window|app)", re.I),
    # Cursor Agent requests.
    re.compile(r"(?:focus|open|activate)\s*cursor(?:\s*agent)?", re.I),
    re.compile(r"ask\s*cursor", re.I),
    re.compile(r"in\s*cursor", re.I),
    re.compile(r"cursor\s*help\s*me", re.I),
    re.compile(r"(?:tell|send\s*to)\s*cursor", re.I),
    re.compile(r"(?:via|use)\s*cursor", re.I),
    re.compile(r"^cursor\s+", re.I | re.M),
]


def should_force_ui(user_text: str) -> bool:
    t = normalize_message_text(user_text)
    if not t:
        return False
    for pat in _UI_FORCE_PATTERNS:
        if pat.search(t):
            return True
    return False


ROUTER_SYSTEM = """You are an intent router.
Output exactly one JSON object and nothing else.

IMPORTANT: Any request that asks to operate local UI/apps/browser/Cursor/VS Code,
send instructions to Cursor Agent, edit code through Cursor, interact with file explorer,
windows, tabs, buttons, inputs, menus, clicking, shortcuts, tab switching, screenshots,
or listing windows must be intent "ui".

Only pure conversation, concept explanation, translation, and non-UI consultation are "chat".

Output format must be exactly: {"intent":"chat"} or {"intent":"ui"}
"""

PLANNER_SYSTEM = """You are a Windows desktop automation planner.
The user has confirmed they want local UI automation. You must output executable steps.
Do not refuse with phrases like "I cannot operate your computer".

If a message starts with "cursor " and is a concrete task (not a question), it is usually
already dispatched directly to Cursor Agent input. Do not plan extra write/save workflows
unless the user explicitly asks for local pywinauto window interactions.

Output one JSON object only (no Markdown):
{"steps":[{"action":string,"title_substring":string(optional),"process_name":string(optional),"text":string(optional),"button":string(optional),"name":string(optional),"control_type":string(optional),"keys":string(optional),"all_monitors":boolean(optional),"max_count":integer(optional)}],"summary":string}

Allowed actions (lowercase) and only these:
- focus_window: provide at least title_substring or process_name. process_name is executable name (for example Cursor.exe, chrome.exe).
- type_text: requires text. title_substring/process_name are optional and can focus a window first.
- send_keys: shortcuts where ^ is Ctrl, % is Alt, + is Shift. Common examples: ^{TAB}, {ENTER}.
- click_button: standard Button control only. Parameter: button (visible text).
- click_named: visible text substring via name. Optional control_type.
- screenshot: capture window by title_substring/process_name, or full monitors when all_monitors=true.
- list_windows: list visible top-level window titles (with process names). max_count defaults to 40.

When the user asks to open a website in a browser, prefer this sequence:
1) focus_window on browser process (chrome.exe / msedge.exe / firefox.exe),
2) send_keys with ^t to open a new tab,
3) type_text with the URL,
4) send_keys with {ENTER}.
Do not require the current tab title to already contain the target site.

Order steps by execution sequence. If no reliable decomposition is possible, set steps to [] and explain in summary.
"""

# --- Cursor Agent dispatch: Telegram phrasing -> local Cursor input ---
_CURSOR_FOCUS_ONLY = re.compile(r"^(?:focus|open|activate)\s*cursor(?:\s*agent)?\s*$", re.I)

# "cursor ..." or "cursor: ..." sends the full instruction verbatim.
_LEADING_CURSOR_VERBATIM = re.compile(r"^\s*cursor(?:\s+|:\s*)(.+)\s*$", re.I | re.S)

# Exclude common question/opening patterns from verbatim dispatch.
_CURSOR_FAQ_REST = re.compile(
    r"^(what is|how|why|which|can i|is it|introduce|difference)",
    re.I,
)

# Extract instruction body with priority order.
_CURSOR_INSTRUCTION_PATTERNS = [
    re.compile(r"(?:ask\s*)cursor\s*:\s*(.+)", re.I | re.S),
    re.compile(r"ask\s*cursor\s+(.+)", re.I | re.S),
    re.compile(r"in\s*cursor\s*:\s*(.+)", re.I | re.S),
    re.compile(r"in\s*cursor\s+(.+)", re.I | re.S),
    re.compile(r"cursor\s*help\s*me\s*(.+)", re.I | re.S),
    re.compile(r"tell\s*cursor\s*(.+)", re.I | re.S),
    re.compile(r"send\s*to\s*cursor\s*:?\s*(.+)", re.I | re.S),
    re.compile(r"(?:via|use)\s*cursor(?:\s*agent)?\s*:?\s*(.+)", re.I | re.S),
]


def _leading_cursor_directive(user_text: str) -> str | None:
    """For `cursor <request>`, return the raw request body."""
    t = normalize_message_text(user_text)
    m = _LEADING_CURSOR_VERBATIM.match(t)
    if not m:
        return None
    rest = (m.group(1) or "").strip()
    if len(rest) < 1:
        return None
    if _CURSOR_FAQ_REST.match(rest):
        return None
    return rest


def _extract_cursor_instruction(user_text: str) -> str | None:
    t = normalize_message_text(user_text)
    verbatim = _leading_cursor_directive(t)
    if verbatim is not None:
        return verbatim
    for pat in _CURSOR_INSTRUCTION_PATTERNS:
        m = pat.search(t)
        if m:
            ins = (m.group(1) or "").strip()
            if len(ins) >= 1:
                return ins
    return None


def _cursor_agent_focus_and_type(
    backend: str,
    process_exe: str,
    open_hotkey: str,
    after_open_keys: str,
    panel_delay: float,
    instruction: str | None,
    send_enter_after_instruction: bool = True,
) -> str:
    """Focus Cursor, open chat panel, optionally move focus, then type raw instruction."""
    w = _find_top_window(backend, None, process_exe)
    if w is None:
        raise RuntimeError(f"Window for process {process_exe} not found. Open Cursor first.")
    w.set_focus()
    time.sleep(0.08)
    # In Cursor, Ctrl+K is often inline edit; Ctrl+L usually opens chat panel.
    send_keys(open_hotkey, pause=0.08)
    time.sleep(max(0.08, panel_delay))
    extra = (after_open_keys or "").strip()
    if extra:
        send_keys(extra, pause=0.05)
        time.sleep(0.15)
    if instruction:
        # Send to current foreground focus (typically chat/composer input, not editor buffer).
        send_keys(instruction, with_spaces=True, pause=0.02)
        if send_enter_after_instruction:
            time.sleep(0.05)
            send_keys("{ENTER}", pause=0.08)
        preview = instruction if len(instruction) <= 1200 else instruction[:1200] + "..."
        sent = (
            "then submitted with Enter"
            if send_enter_after_instruction
            else "without auto Enter (edit and send manually)"
        )
        return (
            f"Opened AI panel ({open_hotkey!r}"
            + (f", then {extra!r}" if extra else "")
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
    panel_delay: float,
    send_enter_after_instruction: bool = True,
) -> tuple[str, list[str]] | None:
    """
    If user intent is to send content to Cursor Agent, execute and return (reply_text, media_paths).
    Otherwise return None and let the LLM planner handle it.
    """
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
                panel_delay,
                instruction=None,
                send_enter_after_instruction=False,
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
            panel_delay,
            instruction=ins,
            send_enter_after_instruction=send_enter_after_instruction,
        )
        logger.info("cursor direct dispatch succeeded instruction_chars=%s", len(ins))
        return (f"[Cursor Agent][Direct]\n{msg}", [])
    except Exception as exc:
        logger.exception("Cursor Agent input failed")
        return (f"[Cursor Agent] Failed: {exc}", [])


def classify_intent(chat_model, user_text: str) -> str:
    """Return either "chat" or "ui"."""
    from langchain_core.messages import HumanMessage, SystemMessage

    out = chat_model.invoke(
        [
            SystemMessage(content=ROUTER_SYSTEM),
            HumanMessage(content=user_text),
        ]
    )
    raw = (out.content or "").strip()
    data = parse_json_object(raw) or {}
    intent = str(data.get("intent", "chat")).lower().strip()
    if intent == "ui":
        return "ui"
    return "chat"


def plan_ui_steps(chat_model, user_text: str) -> tuple[list[dict[str, Any]], str]:
    """Use LLM to generate UI steps and summary."""
    from langchain_core.messages import HumanMessage, SystemMessage

    normalized = normalize_message_text(user_text)
    # Deterministic shortcut: screenshot-like commands should not depend on LLM parsing.
    if re.search(r"(?:\bscreenshot\b|\bscreen\s*shot\b|截屏|截图|截个图|拍屏)", normalized, re.I):
        return (
            [{"action": "screenshot", "all_monitors": True}],
            "Capture screenshots from all monitors.",
        )

    out = chat_model.invoke(
        [
            SystemMessage(content=PLANNER_SYSTEM),
            HumanMessage(content=user_text),
        ]
    )
    raw = (out.content or "").strip()
    data = parse_json_object(raw) or {}
    steps = data.get("steps")
    summary = str(data.get("summary", "")).strip()
    if not isinstance(steps, list):
        steps = []
    clean: list[dict[str, Any]] = []
    for s in steps:
        if isinstance(s, dict) and str(s.get("action", "")).lower() in ALLOWED_ACTIONS:
            clean.append(dict(s))
    return clean, summary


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
    title_substring: str | None,
    process_name: str | None,
) -> Any | None:
    """Find a visible top-level window by title substring and/or process name."""
    title_sub = (title_substring or "").strip().lower()
    proc_want = _normalize_exe(process_name) if (process_name or "").strip() else ""

    if not title_sub and not proc_want:
        return None

    d = Desktop(backend=backend)
    process_only_candidate: Any | None = None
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
                title = (w.window_text() or "")
                if title_sub not in title.lower():
                    continue
            return w
        except Exception:
            continue
    # Browser/site tasks may pass an optimistic title_substring that does not
    # exist yet (for example target site not opened). Fall back to process-only.
    if process_only_candidate is not None:
        return process_only_candidate
    return None


def _foreground_window(backend: str):
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        raise RuntimeError("Unable to get foreground window")
    return Application(backend=backend).connect(handle=hwnd).top_window()


def _focus_window(
    backend: str,
    title_substring: str | None,
    process_name: str | None,
) -> str:
    w = _find_top_window(backend, title_substring, process_name)
    if w is None:
        raise RuntimeError(
            f"Window not found: title_substring={title_substring!r} process_name={process_name!r}"
        )
    w.set_focus()
    try:
        t = w.window_text()
    except Exception:
        t = title_substring or process_name or "?"
    return f"Focused: {t[:120]}"


def _type_text(
    backend: str,
    title_substring: str | None,
    process_name: str | None,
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


def _click_named(backend: str, name: str, control_type: str | None) -> str:
    win = _foreground_window(backend)
    title_re = f".*{re.escape(name)}.*"
    types_order: list[str | None]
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
    last_err: Exception | None = None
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
    title_substring: str | None,
    process_name: str | None,
    all_monitors: bool,
) -> tuple[str, str]:
    """Capture PNG and return (file_path, log_line)."""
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


def execute_steps(backend: str, steps: list[dict[str, Any]]) -> tuple[str, list[str]]:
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
                # Backward-compatible behavior: if no specific window is requested and
                # planner does not set all_monitors, capture all monitors by default.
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
