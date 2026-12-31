"""Offline tests: no Bright Data or model calls (fakes stand in for both)."""

from __future__ import annotations

import json
from datetime import date

from grants import db, scoring
from grants.brightdata import SearchResult, parse_serp
from grants.discover import (Discovery, dedupe_key, is_official_candidate, keyword_match,
                             official_page_queries)
from grants.llm.base import LLM, strict_schema
from grants.schemas import LeadTriage, OpportunityAssessment
from grants.settings import load_yaml
from grants.web import html_to_text, parse_serper

CFG = load_yaml("search.yaml")


# ---- pure helpers -----------------------------------------------------------

def test_keyword_match_needs_call_phrase_and_topic():
    assert keyword_match("Applications open: civic tech fellowship", CFG)
    assert not keyword_match("Applications open for our bakery", CFG)
    assert not keyword_match("Thoughts on civic tech", CFG)
    assert keyword_match("Applications open ... public-interest technology fellows", CFG)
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

    def _complete_json(self, system, user, output, effort="medium"):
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
    stats = Discovery(bd, bd, FakeLLM(), conn, linkedin=bd).run(watchlist=False)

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
    again = Discovery(bd, bd, FakeLLM(), conn, linkedin=bd).run(watchlist=False)
    assert again.new_leads == 0 and again.new_opportunities == 0
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 1


def test_parse_serper():
    data = {"organic": [{"title": "T", "link": "https://a.org", "snippet": "S", "position": 1},
                        {"title": "no link"}]}
    [r] = parse_serper(data, "q")
    assert (r.title, r.link, r.description) == ("T", "https://a.org", "S")


def test_html_to_text_drops_scripts_and_keeps_headings():
    html = "<html><head><style>x{}</style></head><body><nav>Menu</nav><h2>Apply</h2>" \
           "<p>Deadline: March 1, 2027.</p><script>evil()</script></body></html>"
    text = html_to_text(html)
    assert "## Apply" in text and "Deadline: March 1, 2027." in text
    assert "evil" not in text and "Menu" not in text


class SearchOnly(FakeBD):
    """Serper-style setup: no LinkedIn scraper, so the official page comes from a name search."""

    def search(self, query, recency="w", num=20):
        if query.endswith(" apply"):
            return [SearchResult("Civic AI Fund", OFFICIAL, "Apply now", query)]
        return super().search(query, recency, num)


