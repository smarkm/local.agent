"""
macOS UI automation via Quartz window listing, osascript focus, pynput keys, and screencapture.
"""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Tuple

import psutil
from pynput.keyboard import Controller, Key, KeyCode
from Quartz import (
    CGWindowListCopyWindowInfo,
    kCGNullWindowID,
    kCGWindowListExcludeDesktopElements,
    kCGWindowListOptionOnScreenOnly,
)

from telegram_agent.ui_common import (
    ALLOWED_ACTIONS,
    _CURSOR_FOCUS_ONLY,
    _extract_cursor_instruction,
    normalize_message_text,
)

logger = logging.getLogger(__name__)

# ⌘↩ is sent more reliably with explicit press order than the generic parser for some Electron views.
_SUBMIT_CMD_RETURN_RE = re.compile(r"^\^\{(ENTER|RETURN)\}$", re.I)

_kb = Controller()

# Maps pywinauto-style brace names to pynput Key
_BRACE_KEYS: dict[str, Key] = {
    "ENTER": Key.enter,
    "RETURN": Key.enter,
    "TAB": Key.tab,
    "ESC": Key.esc,
    "ESCAPE": Key.esc,
    "SPACE": Key.space,
    "BACKSPACE": Key.backspace,
    "DELETE": Key.delete,
    "UP": Key.up,
    "DOWN": Key.down,
    "LEFT": Key.left,
    "RIGHT": Key.right,
    "HOME": Key.home,
    "END": Key.end,
    "PAGE_UP": Key.page_up,
    "PAGE_DOWN": Key.page_down,
}


def _norm_proc(s: str) -> str:
    x = (s or "").strip().lower()
    if x.endswith(".exe"):
        x = x[:-4]
    return x


def _process_exe_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, ValueError, TypeError):
        return ""


def _proc_matches(want_raw: str, got: str) -> bool:
    want = _norm_proc(want_raw)
    if not want:
        return True
    g = _norm_proc(got)
    if want == g:
        return True
    if want in g or g in want:
        return True
    return False


def _cg_windows() -> list[dict[str, Any]]:
    opts = kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements
    raw = CGWindowListCopyWindowInfo(opts, kCGNullWindowID)
    return list(raw) if raw else []


def _window_area(bounds: object) -> int:
    """Pixel area from Quartz kCGWindowBounds (dict-like with Width/Height)."""
    if bounds is None:
        return 0
    candidates: list[Any] = [bounds]
    try:
        candidates.append(dict(bounds))  # type: ignore[arg-type,call-overload]
    except Exception:
        pass
    for src in candidates:
        for wkey, hkey in (("Width", "Height"), ("width", "height")):
            try:
                w = float(src[wkey])  # type: ignore[index]
                h = float(src[hkey])  # type: ignore[index]
            except Exception:
                continue
            if w > 0 and h > 0:
                return int(w * h)
    return 0


def _iter_visible_windows():
    for w in _cg_windows():
        try:
            layer = w.get("kCGWindowLayer", w.get("Layer", 0))
            try:
                layer_i = int(layer) if layer is not None else 0
            except (TypeError, ValueError):
                layer_i = 0
            if layer_i != 0:
                continue
            owner = w.get("kCGWindowOwnerName") or w.get("OwnerName") or ""
            title = w.get("kCGWindowName") or w.get("Name") or ""
            pid_r = w.get("kCGWindowOwnerPID", w.get("Owner PID"))
            wid_r = w.get("kCGWindowNumber", w.get("WindowNumber"))
            if pid_r is None or wid_r is None:
                continue
            pid = int(pid_r)
            wid = int(wid_r)
            t = str(title).strip()
            own = str(owner).strip()
            if not t and not own:
                continue
            pname = _process_exe_name(pid) or own
            b = w.get("kCGWindowBounds") or w.get("Bounds")
            area = _window_area(b)
            yield {
                "pid": pid,
                "wid": wid,
                "title": t,
                "owner": own,
                "pname": pname,
                "area": area,
                "bounds": b,
            }
        except Exception:
            continue


