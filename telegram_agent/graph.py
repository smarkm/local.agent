"""
LangGraph: Telegram text → LLM chat or local UI automation (Windows / macOS).
"""

from __future__ import annotations

import logging
from typing import Literal, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph

from telegram_agent.ui_runner import (
    classify_intent,
    execute_steps,
    normalize_message_text,
    plan_ui_steps,
    should_force_ui,
    try_cursor_agent_dispatch,
)

logger = logging.getLogger(__name__)


class AgentState(TypedDict, total=False):
    chat_id: int
    user_id: int
    message_id: int
    text: str
    route: Literal["chat", "ui"]
    reply_text: str
    # UI textlocaltext,text bot text Telegram textoptionaltext
    media_paths: list[str]


def build_agent_graph(
    chat_model: BaseChatModel,
    system_prompt: str,
    ui_backend: str = "uia",
    cursor_process_name: str = "Cursor.exe",
    cursor_agent_hotkey: str = "^l",
    cursor_agent_after_open_keys: str = "",
    cursor_agent_before_type_keys: str = "",
    cursor_agent_panel_delay: float = 0.45,
    cursor_agent_send_enter: bool = True,
    cursor_agent_submit_keys: str = "{ENTER}",
    cursor_agent_after_type_delay: float = 0.22,
    cursor_agent_clipboard_paste: bool = False,
):
    def classify(state: AgentState) -> AgentState:
        text = (state.get("text") or "").strip()
        if not text:
            return {**state, "route": "chat"}
        if should_force_ui(text):
            logger.info("classify: route=ui(should_force_ui)")
            return {**state, "route": "ui"}
        try:
            r = classify_intent(chat_model, text)
            if r not in ("chat", "ui"):
                r = "chat"
            logger.info("classify: route=%s(LLM text)", r)
            return {**state, "route": r}
        except Exception as exc:
            logger.warning("text,text chat: %s", exc)
            return {**state, "route": "chat"}

    def llm_chat(state: AgentState) -> AgentState:
        text = (state.get("text") or "").strip()
        if not text:
            return {**state, "reply_text": "(text)", "media_paths": []}
        try:
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=text),
            ]
            out = chat_model.invoke(messages)
            content = (out.content or "").strip()
            if not content:
                content = "(text)"
            return {**state, "reply_text": content, "media_paths": []}
        except Exception:
            logger.exception("LLM text")
            return {
                **state,
                "reply_text": "text,text Ollama / DeepSeek text.",
                "media_paths": [],
            }

    def ui_run(state: AgentState) -> AgentState:
        text = (state.get("text") or "").strip()
        if not text:
            return {**state, "reply_text": "(text)", "media_paths": []}
        nt = normalize_message_text(text)
        logger.info(
            "ui_run text raw_len=%s norm_len=%s norm_repr=%r",
            len(text),
            len(nt),
            nt,
        )
        dispatched = try_cursor_agent_dispatch(
            text,
            ui_backend,
            cursor_process_name,
            cursor_agent_hotkey,
            cursor_agent_after_open_keys,
            cursor_agent_before_type_keys,
            cursor_agent_panel_delay,
            send_enter_after_instruction=cursor_agent_send_enter,
            submit_keys=cursor_agent_submit_keys,
            after_type_delay=cursor_agent_after_type_delay,
            clipboard_paste=cursor_agent_clipboard_paste,
        )
        if dispatched is not None:
            body, media_paths = dispatched
            logger.info("ui_run: text Cursor text(text LLM text)")
            return {**state, "reply_text": body, "media_paths": media_paths}
        logger.info("ui_run: no direct Cursor dispatch; planning UI steps for this platform")
        try:
            steps, summary = plan_ui_steps(chat_model, text)
            header = f"[UI] {summary}\n" if summary else "[UI]\n"
            body, media_paths = execute_steps(ui_backend, steps)
            return {**state, "reply_text": header + body, "media_paths": media_paths}
        except Exception:
            logger.exception("UI text")
            return {
                **state,
                "reply_text": "UItext,text,text.",
                "media_paths": [],
            }

    def route_after_classify(state: AgentState) -> str:
        return state.get("route") or "chat"

    graph = StateGraph(AgentState)
    graph.add_node("classify", classify)
    graph.add_node("llm_chat", llm_chat)
    graph.add_node("ui_run", ui_run)
    graph.set_entry_point("classify")
    graph.add_conditional_edges(
        "classify",
        route_after_classify,
        {"chat": "llm_chat", "ui": "ui_run"},
    )
    graph.add_edge("llm_chat", END)
    graph.add_edge("ui_run", END)
    return graph.compile()
