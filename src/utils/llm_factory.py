"""LLM provider factory supporting multiple backends.

Supported providers:
- openai: GPT-4o (default, paid)
- gemini: Gemini 2.0 Flash (free tier: 15 RPM, 1500 RPD)
- groq: Llama 3.3 70B (free tier: 30 RPM, 15K tokens/min)
"""

from __future__ import annotations

import os

from langchain_core.language_models.chat_models import BaseChatModel

# Default models per provider
DEFAULT_MODELS = {
    "openai": "gpt-4o",
    "gemini": "gemini-2.0-flash",
    "groq": "llama-3.3-70b-versatile",
}


def pick_model(provider: str, model: str | None = None) -> str:
    return model or os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider, "gpt-4o")


def get_llm(
    provider: str = "openai",
    model: str | None = None,
    timeout: int = 120,
    temperature: float | None = None,
) -> BaseChatModel:
    """Create an LLM client for the given provider.

    Args:
        provider: One of "openai", "gemini", "groq"
        model: Model name override (falls back to LLM_MODEL, then the provider default)
        timeout: Request timeout in seconds
        temperature: Left at the provider's default unless given
    """
    model_name = pick_model(provider, model)

    options = {} if temperature is None else {"temperature": temperature}

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model_name, timeout=timeout, **options)

    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(model=model_name, timeout=timeout, **options)

    # Default: OpenAI
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=model_name, timeout=timeout, **options)