def _find_window_entry(
    title_substring: Optional[str],
    process_name: Optional[str],
) -> Optional[dict[str, Any]]:
    title_sub = (title_substring or "").strip().lower()
    proc_filter = (process_name or "").strip()

    fallback: Optional[dict[str, Any]] = None
    proc_candidates: list[dict[str, Any]] = []
    for info in _iter_visible_windows():
        pname = info["pname"]
        if proc_filter and not _proc_matches(proc_filter, pname):
            continue
        if not title_sub:
            proc_candidates.append(info)
            continue
        title = (info["title"] or "").lower()
        if title_sub in title:
            return info
        if fallback is None:
            fallback = info
    if not title_sub and proc_candidates:
        titled = [c for c in proc_candidates if (c.get("title") or "").strip()]
        pool = titled if titled else proc_candidates
        return max(
            pool,
            key=lambda x: (
                int(x.get("area") or 0),
                len((x.get("title") or "").strip()),
            ),
        )
    return fallback


def _activate_pid(pid: int) -> None:
    script = (
        'tell application "System Events" to set frontmost of first process '
        f"whose unix id is {int(pid)} to true"
    )
    r = subprocess.run(
        ["/usr/bin/osascript", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        raise RuntimeError(f"Failed to focus process {pid}: {err or 'osascript error'}")


def _app_name_for_osascript(process_exe: str) -> str:
    name = (process_exe or "").strip()
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name or "Cursor"


def _activate_cursor_app(process_exe: str, fallback_pid: int) -> None:
    """Bring Cursor to front via AppleScript app name (more reliable than pid alone for Electron)."""
    appn = _app_name_for_osascript(process_exe)
    script = f'tell application "{appn}" to activate'
    r = subprocess.run(
        ["/usr/bin/osascript", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        logger.warning(
            "osascript activate application failed app=%r err=%s; falling back to pid=%s",
            appn,
            (r.stderr or r.stdout or "").strip(),
            fallback_pid,
        )
        _activate_pid(fallback_pid)


def _tap_key(k: Key) -> None:
    _kb.press(k)
    _kb.release(k)


def _parse_brace(s: str, i: int) -> tuple[str, int]:
    """Return (token, index_after_closing_brace)."""
    j = s.find("}", i + 1)
    if j < 0:
        raise ValueError("Unclosed { in key sequence")
    return s[i + 1 : j], j + 1


def _tap_char(ch: str) -> None:
    if len(ch) != 1:
        raise ValueError("Expected single character")
    vk = KeyCode.from_char(ch)
    _kb.press(vk)
    _kb.release(vk)


def _send_keys_darwin_impl(s: str, *, caret_is_command_for_letters: bool) -> None:
    i = 0
    n = len(s)

    def parse_modifiers(start: int) -> tuple[list[Any], int]:
        """Collect ^ % + prefixes; return (list of modifier keys, next index)."""
        mods: list[Any] = []
        j = start
        while j < n and s[j] in "^%+":
            sym = s[j]
            j += 1
            if sym == "^":
                mods.append("caret")
            elif sym == "%":
                mods.append(Key.alt)
            elif sym == "+":
                mods.append(Key.shift)
        return mods, j

    while i < n:
        if s[i] == "{":
            token, i = _parse_brace(s, i)
            u = token.upper()
            key = _BRACE_KEYS.get(u)
            if key is None:
                raise ValueError(f"Unsupported brace key: {{{token}}}")
            _tap_key(key)
            continue

        mods, j = parse_modifiers(i)
        if j > i:
            i = j
            if i >= n:
                break
            if s[i] == "{":
                token, i = _parse_brace(s, i)
                u = token.upper()
                key = _BRACE_KEYS.get(u)
                if key is None:
                    raise ValueError(f"Unsupported brace key: {{{token}}}")
                hold: list[Any] = []
                for m in mods:
                    if m == "caret":
                        hold.append(Key.cmd if caret_is_command_for_letters else Key.ctrl)
                    else:
                        hold.append(m)
                for h in hold:
                    _kb.press(h)
                try:
                    _tap_key(key)
                finally:
                    for h in reversed(hold):
                        _kb.release(h)
                continue

            ch = s[i]
            i += 1
            if ch == " ":
                ch_to_send = Key.space
                def tap_target() -> None:
                    _tap_key(ch_to_send)

            elif ("a" <= ch.lower() <= "z") or ch.isdigit() or (ch in "!@#$%^&*()-_=+[]{}|;:'\",.<>?/`~"):
                target_ch = ch

                def tap_target() -> None:
                    _tap_char(target_ch)

            else:
                raise ValueError(f"Unsupported key after modifiers: {ch!r}")
            hold2: list[Any] = []
            for m in mods:
                if m == "caret":
                    hold2.append(Key.cmd if caret_is_command_for_letters else Key.ctrl)
                else:
                    hold2.append(m)
            for h in hold2:
                _kb.press(h)
            try:
                tap_target()
            finally:
                for h in reversed(hold2):
                    _kb.release(h)
            continue

        ch = s[i]
        i += 1
        if ch == "~":
            continue
        if ch == "\n":
            _tap_key(Key.enter)
        elif "a" <= ch.lower() <= "z" or ch.isdigit():
            _tap_char(ch)
        else:
            _kb.type(ch)


def _send_keys_darwin(s: str, *, caret_is_command_for_letters: bool) -> None:
    _send_keys_darwin_impl(s, caret_is_command_for_letters=caret_is_command_for_letters)


def _darwin_submit_instruction(submit_keys: str) -> None:
    """Send submit shortcut; use an explicit ⌘↩ sequence when configured that way."""
    sk = (submit_keys or "").strip()
    if _SUBMIT_CMD_RETURN_RE.fullmatch(sk):
        time.sleep(0.06)
        _kb.press(Key.cmd)
        time.sleep(0.06)
        _kb.press(Key.enter)
        time.sleep(0.05)
        _kb.release(Key.enter)
        time.sleep(0.04)
        _kb.release(Key.cmd)
        time.sleep(0.08)
        return
    _send_keys_darwin(sk, caret_is_command_for_letters=True)


def _cursor_agent_focus_and_type(
    process_exe: str,
    open_hotkey: str,
    after_open_keys: str,
    before_type_keys: str,
    panel_delay: float,
    instruction: Optional[str],
    send_enter_after_instruction: bool = True,
    submit_keys: str = "{ENTER}",
    after_type_delay: float = 0.22,
    clipboard_paste: bool = True,
) -> str:
    info = _find_window_entry(None, process_exe)
    if info is None:
        raise RuntimeError(f"Window for app {process_exe!r} not found. Open Cursor first.")
    logger.info(
        "cursor Agent targeting window pid=%s area=%s title=%r process=%r clipboard_paste=%s",
        info["pid"],
        info.get("area"),
        (info.get("title") or "")[:100],
        info.get("pname"),
        clipboard_paste,
    )
    _activate_cursor_app(process_exe, int(info["pid"]))
    time.sleep(0.28)
    if open_hotkey.strip():
        _send_keys_darwin(open_hotkey, caret_is_command_for_letters=True)
    time.sleep(max(0.08, panel_delay))
    extra = (after_open_keys or "").strip()
    if extra:
        _send_keys_darwin(extra, caret_is_command_for_letters=True)
        time.sleep(0.2)
    if instruction:
        pre = (before_type_keys or "").strip()
        if pre:
            _send_keys_darwin(pre, caret_is_command_for_letters=True)
            time.sleep(0.12)
        inject_mode = "pbcopy+Cmd+V" if clipboard_paste else "pynput key events"
        logger.info("cursor Agent injecting instruction chars=%s via %s", len(instruction), inject_mode)
        _inject_instruction_darwin(instruction, use_clipboard=clipboard_paste)
        sk = (submit_keys or "").strip()
        if send_enter_after_instruction and sk:
            time.sleep(max(0.0, float(after_type_delay)))
            _darwin_submit_instruction(sk)
        preview = instruction if len(instruction) <= 1200 else instruction[:1200] + "..."
        sent = (
            f"then submitted keys {sk!r} (injected via {inject_mode}; ^ is Command)"
            if send_enter_after_instruction and sk
            else "without auto-submit (edit and send manually in Cursor)"
        )
        open_part = f"Opened AI panel ({open_hotkey!r}"
        if extra:
            open_part += f", then {extra!r}"
        if pre:
            open_part += f", pre-type {pre!r}"
        open_part += ")"
        return f"{open_part}; {sent}. Raw instruction typed into current focus:\n" + preview

    return (
        f"Focused Cursor and opened AI panel ({open_hotkey!r}"
        + (f", then {extra!r}" if extra else "")
        + "). If input still lands in editor, try CURSOR_AGENT_HOTKEY=^i (Composer) "
        + "or set CURSOR_AGENT_AFTER_OPEN_KEYS={{TAB}} in .env."
    )


def _send_keys_darwin_impl_plain_text(text: str) -> None:
    """Type user-provided instruction without interpreting ^ as modifiers."""
    for ch in text:
        if ch == "\n":
            _tap_key(Key.enter)
        else:
            _kb.type(ch)
        time.sleep(0.002)


def _pbcopy_utf8(text: str) -> None:
    subprocess.run(
        ["/usr/bin/pbcopy"],
        input=text.encode("utf-8"),
        check=True,
        timeout=60,
    )


def _paste_cmd_v_darwin() -> None:
    _kb.press(Key.cmd)
    time.sleep(0.05)
    _tap_char("v")
    time.sleep(0.04)
    _kb.release(Key.cmd)
    time.sleep(0.08)


def _inject_instruction_darwin(instruction: str, *, use_clipboard: bool) -> None:
    """Electron/Chrome chat inputs often ignore synthetic Unicode typing; pbcopy+⌘V is more reliable."""
    if not use_clipboard:
        _send_keys_darwin_impl_plain_text(instruction)
        return
    try:
        _pbcopy_utf8(instruction)
    except Exception as exc:
        logger.warning("pbcopy failed, falling back to pynput typing: %s", exc)
        _send_keys_darwin_impl_plain_text(instruction)
        return
    time.sleep(0.06)
    _paste_cmd_v_darwin()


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
    clipboard_paste: bool = True,
) -> Optional[Tuple[str, list[str]]]:
    del backend
    raw = (user_text or "").strip()
    t = normalize_message_text(raw)
    if not t:
        return None
    proc = (process_exe or "").strip() or "Cursor"

    if _CURSOR_FOCUS_ONLY.match(t):
        try:
            msg = _cursor_agent_focus_and_type(
                proc,
                open_hotkey,
                after_open_keys,
                before_type_keys,
                panel_delay,
                instruction=None,
                send_enter_after_instruction=False,
                submit_keys=submit_keys,
                after_type_delay=after_type_delay,
                clipboard_paste=clipboard_paste,
            )
            logger.info("cursor direct dispatch succeeded (focus-only, macOS)")
            return (f"[Cursor Agent][Direct]\n{msg}", [])
        except Exception as exc:
            logger.exception("Cursor Agent focus-only failed (macOS)")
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
            proc,
            open_hotkey,
            after_open_keys,
            before_type_keys,
            panel_delay,
            instruction=ins,
            send_enter_after_instruction=send_enter_after_instruction,
            submit_keys=submit_keys,
            after_type_delay=after_type_delay,
            clipboard_paste=clipboard_paste,
        )
        logger.info("cursor direct dispatch succeeded instruction_chars=%s (macOS)", len(ins))
        return (f"[Cursor Agent][Direct]\n{msg}", [])
    except Exception as exc:
        logger.exception("Cursor Agent input failed (macOS)")
        return (f"[Cursor Agent] Failed: {exc}", [])


def _focus_window(title_substring: Optional[str], process_name: Optional[str]) -> str:
    info = _find_window_entry(title_substring, process_name)
    if info is None:
        raise RuntimeError(
            f"Window not found: title_substring={title_substring!r} process_name={process_name!r}"
        )
    _activate_pid(int(info["pid"]))
    label = (info["title"] or info["pname"] or "?")[:120]
    return f"Focused: {label}"


def _type_text(title_substring: Optional[str], process_name: Optional[str], text: str) -> str:
    if title_substring or process_name:
        info = _find_window_entry(title_substring, process_name)
        if info is None:
            raise RuntimeError(f"Window not found: title={title_substring!r} process={process_name!r}")
        _activate_pid(int(info["pid"]))
        time.sleep(0.08)
    _send_keys_darwin_impl_plain_text(text)
    return "Typed text"


def _send_keys_raw(keys: str) -> str:
    _send_keys_darwin(keys, caret_is_command_for_letters=True)
    return f"Sent keys: {keys!r}"


def _click_unsupported(action: str) -> str:
    return (
        f"{action} is not supported on macOS in this agent "
        "(no Windows UIA tree). Prefer keyboard shortcuts or type_text."
    )


def _list_visible_windows(max_count: int) -> str:
    lines: list[str] = []
    for info in _iter_visible_windows():
        pname = _norm_proc(info["pname"]) or "?"
        title = (info["title"] or "").replace("\n", " ").replace("\r", "").strip()
        if not title:
            title = f"({info['owner'] or 'untitled'})"
        lines.append(f"[{pname}] {title[:240]}")
        if len(lines) >= max_count:
            break
    return "\n".join(lines) if lines else "(no visible windows or cannot enumerate)"


def _take_screenshot(
    title_substring: Optional[str],
    process_name: Optional[str],
    all_monitors: bool,
) -> Tuple[str, str]:
    import mss
    import mss.tools

    out = Path(tempfile.gettempdir()) / f"agent_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"

    def _full_virtual_screen_mss() -> Tuple[str, str]:
        """Always use monitors[0]: full virtual desktop spanning every display."""
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])
            mss.tools.to_png(shot.rgb, shot.size, output=str(out))
        return str(out), f"Captured screenshot (full virtual desktop): {out}"

    if title_substring or process_name:
        info = _find_window_entry(title_substring, process_name)
        if info is None:
            raise RuntimeError(f"Window not found: title={title_substring!r} process={process_name!r}")
        wid = int(info["wid"])
        logger.info(
            "screenshot window wid=%s pid=%s title=%r process=%r area=%s",
            wid,
            info.get("pid"),
            (info.get("title") or "")[:80],
            info.get("pname"),
            info.get("area"),
        )
        r = subprocess.run(
            ["/usr/bin/screencapture", "-l", str(wid), "-x", "-t", "png", str(out)],
            capture_output=True,
            text=True,
            check=False,
        )
        ok = r.returncode == 0 and out.is_file()
        size = out.stat().st_size if ok else 0
        # Tiny file usually means permission issue, wrong layer, or compositor glitch.
        if ok and size >= 2000:
            return str(out), f"Captured screenshot (window id {wid}): {out}"

        err = (r.stderr or r.stdout or "").strip()
        if not ok:
            logger.warning("screencapture -l failed wid=%s err=%s rc=%s", wid, err, r.returncode)
        else:
            logger.warning("screencapture -l produced tiny file (%s bytes) wid=%s; falling back", size, wid)
        try:
            out.unlink()
        except OSError:
            pass
        path, msg = _full_virtual_screen_mss()
        return path, msg + f" (window capture failed or empty for wid={wid}; grant Screen Recording to the terminal running the bot)"

    path, msg = _full_virtual_screen_mss()
    if not all_monitors:
        msg += " (note: full virtual desktop is always used on macOS so secondary-monitor windows are visible)"
    return path, msg


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    s = str(val).strip().lower()
    return s in ("1", "true", "yes", "y", "on")


