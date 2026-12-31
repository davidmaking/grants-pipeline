from __future__ import annotations

from ..settings import Settings
from .base import LLM, BudgetExceeded, LLMError


def make_llm(settings: Settings) -> LLM:
    """Pick the provider named by LLM_PROVIDER."""
    if settings.llm_provider == "anthropic":
        from .anthropic_provider import ClaudeLLM

        return ClaudeLLM(settings.anthropic_model, budget_usd=settings.llm_budget_usd)
    if settings.llm_provider == "groq":
        from .groq_provider import GroqLLM

        return GroqLLM(settings.groq_model, settings.llm_min_interval)
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r} (use groq or anthropic)")


__all__ = ["LLM", "BudgetExceeded", "LLMError", "make_llm"]
