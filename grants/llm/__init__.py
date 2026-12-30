from __future__ import annotations

from ..settings import Settings
from .base import LLM, LLMError


def make_llm(settings: Settings) -> LLM:
    """Pick the provider named by LLM_PROVIDER."""
    if settings.llm_provider == "anthropic":
        from .anthropic_provider import ClaudeLLM

        return ClaudeLLM(settings.anthropic_model)
    if settings.llm_provider == "groq":
        from .groq_provider import GroqLLM

        return GroqLLM(settings.groq_model, settings.llm_min_interval)
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r} (use groq or anthropic)")


__all__ = ["LLM", "LLMError", "make_llm"]