def execute_steps(backend: str, steps: list[dict[str, Any]]) -> Tuple[str, list[str]]:
    del backend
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
                lines.append(f"Step {i}: {_focus_window(ts, pn)}")
            elif action == "type_text":
                txt = str(step.get("text", ""))
                ts = str(step.get("title_substring", "")).strip() or None
                pn = str(step.get("process_name", "")).strip() or None
                lines.append(f"Step {i}: {_type_text(ts, pn, txt)}")
            elif action == "send_keys":
                keys = str(step.get("keys", ""))
                if not keys:
                    raise RuntimeError("send_keys requires keys")
                lines.append(f"Step {i}: {_send_keys_raw(keys)}")
            elif action == "click_button":
                lines.append(f"Step {i}: {_click_unsupported('click_button')}")
            elif action == "click_named":
                lines.append(f"Step {i}: {_click_unsupported('click_named')}")
            elif action == "screenshot":
                ts = str(step.get("title_substring", "")).strip() or None
                pn = str(step.get("process_name", "")).strip() or None
                all_mon_raw = step.get("all_monitors")
                if all_mon_raw is None and not ts and not pn:
                    all_mon = True
                else:
                    all_mon = _parse_bool(all_mon_raw)
                path, msg = _take_screenshot(ts, pn, all_mon)
                media_paths.append(path)
                lines.append(f"Step {i}: {msg}")
            elif action == "list_windows":
                mc = step.get("max_count", 40)
                try:
                    mc_i = int(mc)
                except (TypeError, ValueError):
                    mc_i = 40
                mc_i = max(1, min(80, mc_i))
                lines.append(f"Step {i}:\n{_list_visible_windows(mc_i)}")
        except Exception as exc:
            logger.exception("UI step failed (macOS)")
            lines.append(f"Step {i} failed ({action}): {exc}")
    text = "\n".join(lines) if lines else "(no valid steps)"
    return text, media_paths
