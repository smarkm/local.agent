"""
Shared UI routing, intent classification, and planner prompts (no OS-specific imports).
"""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Optional

from telegram_agent.jsonutil import parse_json_object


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

_UI_FORCE_PATTERNS = [
    re.compile(r"find\s*.+\s*and\s*click", re.I),
    re.compile(r"(switch|go to|open)\s*.{0,20}(tab|browser)", re.I),
    re.compile(r"browser\s*tab", re.I),
    # Open website / URL (English + Chinese) — broader than "open ... browser"
    re.compile(r"(打开|访问|浏览|跳转).{0,30}(https?://|www\.)", re.I),
    re.compile(r"(打开|访问|浏览).{0,15}(网站|网页|链接|网址)", re.I),
    re.compile(r"在.{0,12}浏览器.{0,12}(打开|访问)", re.I),
    re.compile(r"\b(open|visit|goto|navigate|browse)\s+https?://", re.I),
    re.compile(r"\b(open|visit|goto)\s+www\.", re.I),
    re.compile(r"\b(open|visit)\s+[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\b", re.I),
    re.compile(r"^\s*https?://\S+", re.I),
    re.compile(
        r"(click|double click|right click)\s*.{0,30}(button|link|file|tab|menu item|entry)",
        re.I,
    ),
    re.compile(r"(focus|activate)\s*.{0,15}window", re.I),
    re.compile(r"^\s*(press|hit)\s*(Ctrl|Alt|Shift|shortcut)", re.I),
    re.compile(r"(screen\s*shot|screenshot)", re.I),
    re.compile(r"(截屏|截图|截个图|拍屏)", re.I),
    re.compile(r"(list|enumerate).{0,8}(window|app)", re.I),
    re.compile(r"(?:focus|open|activate)\s*cursor(?:\s*agent)?", re.I),
    re.compile(r"ask\s*cursor", re.I),
    re.compile(r"in\s*cursor", re.I),
    re.compile(r"cursor\s*help\s*me", re.I),
    re.compile(r"(?:tell|send\s*to)\s*cursor", re.I),
    re.compile(r"(?:via|use)\s*cursor", re.I),
    re.compile(r"^cursor\s+", re.I | re.M),
]


def _is_explanatory_open_https_mention(normalized: str) -> bool:
    """User is likely asking a question, not demanding browser automation."""
    if not re.search(r"\bopen\s+https?://", normalized, re.I):
        return False
    if re.match(r"^\s*解释", normalized):
        return True
    if re.match(r"^\s*(说明|什么是|何为|告诉我|讲解|聊聊)(?:一下|下)?\s*", normalized):
        return True
    if re.match(r"^\s*(explain|what\s+is|why\s+is|tell\s+me)\b", normalized, re.I):
        return True
    return False


def should_force_ui(user_text: str) -> bool:
    t = normalize_message_text(user_text)
    if not t:
        return False
    if _is_explanatory_open_https_mention(t):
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


_PLANNER_WINDOWS = """You are a Windows desktop automation planner.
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


_PLANNER_DARWIN = """You are a macOS desktop automation planner.
The user has confirmed they want local UI automation. You must output executable steps.
Do not refuse with phrases like "I cannot operate your computer".

If a message starts with "cursor " and is a concrete task (not a question), it is usually
already dispatched directly to Cursor Agent input. Do not plan extra accessibility-tree clicking
unless the user explicitly asks for it.

Output one JSON object only (no Markdown):
{"steps":[{"action":string,"title_substring":string(optional),"process_name":string(optional),"text":string(optional),"button":string(optional),"name":string(optional),"control_type":string(optional),"keys":string(optional),"all_monitors":boolean(optional),"max_count":integer(optional)}],"summary":string}

Allowed actions (lowercase) and only these:
- focus_window: provide at least title_substring or process_name. process_name is the app name (for example Cursor, Google Chrome, Safari, Firefox, Arc).
- type_text: requires text. title_substring/process_name are optional and can focus a window first.
- send_keys: use the same placeholder syntax as Windows planning (^ for primary modifier, % Alt/Option, + Shift, brace tokens like {ENTER}, {TAB}). On macOS the runtime maps ^+letter to Command+letter for normal app shortcuts, while ^{TAB} stays Control+Tab for tab switching.
- click_button / click_named: not reliably supported on macOS in this agent; avoid unless unavoidable and prefer keyboard flows.
- screenshot: capture window by title_substring/process_name, or full monitors when all_monitors=true.
- list_windows: list visible windows (with process names). max_count defaults to 40.

When the user asks to open a website in a browser, prefer this sequence:
1) focus_window on browser process (Google Chrome / Safari / Firefox / Arc),
2) send_keys with ^t (new tab; mapped to Command+T on macOS),
3) type_text with the URL,
4) send_keys with {ENTER}.

