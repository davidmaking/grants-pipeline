"""Claude via the official Anthropic SDK (install with `pip install -e ".[claude]"`)."""

from __future__ import annotations

from pydantic import BaseModel

from .base import LLM, LLMError, strict_schema


class ClaudeLLM(LLM):
    def __init__(self, model: str = "claude-opus-5-5", min_interval: float = 0.0):
        super().__init__(min_interval)
        import anthropic  # optional dependency

        self.model = model
        # Resolves ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        self.client = anthropic.Anthropic()

    @property
    def name(self) -> str:
        return f"anthropic:{self.model}"

    def _complete_json(self, system: str, user: str, output: type[BaseModel]) -> str:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            # If a safety classifier declines, the API reruns the request on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": strict_schema(output)},
            },
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if response.stop_reason == "refusal":
            raise LLMError("Claude declined this request.")
        text = "".join(b.text for b in response.content if b.type == "text")
        if not text:
            raise LLMError(f"No text in response (stop_reason={response.stop_reason}).")
        return text
