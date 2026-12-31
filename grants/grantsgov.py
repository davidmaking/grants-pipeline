"""Federal opportunities from Grants.gov's public API (no key needed)."""

from __future__ import annotations

import re
import time

import requests

from .brightdata import SearchResult
from .web import USER_AGENT, WebError, html_to_text

SEARCH_URL = "https://api.grants.gov/v1/api/search2"
FETCH_URL = "https://api.grants.gov/v1/api/fetchOpportunity"
DETAIL_URL = "https://www.grants.gov/search-results-detail/{id}"
DETAIL_RE = re.compile(r"^https://www\.grants\.gov/search-results-detail/(\d+)")


class GrantsGov:
    """Searches open and forecasted opportunities, and reads one opportunity's synopsis.

    fetch_markdown() handles only Grants.gov detail URLs (those pages are drawn by script,
    so a plain fetch gets nothing); for any other URL it raises WebError, so it can sit
    first in a FallbackFetcher chain."""

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def _post(self, url: str, body: dict) -> dict:
        for attempt in range(3):
            try:
                resp = self.session.post(url, json=body, timeout=self.timeout)
            except requests.RequestException as err:
                if attempt == 2:
                    raise WebError(f"Grants.gov request failed: {err}") from err
                time.sleep(2 * (attempt + 1))
                continue
            if resp.status_code == 200:
                data = resp.json()
                if data.get("errorcode", 0) != 0:
                    raise WebError(f"Grants.gov error: {data.get('msg')}")
                return data.get("data") or {}
            if resp.status_code < 500 or attempt == 2:
                raise WebError(f"Grants.gov returned {resp.status_code}")
            time.sleep(2 * (attempt + 1))
        raise AssertionError("unreachable")

    def search(self, keyword: str, rows: int = 25, categories: str = "") -> list[SearchResult]:
        """categories: Grants.gov funding-category codes joined by |, e.g. "LJL|ISS"."""
        body = {"keyword": keyword, "oppStatuses": "forecasted|posted", "rows": rows}
        if categories:
            body["fundingCategories"] = categories
        data = self._post(SEARCH_URL, body)
        return [parse_hit(h, keyword) for h in data.get("oppHits") or []]

    def fetch_markdown(self, url: str) -> str:
        m = DETAIL_RE.match(url)
        if not m:
            raise WebError("not a Grants.gov opportunity")
        return synopsis_text(self._post(FETCH_URL, {"opportunityId": int(m.group(1))}))


def parse_hit(h: dict, query: str) -> SearchResult:
    status = "forecast" if h.get("oppStatus") == "forecasted" else "open"
    closes = f", closes {h['closeDate']}" if h.get("closeDate") else ""
    return SearchResult(
        title=h.get("title", ""),
        link=DETAIL_URL.format(id=h.get("id")),
        description=f"Federal grant ({status}) from {h.get('agency', '')}{closes}. "
                    f"Opportunity {h.get('number', '')}.",
        query=f"grants.gov: {query}",
    )


def synopsis_text(d: dict) -> str:
    s = d.get("synopsis") or d.get("forecast") or {}
    parts = [
        f"# {d.get('opportunityTitle', '')}",
        f"Opportunity number: {d.get('opportunityNumber', '')}",
        f"Agency: {s.get('agencyName', '')}",
        f"Posted: {s.get('postingDateStr') or s.get('postingDate', '')}",
        f"Applications due: {s.get('responseDateStr') or s.get('responseDate') or 'not stated'}",
        f"Award floor: {s.get('awardFloorFormatted') or 'not stated'}; "
        f"award ceiling: {s.get('awardCeilingFormatted') or 'not stated'}",
        "Eligible applicants: " + "; ".join(
            t.get("description", "") for t in s.get("applicantTypes") or []),
        "Eligibility notes: " + html_to_text(s.get("applicantEligibilityDesc") or ""),
        "Description:\n" + html_to_text(s.get("synopsisDesc") or s.get("forecastDesc") or ""),
    ]
    text = "\n".join(p for p in parts if p.strip())
    if len(text) < 200:
        raise WebError("Grants.gov returned no synopsis")
    return text
