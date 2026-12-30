"""Groq (open models). Uses strict JSON-schema decoding where the model supports it."""

from __future__ import annotations

from groq import Groq
from pydantic import BaseModel

from .base import LLM, strict_schema

# Models Groq's docs list for strict structured outputs. Others fall back to best-effort.
STRICT_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}


class GroqLLM(LLM):
    def __init__(self, model: str, min_interval: float = 6.5):
        super().__init__(min_interval)
        self.model = model
        self.client = Groq()  # reads GROQ_API_KEY

    @property
    def name(self) -> str:
        return f"groq:{self.model}"

    def _complete_json(self, system: str, user: str, output: type[BaseModel]) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": output.__name__,
                    "strict": self.model in STRICT_MODELS,
                    "schema": strict_schema(output),
                },
            },
        )
        return response.choices[0].message.content or "{}"
