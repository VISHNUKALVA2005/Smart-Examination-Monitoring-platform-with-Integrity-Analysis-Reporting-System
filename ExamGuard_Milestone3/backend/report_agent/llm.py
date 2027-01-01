"""LLM factory. Provider is chosen by env vars so teammates can use whichever key they have.

  AI_REPORT_PROVIDER = anthropic | openai | google | ollama | none   (default: none -> template only)
  AI_REPORT_MODEL    = model name for that provider
Install only the provider package you need (see requirements.txt).
"""
from __future__ import annotations

import os

DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5"}


class LLMConfigError(RuntimeError):
    pass


def build_llm(provider: str | None = None, model: str | None = None, temperature: float = 0.0):
    provider = (provider or os.getenv("AI_REPORT_PROVIDER", "none")).strip().lower()
    if provider in ("", "none", "template"):
        return None
    model = model or os.getenv("AI_REPORT_MODEL") or DEFAULT_MODELS.get(provider)
    if not model:
        raise LLMConfigError(f"Set AI_REPORT_MODEL for provider '{provider}'")
    try:
        if provider == "anthropic":
            from langchain_anthropic import ChatAnthropic
            return ChatAnthropic(model=model, temperature=temperature, max_tokens=500, timeout=30, max_retries=1)
        if provider == "openai":
            from langchain_openai import ChatOpenAI
            return ChatOpenAI(model=model, temperature=temperature, max_tokens=500, timeout=30, max_retries=1)
        if provider == "google":
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(model=model, temperature=temperature, max_output_tokens=500)
        if provider == "ollama":
            from langchain_ollama import ChatOllama
            return ChatOllama(model=model, temperature=temperature)
    except ImportError as exc:
        raise LLMConfigError(f"Provider package for '{provider}' is not installed: {exc}") from exc
    raise LLMConfigError(f"Unknown AI_REPORT_PROVIDER '{provider}'")
