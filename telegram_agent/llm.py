"""
Build a LangChain chat model from configuration:
Supports Ollama (local), DeepSeek / Qwen (OpenAI-compatible APIs), and Google Gemini.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel

from telegram_agent.config import Settings


def _openai_compatible_base(base_url: str) -> str:
    base = base_url.rstrip("/")
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    return base


def build_chat_model(settings: Settings) -> BaseChatModel:
    provider = settings.llm_provider
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=settings.llm_temperature,
        )
    if provider == "deepseek":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.deepseek_model,
            api_key=settings.deepseek_api_key,
            base_url=_openai_compatible_base(settings.deepseek_base_url),
            temperature=settings.llm_temperature,
        )
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.gemini_api_key,
            temperature=settings.llm_temperature,
        )
    if provider == "qwen":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.qwen_model,
            api_key=settings.qwen_api_key,
            base_url=_openai_compatible_base(settings.qwen_base_url),
            temperature=settings.llm_temperature,
        )
    raise ValueError(f"Unknown LLM_PROVIDER: {provider}")
