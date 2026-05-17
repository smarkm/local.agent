import os
import sys
from dataclasses import dataclass
from typing import FrozenSet, Literal, Optional

from dotenv import load_dotenv

from telegram_agent.security import parse_user_id_allowlist

load_dotenv()

LLMProvider = Literal["ollama", "deepseek", "gemini", "qwen"]


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.getenv(name)
    if v is None:
        return default
    s = v.strip()
    return s if s else default

@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_proxy: Optional[str]
    # text None text:text Telegram user_id text bot(text from_user.id)
    telegram_allowed_user_ids: Optional[FrozenSet[int]]
    # text(text LLM / text UI text)
    telegram_max_message_chars: int

    llm_provider: LLMProvider
    llm_temperature: float
    llm_system_prompt: str

    ollama_base_url: str
    ollama_model: str

    deepseek_api_key: Optional[str]
    deepseek_base_url: str
    deepseek_model: str

    gemini_api_key: Optional[str]
    gemini_model: str

    qwen_api_key: Optional[str]
    qwen_base_url: str
    qwen_model: str

    # pywinauto:uia(text)text win32
    ui_backend: str

    # Cursor:text,text Chat/Agent text,text(textinput box),text
    cursor_process_name: str
    cursor_agent_hotkey: str
    cursor_agent_after_open_keys: str
    # Keys sent immediately before typing the Telegram instruction (optional; e.g. clear composer)
    cursor_agent_before_type_keys: str
    cursor_agent_panel_delay: float
    # text Cursor textinput boxtext Enter text(text)
    cursor_agent_send_enter: bool
    # pywinauto / darwin key seq after instruction (e.g. {ENTER}, ^{RETURN} on macOS for ⌘↩)
    cursor_agent_submit_keys: str
    # Seconds to wait after typing/paste before submit (helps Electron / webview inputs)
    cursor_agent_after_type_delay: float
    # macOS: put instruction on clipboard and Cmd+V (Electron chat often ignores pynput.type)
    cursor_agent_clipboard_paste: bool

    @classmethod
    def from_env(cls) -> "Settings":
        token = _env("TELEGRAM_BOT_TOKEN", "")
        if not token:
            raise RuntimeError(
                "text TELEGRAM_BOT_TOKEN.text .env.example text .env text token."
            )

        proxy = _env("TELEGRAM_PROXY") or None

        allowed_users = parse_user_id_allowlist(_env("TELEGRAM_ALLOWED_USER_IDS"))

        max_msg_s = _env("TELEGRAM_MAX_MESSAGE_CHARS", "12000") or "12000"
        try:
            max_message_chars = int(max_msg_s)
        except ValueError as e:
            raise RuntimeError("TELEGRAM_MAX_MESSAGE_CHARS text") from e
        if max_message_chars < 256 or max_message_chars > 100_000:
            raise RuntimeError("TELEGRAM_MAX_MESSAGE_CHARS text 256~100000 text")

        raw_provider = (_env("LLM_PROVIDER", "ollama") or "ollama").lower()
        if raw_provider not in ("ollama", "deepseek", "gemini", "qwen"):
            raise RuntimeError(
                f"LLM_PROVIDER text ollama,deepseek,gemini text qwen,text: {raw_provider!r}"
            )
        provider: LLMProvider = raw_provider  # type: ignore[assignment]

        temp_s = _env("LLM_TEMPERATURE", "0.7")
        try:
            temperature = float(temp_s) if temp_s is not None else 0.7
        except ValueError as e:
            raise RuntimeError("LLM_TEMPERATURE text") from e

        system_prompt = _env(
            "LLM_SYSTEM_PROMPT",
            "You are an assistant that chats with users via Telegram. "
            "Be concise, accurate, and friendly. "
            "Unless the user explicitly asks otherwise, always reply in the same language as the user's latest message. "
            "If the request is conceptual or unrelated to local UI operation, answer directly; "
            "do not claim browser operation is unavailable, because UI requests are handled by another automation channel.",
        ) or (
            "You are an assistant that chats with users via Telegram. "
            "Be concise, accurate, and friendly. "
            "Unless the user explicitly asks otherwise, always reply in the same language as the user's latest message. "
            "If the request is conceptual or unrelated to local UI operation, answer directly; "
            "do not claim browser operation is unavailable, because UI requests are handled by another automation channel."
        )

        ollama_base = _env("OLLAMA_BASE_URL", "http://127.0.0.1:11434") or "http://127.0.0.1:11434"
        ollama_model = _env("OLLAMA_MODEL", "llama3.2") or "llama3.2"

        deepseek_key = _env("DEEPSEEK_API_KEY") or None
        deepseek_base = _env("DEEPSEEK_BASE_URL", "https://api.deepseek.com") or "https://api.deepseek.com"
        deepseek_model = _env("DEEPSEEK_MODEL", "deepseek-chat") or "deepseek-chat"

        if provider == "deepseek" and not deepseek_key:
            raise RuntimeError(
                "LLM_PROVIDER=deepseek text DEEPSEEK_API_KEY(text .env text)."
            )

        gemini_key = _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY") or None
        gemini_model = _env("GEMINI_MODEL", "gemini-2.0-flash") or "gemini-2.0-flash"

        qwen_key = _env("DASHSCOPE_API_KEY") or _env("QWEN_API_KEY") or None
        qwen_base = (
            _env("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
            or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        qwen_model = _env("QWEN_MODEL", "qwen-plus") or "qwen-plus"

        if provider == "gemini" and not gemini_key:
            raise RuntimeError(
                "LLM_PROVIDER=gemini text GEMINI_API_KEY(text GOOGLE_API_KEY,text .env text)."
            )
        if provider == "qwen" and not qwen_key:
            raise RuntimeError(
                "LLM_PROVIDER=qwen text DASHSCOPE_API_KEY(text QWEN_API_KEY,text DashScope)."
            )

        ui_backend = (_env("UI_BACKEND", "uia") or "uia").lower()
        if ui_backend not in ("uia", "win32"):
            raise RuntimeError(f"UI_BACKEND text uia text win32,text: {ui_backend!r}")

        _default_cursor = "Cursor" if sys.platform == "darwin" else "Cursor.exe"
        cursor_proc = _env("CURSOR_PROCESS_NAME", _default_cursor) or _default_cursor
        # Ctrl+K text Cursor text,text;Ctrl+L text Chat
        cursor_hotkey = _env("CURSOR_AGENT_HOTKEY", "^l") or "^l"
        cursor_after = _env("CURSOR_AGENT_AFTER_OPEN_KEYS", "") or ""
        cursor_before_type = _env("CURSOR_AGENT_BEFORE_TYPE_KEYS", "") or ""
        delay_s = _env("CURSOR_AGENT_PANEL_DELAY", "0.45") or "0.45"
        try:
            cursor_delay = float(delay_s)
        except ValueError as e:
            raise RuntimeError("CURSOR_AGENT_PANEL_DELAY text(text)") from e

        send_enter_s = (_env("CURSOR_AGENT_SEND_ENTER", "1") or "1").strip().lower()
        cursor_send_enter = send_enter_s not in ("0", "false", "no", "off", "n")
        _default_submit = "^{RETURN}" if sys.platform == "darwin" else "{ENTER}"
        submit_keys = _env("CURSOR_AGENT_SUBMIT_KEYS", _default_submit) or _default_submit
        delay_after_s = _env("CURSOR_AGENT_AFTER_TYPE_DELAY", "0.22") or "0.22"
        try:
            after_type_delay = float(delay_after_s)
        except ValueError as e:
            raise RuntimeError("CURSOR_AGENT_AFTER_TYPE_DELAY must be a number (seconds)") from e

        clip_s = (_env("CURSOR_AGENT_CLIPBOARD_PASTE", "1" if sys.platform == "darwin" else "0") or "0").strip().lower()
        cursor_clipboard = clip_s not in ("0", "false", "no", "off", "n")

        return cls(
            telegram_bot_token=token,
            telegram_proxy=proxy,
            telegram_allowed_user_ids=allowed_users,
            telegram_max_message_chars=max_message_chars,
            llm_provider=provider,
            llm_temperature=temperature,
            llm_system_prompt=system_prompt,
            ollama_base_url=ollama_base,
            ollama_model=ollama_model,
            deepseek_api_key=deepseek_key,
            deepseek_base_url=deepseek_base,
            deepseek_model=deepseek_model,
            gemini_api_key=gemini_key,
            gemini_model=gemini_model,
            qwen_api_key=qwen_key,
            qwen_base_url=qwen_base,
            qwen_model=qwen_model,
            ui_backend=ui_backend,
            cursor_process_name=cursor_proc,
            cursor_agent_hotkey=cursor_hotkey,
            cursor_agent_after_open_keys=cursor_after,
            cursor_agent_before_type_keys=cursor_before_type,
            cursor_agent_panel_delay=cursor_delay,
            cursor_agent_send_enter=cursor_send_enter,
            cursor_agent_submit_keys=submit_keys,
            cursor_agent_after_type_delay=after_type_delay,
            cursor_agent_clipboard_paste=cursor_clipboard,
        )