Order steps by execution sequence. If no reliable decomposition is possible, set steps to [] and explain in summary.
"""


def planner_system() -> str:
    if sys.platform == "win32":
        return _PLANNER_WINDOWS
    if sys.platform == "darwin":
        return _PLANNER_DARWIN
    return _PLANNER_DARWIN


_CURSOR_FOCUS_ONLY = re.compile(r"^(?:focus|open|activate)\s*cursor(?:\s*agent)?\s*$", re.I)

_LEADING_CURSOR_VERBATIM = re.compile(r"^\s*cursor(?:\s+|:\s*)(.+)\s*$", re.I | re.S)

_CURSOR_FAQ_REST = re.compile(
    r"^(what is|how|why|which|can i|is it|introduce|difference)",
    re.I,
)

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


def _leading_cursor_directive(user_text: str) -> Optional[str]:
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


def _extract_cursor_instruction(user_text: str) -> Optional[str]:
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


def _strip_url_trailing_punct(url: str) -> str:
    return (url or "").rstrip(".,;:!?，。！？」)'\"）】〉〉")


def extract_browser_url(user_text: str) -> Optional[str]:
    """Best-effort URL for focus_tab + type_text; None if nothing usable."""
    n = normalize_message_text(user_text)
    if not n:
        return None
    m = re.search(r"https?://[^\s<>\[\]()\"'，。]+", n, re.I)
    if m:
        return _strip_url_trailing_punct(m.group(0))
    m = re.search(r"\bwww\.[^\s<>\[\]()\"'，。]+", n, re.I)
    if m:
        return _strip_url_trailing_punct("https://" + m.group(0))
    m = re.search(
        r"(?:打开|open|访问|visit)\s+([a-z0-9][a-z0-9.-]*\.[a-z]{2,}[^\s<>\[\]()\"'，。]*)",
        n,
        re.I,
    )
    if m:
        raw = m.group(1).strip()
        if not raw.lower().startswith("http"):
            raw = "https://" + raw
        return _strip_url_trailing_punct(raw)
    m = re.search(
        r"(?:打开网站|打开网页|访问网站)\s+([a-z0-9][a-z0-9.-]*\.[a-z]{2,}[^\s<>\[\]()\"'，。]*)",
        n,
        re.I,
    )
    if m:
        raw = m.group(1).strip()
        if not raw.lower().startswith("http"):
            raw = "https://" + raw
        return _strip_url_trailing_punct(raw)
    return None


def _message_is_essentially_just_url(normalized: str, url: str) -> bool:
    rest = normalized.replace(url, "")
    u2 = url.removeprefix("https://").removeprefix("http://")
    rest = rest.replace(u2, "")
    rest = re.sub(r"[\s:：，,。.!！?？\-_（）()\[\]【】]+", "", rest).strip()
    return len(rest) < 2


def should_plan_deterministic_open_url(user_text: str, url: Optional[str]) -> bool:
    """True when a fixed step sequence is safer than LLM planning."""
    if not url:
        return False
    n = normalize_message_text(user_text)
    if _is_explanatory_open_https_mention(n):
        return False
    if _message_is_essentially_just_url(n, url):
        return True
    if re.search(r"(打开|访问|浏览|跳转).{0,40}(https?://|www\.)", n):
        return True
    if re.search(r"(打开|访问|浏览).{0,15}(网站|网页|链接|网址)", n):
        return True
    if re.search(r"\bopen\s+(https?://|www\.)", n, re.I):
        return True
    if re.search(r"\bopen\s+[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\b", n, re.I):
        return True
    if re.search(r"\b(visit|goto|navigate|browse)\s+.{0,20}(https?://|www\.)", n, re.I):
        return True
    return False


def default_browser_process_for_ui() -> str:
    """pywinauto wants *.exe on Windows; macOS uses app / Quartz owner names."""
    raw = (os.environ.get("UI_DEFAULT_BROWSER") or "").strip()
    if raw:
        return raw
    if sys.platform == "win32":
        return "chrome.exe"
    return "Google Chrome"


def plan_ui_steps(chat_model, user_text: str) -> tuple[list[dict[str, Any]], str]:
    """Use LLM to generate UI steps and summary."""
    from langchain_core.messages import HumanMessage, SystemMessage

    normalized = normalize_message_text(user_text)
    if re.search(r"(?:\bscreenshot\b|\bscreen\s*shot\b|截屏|截图|截个图|拍屏)", normalized, re.I):
        return (
            [{"action": "screenshot", "all_monitors": True}],
            "Capture screenshots from all monitors.",
        )

    open_url = extract_browser_url(user_text)
    if open_url and should_plan_deterministic_open_url(normalized, open_url):
        browser = default_browser_process_for_ui()
        return (
            [
                {"action": "focus_window", "process_name": browser},
                {"action": "send_keys", "keys": "^t"},
                {"action": "type_text", "text": open_url},
                {"action": "send_keys", "keys": "{ENTER}"},
            ],
            f"Open {open_url} in {browser} (new tab).",
        )

    out = chat_model.invoke(
        [
            SystemMessage(content=planner_system()),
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


__all__ = [
    "ALLOWED_ACTIONS",
    "ROUTER_SYSTEM",
    "classify_intent",
    "default_browser_process_for_ui",
    "extract_browser_url",
    "normalize_message_text",
    "plan_ui_steps",
    "planner_system",
    "should_force_ui",
    "should_plan_deterministic_open_url",
    "_CURSOR_FOCUS_ONLY",
    "_extract_cursor_instruction",
]
