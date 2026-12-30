"""Offline tests: no Bright Data or model calls (fakes stand in for both)."""

from __future__ import annotations

import json
from datetime import date

from grants import db, scoring
from grants.brightdata import SearchResult, parse_serp
from grants.discover import Discovery, dedupe_key, is_official_candidate, keyword_match
from grants.llm.base import LLM, strict_schema
from grants.schemas import LeadTriage, OpportunityAssessment
from grants.settings import load_yaml

CFG = load_yaml("search.yaml")


# ---- pure helpers -----------------------------------------------------------

def test_keyword_match_needs_call_phrase_and_topic():
    assert keyword_match("Applications open: civic tech fellowship", CFG)
    assert not keyword_match("Applications open for our bakery", CFG)
    assert not keyword_match("Thoughts on civic tech", CFG)
    assert not keyword_match("reentryway", {"call_phrases": ["grant"], "topics": ["reentry"]})


def test_official_candidate_excludes_social():
    assert not is_official_candidate("https://www.linkedin.com/posts/x", CFG)
    assert not is_official_candidate("https://lnkd.in/abc", CFG)
    assert is_official_candidate("https://recodingamerica.org/what-we-do/grantmaking", CFG)


def test_dedupe_key_normalises():
    assert dedupe_key("OpenAI Foundation", "Frontier for All!", "u") == "openai foundation|frontier for all"
    assert dedupe_key("", "", "https://x.org") == "https://x.org"


def test_scoring_matches_sheet_rubric():
    today = date(2026, 12, 29)
    # Recoding America Fund row in the Sheet: 4,4,2,5, rolling -> 73
    assert scoring.score(fit=4, size=4, odds=2, effort=5, eligibility="Unclear",
                         deadline="", rolling=True, today=today) == 73
    assert scoring.score(fit=5, size=5, odds=5, effort=5, eligibility="Fail",
                         deadline="", rolling=True, today=today) == 0
    # closed deadlines score 0; 8 days out -> runway 2
    assert scoring.score(fit=5, size=5, odds=5, effort=5, eligibility="Pass",
                         deadline="2026-12-01", rolling=False, today=today) == 0
    assert scoring.runway("2027-01-06", False, today) == 2
    assert scoring.decision(80) == "Go" and scoring.decision(60) == "Watch"


def test_parse_serp_plain_and_enveloped():
    body = {"organic": [{"title": "T", "link": "https://a.org", "description": "D"}]}
    assert parse_serp(json.dumps(body), "q")[0].link == "https://a.org"
    env = {"status_code": 200, "body": json.dumps(body)}
    assert parse_serp(json.dumps(env), "q")[0].description == "D"


def test_strict_schema_requires_every_field():
    s = strict_schema(OpportunityAssessment)
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(s["properties"])


# ---- pipeline with fakes ----------------------------------------------------

POST_URL = "https://www.linkedin.com/posts/someone_applications-open-123"
AWARD_URL = "https://www.linkedin.com/posts/other_award-456"
OFFICIAL = "https://example-foundation.org/civic-ai-fund"


class FakeBD:
    def __init__(self):
        self.fetched = []

    def search(self, query, recency="w", num=20):
        if "site:linkedin.com" not in query:
            return []
        return [
            SearchResult("Applications open: Civic AI Fund for public services",
                         POST_URL, "Now accepting proposals for civic tech teams. Grant up to $500K.", query),
            SearchResult("Congrats to our grantees in access to justice",
                         AWARD_URL, "Proud to announce our grant awardees for legal aid tech.", query),
            SearchResult("My weekend hike", "https://www.linkedin.com/posts/hike-789", "Great views", query),
        ]

    def linkedin_post(self, url):
        return {"post_text": "Apply by March 1, 2027.", "embedded_links": ["https://lnkd.in/x", OFFICIAL]}

    def fetch_markdown(self, url):
        self.fetched.append(url)
        return "# Civic AI Fund\nDeadline: 2027-03-01. Awards up to $500,000. Nonprofits and universities."


class FakeLLM(LLM):
    name = "fake"

    def __init__(self):
        super().__init__(0)

    def _complete_json(self, system, user, output):
        if output is LeadTriage:
            award = "Congrats" in user
            return LeadTriage(kind="award_announcement" if award else "open_call",
                              program_name="Civic AI Fund", funder="Example Foundation",
                              relevant_to_profile=True, reason="test").model_dump_json()
        return OpportunityAssessment(
            is_open_opportunity=True, program_name="Civic AI Fund", funder="Example Foundation",
            summary="s", deadline="2027-03-01", rolling=False, award_text="up to $500,000",
            who_can_apply="nonprofits and universities", university_eligible="yes",
            invitation_only=False, requirements=["letter of intent"], applicant="Paper Prisons",
            matching_needs=["Digital Juneteenth AI guide"], fit=5, size=5, odds=3, effort=3,
            eligibility="Pass", questions_for_shaping_call=["Ask size?"], rationale="r",
        ).model_dump_json()


def test_discovery_end_to_end(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    bd = FakeBD()
    stats = Discovery(bd, FakeLLM(), conn).run()

    assert stats.new_leads == 3
    assert stats.keyword_matches == 2        # the hike is filtered out without a model call
    assert stats.open_calls == 1             # the award announcement is triaged out
    assert stats.new_opportunities == 1
    assert bd.fetched == [OFFICIAL]          # skipped lnkd.in, used the funder's page

    opp = conn.execute("SELECT * FROM opportunities").fetchone()
    assert opp["official_url"] == OFFICIAL and opp["deadline"] == "2027-03-01"
    statuses = dict(conn.execute("SELECT url, status FROM leads").fetchall())
    assert statuses[AWARD_URL] == "triaged_out"

    # A second run finds nothing new and makes no duplicate opportunity.
    again = Discovery(bd, FakeLLM(), conn).run()
    assert again.new_leads == 0 and again.new_opportunities == 0
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 1
