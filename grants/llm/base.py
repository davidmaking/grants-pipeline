"""One small interface over model providers: instructions in, validated object out."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The model could not produce a valid result (refusal, bad JSON after retry)."""


def strict_schema(model: type[BaseModel]) -> dict:
    """JSON schema for strict decoding: every field required, no extra fields."""
    schema = model.model_json_schema()
    schema["required"] = list(schema.get("properties", {}).keys())
    schema["additionalProperties"] = False
    return schema


class LLM(ABC):
    def __init__(self, min_interval: float = 0.0):
        self._min_interval = min_interval
        self._last_call = 0.0

    def _throttle(self) -> None:
        wait = self._min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def structured(self, system: str, user: str, output: type[T]) -> T:
        """Return an instance of `output`, retrying once with the validation error."""
        prompt = user
        for attempt in range(2):
            self._throttle()
            text = self._complete_json(system, prompt, output)
            try:
                return output.model_validate_json(text)
            except ValidationError as err:
                if attempt == 1:
                    raise LLMError(f"Invalid output after retry: {err}") from err
                prompt = (
                    f"{user}\n\nYour previous answer did not match the required JSON schema:\n"
                    f"{err}\nReturn only corrected JSON."
                )
        raise AssertionError("unreachable")

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def _complete_json(self, system: str, user: str, output: type[BaseModel]) -> str:
        """Return raw JSON text that should match `output`'s schema."""