def test_discovery_without_linkedin_scraper(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    bd = SearchOnly()
    stats = Discovery(bd, bd, FakeLLM(), conn, linkedin=None).run(watchlist=False)
    assert stats.new_opportunities == 1
    assert bd.fetched == [OFFICIAL]


def test_official_page_queries_fall_back_to_funder_name():
    assert official_page_queries("Tinker Grants 2027", "Tinker Foundation") == [
        '"Tinker Grants 2027" "Tinker Foundation" apply',
        '"Tinker Foundation" grants apply',
        '"Tinker Grants 2027" apply',
    ]
    assert official_page_queries("", "") == []
    assert official_page_queries("Fellowship", "Unknown") == ['"Fellowship" apply']


# ---- fetch fallbacks and watchlist -----------------------------------------

from grants.discover import page_fingerprint
from grants.web import FallbackFetcher, WebError


class _Fails:
    def fetch_markdown(self, url):
        raise WebError("403")


class _Works:
    def fetch_markdown(self, url):
        return "page text"


def test_fallback_fetcher_uses_first_success_and_reports_it():
    f = FallbackFetcher([_Fails(), _Works()])
    assert f.fetch_markdown("https://x.org") == "page text"
    assert f.used["https://x.org"] == "_Works"


def test_fallback_fetcher_raises_with_all_errors():
    import pytest
    with pytest.raises(WebError, match="403 \\| 403"):
        FallbackFetcher([_Fails(), _Fails()]).fetch_markdown("https://x.org")


def test_fingerprint_ignores_dates_but_not_words():
    a = page_fingerprint("Applications due March 1, 2027. Updated 12/29/2026")
    b = page_fingerprint("Applications due March 1, 2027. Updated 12/30/2026")
    c = page_fingerprint("Applications are now closed.")
    assert a == b != c


def test_watchlist_assesses_only_changed_pages(tmp_path, monkeypatch):
    import grants.discover as d
    real = d.load_yaml
    monkeypatch.setattr(d, "load_yaml", lambda name: {"pages": [{"name": "F", "url": OFFICIAL}]}
                        if name == "watchlist.yaml" else real(name))
    conn = db.connect(tmp_path / "t.db")
    bd = FakeBD()
    first = Discovery(bd, bd, FakeLLM(), conn).run(max_queries=0)
    assert (first.watch_checked, first.watch_changed, first.assessed) == (1, 1, 1)
    second = Discovery(bd, bd, FakeLLM(), conn).run(max_queries=0)
    assert (second.watch_changed, second.assessed) == (0, 0)  # same text -> no model call


def test_same_official_page_is_one_opportunity(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    args = dict(lead_url="l", decision="Watch", score=60, deadline="", assessment={}, model="m")
    assert db.upsert_opportunity(conn, dedupe_key="renaissance|pbif", official_url="https://pbif.org/", **args)
    assert not db.upsert_opportunity(conn, dedupe_key="pbif|pbif", official_url="https://pbif.org", **args)
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 1


def test_spending_cap_stops_model_calls():
    import pytest
    from grants.llm.base import BudgetExceeded
    llm = FakeLLM()
    llm.model, llm.PRICES, llm.budget_usd = "m", {"m": (1.0, 1.0)}, 0.01
    llm.record_usage("m", 6000, 5000)  # $0.011
    with pytest.raises(BudgetExceeded):
        llm.structured("s", "u", LeadTriage)


def test_same_program_under_different_funder_name_merges(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    args = dict(lead_url="l", decision="Watch", score=60, deadline="", assessment={}, model="m")
    assert db.upsert_opportunity(conn, dedupe_key="renaissance philanthropy|public benefit innovation fund",
                                 official_url="https://a.org/funds", **args)
    assert not db.upsert_opportunity(conn, dedupe_key="pbif|public benefit innovation fund pbif",
                                     official_url="https://b.org", **args)
    assert db.upsert_opportunity(conn, dedupe_key="x|fellowship", official_url="https://c.org", **args)
    assert db.upsert_opportunity(conn, dedupe_key="y|fellowship program", official_url="https://d.org", **args)


# ---- Grants.gov and generated queries -----------------------------------------

def test_grantsgov_hit_and_synopsis():
    from grants.grantsgov import parse_hit, synopsis_text, GrantsGov
    from grants.web import WebError
    import pytest
    r = parse_hit({"id": "364463", "title": "Second Chance Act TTA", "agency": "BJA",
                   "closeDate": "01/04/2027", "oppStatus": "posted", "number": "O-BJA-1"}, "reentry")
    assert r.link == "https://www.grants.gov/search-results-detail/364463"
    assert "closes 01/04/2027" in r.description
    text = synopsis_text({"opportunityTitle": "Second Chance Act TTA", "opportunityNumber": "O-BJA-1",
        "synopsis": {"agencyName": "BJA", "responseDateStr": "2027-01-04", "awardCeilingFormatted": "$1,000,000",
                     "applicantTypes": [{"description": "Public and State controlled institutions of higher education"}],
                     "synopsisDesc": "<p>" + "Supports reentry programs. " * 10 + "</p>"}})
    assert "higher education" in text and "Supports reentry" in text and "<p>" not in text
    with pytest.raises(WebError):
        GrantsGov().fetch_markdown("https://example.org/page")  # leaves other URLs to the chain


def test_generated_queries_rotate_weekly():
    from grants.discover import generated_queries
    cfg = {"generated": {"per_run": 2, "phrases": ["RFP"], "topics": ["a", "b", "c"]}}
    w1, w2 = generated_queries(cfg, week=1), generated_queries(cfg, week=2)
    assert w1 == ['site:linkedin.com/posts ("RFP") "c"', 'site:linkedin.com/posts ("RFP") "a"']
    assert w2 != w1 and len(w2) == 2
    assert generated_queries({}) == []


def test_placeholder_deadline_counts_as_rolling():
    from datetime import date
    from grants import scoring
    assert scoring.runway("2076-10-15", False, today=date(2026, 12, 30)) == 4
