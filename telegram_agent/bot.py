"""
Telegram text:text → LangGraph → text.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Optional

from telegram import InputFile, Update
from telegram.error import NetworkError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest

from telegram_agent.config import Settings
from telegram_agent.graph import AgentState, build_agent_graph
from telegram_agent.llm import build_chat_model
from telegram_agent.logging_setup import setup_logging
from telegram_agent.security import user_is_allowed

setup_logging()
logger = logging.getLogger(__name__)

# text TLS/text(text)
_SEND_RETRIES = 4
_SEND_BACKOFF_SEC = 1.5

BOT_DATA_GRAPH_KEY = "agent_graph"
BOT_DATA_ALLOWED_USER_IDS = "allowed_user_ids"
BOT_DATA_MAX_MESSAGE_CHARS = "max_message_chars"
TELEGRAM_CAPTION_MAX = 1024


async def _send_message_resilient(chat, text: str) -> None:
    delay = _SEND_BACKOFF_SEC
    last: Optional[NetworkError] = None
    for attempt in range(_SEND_RETRIES):
        try:
            await chat.send_message(text)
            return
        except NetworkError as exc:
            last = exc
            logger.warning(
                "text (%s/%s): %s",
                attempt + 1,
                _SEND_RETRIES,
                exc,
            )
            if attempt < _SEND_RETRIES - 1:
                await asyncio.sleep(delay)
                delay *= 1.7
    assert last is not None
    raise last


async def _send_photo_resilient(chat, path: str, caption: Optional[str] = None) -> None:
    delay = _SEND_BACKOFF_SEC
    last: Optional[NetworkError] = None
    for attempt in range(_SEND_RETRIES):
        try:
            with open(path, "rb") as f:
                await chat.send_photo(
                    photo=InputFile(f, filename=os.path.basename(path)),
                    caption=caption[:TELEGRAM_CAPTION_MAX] if caption else None,
                )
            return
        except NetworkError as exc:
            last = exc
            logger.warning(
                "text (%s/%s): %s",
                attempt + 1,
                _SEND_RETRIES,
                exc,
            )
            if attempt < _SEND_RETRIES - 1:
                await asyncio.sleep(delay)
                delay *= 1.7
    assert last is not None
    raise last


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat is None:
        return
    uid = update.effective_user.id if update.effective_user else None
    allowed = context.application.bot_data.get(BOT_DATA_ALLOWED_USER_IDS)
    if not user_is_allowed(uid, allowed):
        logger.warning(
            "text /start user_id=%s chat_id=%s",
            uid,
            update.effective_chat.id,
        )
        return
    _ui_hint = (
        "macOS uses Quartz + pynput for UI (Cursor hotkeys: in .env, ^ maps to Command+key; grant Accessibility to Terminal/Python)."
        if sys.platform == "darwin"
        else "Windows UI uses pywinauto."
    )
    await _send_message_resilient(
        update.effective_chat,
        "Local agent: general chat uses LLM; local desktop control uses your OS automation backend. "
        f"{_ui_hint} "
        'If you send messages like "ask cursor" or "cursor ...", the instruction is forwarded '
        "to local Cursor (default hotkey ^l opens Chat; see .env).",
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat is None or update.message is None:
        return
    chat = update.effective_chat
    msg = update.message
    uid = msg.from_user.id if msg.from_user else None
    allowed = context.application.bot_data.get(BOT_DATA_ALLOWED_USER_IDS)
    if not user_is_allowed(uid, allowed):
        logger.warning(
            "text user_id=%s chat_id=%s",
            uid,
            chat.id,
        )
        return

    max_chars = int(context.application.bot_data.get(BOT_DATA_MAX_MESSAGE_CHARS, 12_000))
    text = msg.text or ""
    if len(text) > max_chars:
        logger.warning(
            "text user_id=%s len=%s max=%s",
            uid,
            len(text),
            max_chars,
        )
        await _send_message_resilient(
            chat,
            f"text({len(text)} text),text {max_chars}.text.",
        )
        return

    logger.info(
        "text Telegram text chat_id=%s message_id=%s utf8_len=%s repr=%r",
        chat.id,
        msg.message_id,
        len(text.encode("utf-8")),
        text,
    )

    graph = context.application.bot_data[BOT_DATA_GRAPH_KEY]

    state: AgentState = {
        "chat_id": chat.id,
        "user_id": msg.from_user.id if msg.from_user else 0,
        "message_id": msg.message_id,
        "text": text,
    }
    # LangGraph text invoke;text
    result = await asyncio.to_thread(graph.invoke, state)
    reply = result.get("reply_text") or ""
    route = result.get("route")
    logger.info(
        "text route=%s reply_len=%s reply_prefix=%r",
        route,
        len(reply),
        reply[:160] if reply else "",
    )
    paths: list[str] = list(result.get("media_paths") or [])
    try:
        if paths:
            if len(paths) == 1:
                cap = reply[:TELEGRAM_CAPTION_MAX] if reply else None
                await _send_photo_resilient(chat, paths[0], cap)
                if len(reply) > TELEGRAM_CAPTION_MAX:
                    await _send_message_resilient(chat, reply[TELEGRAM_CAPTION_MAX:])
            else:
                await _send_message_resilient(chat, reply)
                for p in paths:
                    await _send_photo_resilient(chat, p, None)
        else:
            await _send_message_resilient(chat, reply)
    finally:
        for p in paths:
            try:
                os.unlink(p)
            except OSError:
                pass


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("text", exc_info=context.error)


def main() -> None:
    settings = Settings.from_env()

    async def post_init(application: Application) -> None:
        application.bot_data[BOT_DATA_ALLOWED_USER_IDS] = settings.telegram_allowed_user_ids
        application.bot_data[BOT_DATA_MAX_MESSAGE_CHARS] = settings.telegram_max_message_chars
        chat_model = build_chat_model(settings)
        application.bot_data[BOT_DATA_GRAPH_KEY] = build_agent_graph(
            chat_model,
            settings.llm_system_prompt,
            ui_backend=settings.ui_backend,
            cursor_process_name=settings.cursor_process_name,
            cursor_agent_hotkey=settings.cursor_agent_hotkey,
            cursor_agent_after_open_keys=settings.cursor_agent_after_open_keys,
            cursor_agent_before_type_keys=settings.cursor_agent_before_type_keys,
            cursor_agent_panel_delay=settings.cursor_agent_panel_delay,
            cursor_agent_send_enter=settings.cursor_agent_send_enter,
            cursor_agent_submit_keys=settings.cursor_agent_submit_keys,
            cursor_agent_after_type_delay=settings.cursor_agent_after_type_delay,
            cursor_agent_clipboard_paste=settings.cursor_agent_clipboard_paste,
        )
        logger.info(
            "LLM text: provider=%s",
            settings.llm_provider,
        )
        if settings.telegram_allowed_user_ids:
            logger.info(
                "text: text %s text Telegram user_id",
                len(settings.telegram_allowed_user_ids),
            )
        else:
            logger.warning(
                "text: text TELEGRAM_ALLOWED_USER_IDS,text Agent(text)"
            )

    request = HTTPXRequest(
        connection_pool_size=8,
        connect_timeout=30.0,
        read_timeout=30.0,
        write_timeout=30.0,
        pool_timeout=10.0,
        proxy=settings.telegram_proxy,
    )
    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .request(request)
        .concurrent_updates(True)
        .post_init(post_init)
        .build()
    )
    app.add_error_handler(on_error)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    logger.info("text long polling,text Ctrl+C text")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
