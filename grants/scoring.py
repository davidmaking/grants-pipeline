"""The scoring rubric, in code, so results don't depend on which model ran.

Same weights as the Sheet's Rubric tab: Fit 35%, Odds 25%, Size 15%,
Effort 15%, Runway 10%; Eligibility "Fail" sets the score to 0.
"""

from __future__ import annotations

import re
from datetime import date

WEIGHTS = {"fit": 0.35, "odds": 0.25, "size": 0.15, "effort": 0.15, "runway": 0.10}
GO_AT, WATCH_AT = 75, 55


def clamp(n: int) -> int:
    return max(1, min(5, int(n)))


def days_left(deadline: str, today: date | None = None) -> int | None:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", deadline or ""):
        return None
    return (date.fromisoformat(deadline) - (today or date.today())).days


def runway(deadline: str, rolling: bool, today: date | None = None) -> int:
    left = days_left(deadline, today)
    if left is not None and left > 3 * 365:
        left = None  # a placeholder date (NSF uses 2076 for "accepted any time")
        rolling = True
    if left is None:
        return 4 if rolling or not deadline else 3
    if left < 7:
        return 1
    if left < 21:
        return 2
    if left < 45:
        return 3
    return 5


def score(*, fit: int, odds: int, size: int, effort: int, eligibility: str,
          deadline: str, rolling: bool, today: date | None = None) -> int:
    if eligibility == "Fail":
        return 0
    left = days_left(deadline, today)
    if left is not None and left < 0:
        return 0  # already closed
    parts = {
        "fit": clamp(fit), "odds": clamp(odds), "size": clamp(size),
        "effort": clamp(effort), "runway": runway(deadline, rolling, today),
    }
    return round(sum(WEIGHTS[k] * v for k, v in parts.items()) * 20)


def decision(points: int) -> str:
    if points >= GO_AT:
        return "Go"
    if points >= WATCH_AT:
        return "Watch"
    return "Pass"
