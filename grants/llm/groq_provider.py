"""Groq (open models). Uses strict JSON-schema decoding where the model supports it."""

from __future__ import annotations

import re
import time

import groq
from groq import Groq
from pydantic import BaseModel

from .base import LLM, LLMError, strict_schema

MAX_RATE_LIMIT_WAITS = 8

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

    def _complete_json(self, system: str, user: str, output: type[BaseModel],
                       effort: str = "medium") -> str:
        # The free tier has a tokens-per-minute cap; wait out 429s instead of failing the run.
        for _ in range(MAX_RATE_LIMIT_WAITS):
            try:
                return self._call(system, user, output)
            except groq.RateLimitError as err:
                time.sleep(_retry_after(err))
        raise LLMError("Groq rate limit: still limited after repeated waits.")

    def _call(self, system: str, user: str, output: type[BaseModel]) -> str:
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


def _retry_after(err: "groq.RateLimitError") -> float:
    header = err.response.headers.get("retry-after") if err.response is not None else None
    if header:
        try:
            return float(header) + 1
        except ValueError:
            pass
    m = re.search(r"try again in ([\d.]+)s", str(err))
    return float(m.group(1)) + 1 if m else 15.0
