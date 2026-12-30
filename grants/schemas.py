"""Structured outputs the model must return.

Schemas are flat (no nested models, no optional fields) so they work with
strict JSON-schema decoding on both Groq and Claude. Unknown text is "".
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class LeadTriage(BaseModel):
    """Is a search result an open opportunity worth following up?"""

    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "open_call",           # applications, nominations or proposals are being accepted
        "award_announcement",  # someone won or received funding
        "event",
        "job_posting",
        "commentary",
        "other",
    ]
    program_name: str
    funder: str
    relevant_to_profile: bool
    reason: str


class OpportunityAssessment(BaseModel):
    """Facts pulled from the funder's page plus a fit judgement against our profile."""

    model_config = ConfigDict(extra="forbid")

    is_open_opportunity: bool
    program_name: str
    funder: str
    summary: str
    deadline: str                 # YYYY-MM-DD, or "" if none stated
    rolling: bool
    award_text: str               # amounts exactly as the page states them, or ""
    who_can_apply: str
    university_eligible: Literal["yes", "no", "unclear"]
    invitation_only: bool
    requirements: list[str]       # e.g. letter of intent, budget, video, letters of support
    applicant: Literal["Paper Prisons", "Tech Bono", "Either", "Neither"]
    matching_needs: list[str]
    fit: int                      # 1-5
    size: int                     # 1-5
    odds: int                     # 1-5
    effort: int                   # 1-5, 5 = least effort
    eligibility: Literal["Pass", "Unclear", "Fail"]
    questions_for_shaping_call: list[str]
    rationale: str
