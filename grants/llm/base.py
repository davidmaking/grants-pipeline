"""One small interface over model providers: instructions in, validated object out."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The model could not produce a valid result (refusal, bad JSON after retry)."""


class BudgetExceeded(RuntimeError):
    """The run's spending cap was reached; stop calling the model."""


def strict_schema(model: type[BaseModel]) -> dict:
    """JSON schema for strict decoding: every field required, no extra fields."""
    schema = model.model_json_schema()
    schema["required"] = list(schema.get("properties", {}).keys())
    schema["additionalProperties"] = False
    return schema


class LLM(ABC):
    # USD per million tokens (input, output); providers fill this in where known.
    PRICES: dict[str, tuple[float, float]] = {}

    def __init__(self, min_interval: float = 0.0, budget_usd: float | None = None):
        self._min_interval = min_interval
        self._last_call = 0.0
        self.budget_usd = budget_usd
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0

    def record_usage(self, model: str, input_tokens: int, output_tokens: int) -> None:
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens

    @property
    def spend_usd(self) -> float | None:
        price = self.PRICES.get(getattr(self, "model", ""))
        if price is None:
            return None
        return (self.input_tokens * price[0] + self.output_tokens * price[1]) / 1_000_000

    def _check_budget(self) -> None:
        spent = self.spend_usd
        if self.budget_usd is not None and spent is not None and spent >= self.budget_usd:
            raise BudgetExceeded(f"Spending cap reached: ${spent:.3f} of ${self.budget_usd:.2f}")

    def _throttle(self) -> None:
        wait = self._min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def structured(self, system: str, user: str, output: type[T], effort: str = "medium") -> T:
        """Return an instance of `output`, retrying once with the validation error.
        effort: how hard the model should think (low for quick triage)."""
        prompt = user
        for attempt in range(2):
            self._check_budget()
            self._throttle()
            text = self._complete_json(system, prompt, output, effort)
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
    def _complete_json(self, system: str, user: str, output: type[BaseModel],
                       effort: str = "medium") -> str:
        """Return raw JSON text that should match `output`'s schema."""
