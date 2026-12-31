"""Claude via the official Anthropic SDK (install with `pip install -e ".[claude]"`)."""

from __future__ import annotations

from pydantic import BaseModel

from .base import LLM, LLMError, strict_schema

# Models that accept the server-side refusal fallback; Haiku has none.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
                   "claude-fable-5-2", "claude-fable-5-1"}


class ClaudeLLM(LLM):
    # USD per million tokens (input, output), for prompts up to 100K tokens.
    PRICES = {
        "claude-haiku-5-5": (0.10, 0.50),
        "claude-sonnet-5-5": (2.00, 10.00),
        "claude-opus-5-5": (4.00, 20.00),
    }

    def __init__(self, model: str = "claude-opus-5-5", min_interval: float = 0.0,
                 budget_usd: float | None = None):
        super().__init__(min_interval, budget_usd)
        import anthropic  # optional dependency

        self.model = model
        # Resolves ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        self.client = anthropic.Anthropic(max_retries=4)

    @property
    def name(self) -> str:
        return f"anthropic:{self.model}"

    def _complete_json(self, system: str, user: str, output: type[BaseModel],
                       effort: str = "medium") -> str:
        kwargs = {}
        if self.model in FALLBACK_MODELS:
            # If a safety classifier declines, the API reruns the request on a fallback model.
            kwargs = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=8000,
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": strict_schema(output)},
            },
            system=system,
            messages=[{"role": "user", "content": user}],
            **kwargs,
        )
        self.record_usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == "refusal":
            raise LLMError("Claude declined this request.")
        text = "".join(b.text for b in response.content if b.type == "text")
        if not text:
            raise LLMError(f"No text in response (stop_reason={response.stop_reason}).")
        return text
