"""Bright Data: Google results (SERP API), page fetching (Web Unlocker) and public
LinkedIn post text (Web Scraper API, LinkedIn Posts collect-by-URL).

Docs: https://docs.brightdata.com/api-reference/rest-api/serp/scrape-serp
      https://docs.brightdata.com/api-reference/scrapers/social-media-apis/linkedin-posts-collect-by-url
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import requests

REQUEST_URL = "https://ub.api.brightdata.com/request"
DATASETS_URL = "https://api.brightdata.com/datasets/v3"
LINKEDIN_POSTS_DATASET = "gd_lyy3tktm25m4avu764"


@dataclass
class SearchResult:
    title: str
    link: str
    description: str
    query: str


class BrightDataError(RuntimeError):
    pass


class BrightData:
    def __init__(self, api_key: str, serp_zone: str, unlocker_zone: str, timeout: int = 90):
        if not api_key:
            raise BrightDataError("BRIGHTDATA_API_KEY is not set (see .env.example).")
        self.serp_zone = serp_zone
        self.unlocker_zone = unlocker_zone
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        )

    # ---- low-level -------------------------------------------------------

    def _post(self, url: str, *, params: dict | None = None, body: dict) -> requests.Response:
        """POST with backoff on 429/5xx (2, 4, 8, 16 s plus jitter)."""
        for attempt in range(5):
            resp = self.session.post(url, params=params, json=body, timeout=self.timeout)
            if resp.status_code not in (429, 500, 502, 503, 504):
                return resp
            delay = float(resp.headers.get("retry-after") or 2 ** (attempt + 1))
            time.sleep(delay + random.uniform(0, 1))
        return resp

    # ---- search ----------------------------------------------------------

    def search(self, query: str, recency: str = "w", num: int = 20) -> list[SearchResult]:
        """Google results for `query`, limited to the past day/week/month (d/w/m)."""
        params = {"q": query, "num": num, "hl": "en", "gl": "us", "brd_json": 1}
        if recency:
            params["tbs"] = f"qdr:{recency}"
        google_url = "https://www.google.com/search?" + urlencode(params)
        resp = self._post(
            REQUEST_URL,
            body={"zone": self.serp_zone, "url": google_url, "format": "raw"},
        )
        if resp.status_code != 200:
            raise BrightDataError(f"SERP request failed ({resp.status_code}): {resp.text[:300]}")
        return parse_serp(resp.text, query)

    # ---- page fetch ------------------------------------------------------

    def fetch_markdown(self, url: str) -> str:
        """A page's content as markdown, via Web Unlocker."""
        resp = self._post(
            REQUEST_URL,
            body={
                "zone": self.unlocker_zone,
                "url": url,
                "format": "raw",
                "data_format": "markdown",
            },
        )
        if resp.status_code != 200:
            raise BrightDataError(f"Fetch failed for {url} ({resp.status_code}): {resp.text[:300]}")
        return resp.text

    # ---- LinkedIn posts --------------------------------------------------

    def linkedin_post(self, post_url: str) -> dict:
        """Public post record: post_text, date_posted, embedded_links, user_id, ..."""
        params = {"dataset_id": LINKEDIN_POSTS_DATASET, "include_errors": "true", "format": "json"}
        resp = self._post(
            f"{DATASETS_URL}/scrape", params=params, body={"input": [{"url": post_url}]}
        )
        if resp.status_code == 202:  # took longer than a minute: poll the snapshot
            records = self._wait_for_snapshot(resp.json()["snapshot_id"])
        elif resp.status_code == 200:
            records = _json_records(resp.text)
        else:
            raise BrightDataError(f"LinkedIn scrape failed ({resp.status_code}): {resp.text[:300]}")
        if not records:
            raise BrightDataError(f"No record returned for {post_url}")
        return records[0]

    def _wait_for_snapshot(self, snapshot_id: str, max_wait: int = 300) -> list[dict]:
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            time.sleep(10)
            status = self.session.get(
                f"{DATASETS_URL}/progress/{snapshot_id}", timeout=self.timeout
            ).json().get("status")
            if status == "ready":
                data = self.session.get(
                    f"{DATASETS_URL}/snapshot/{snapshot_id}",
                    params={"format": "json"},
                    timeout=self.timeout,
                )
                return _json_records(data.text)
            if status in ("failed", "canceled"):
                raise BrightDataError(f"Snapshot {snapshot_id} {status}")
        raise BrightDataError(f"Snapshot {snapshot_id} not ready after {max_wait}s")


# ---- parsing (pure functions, unit-tested) ------------------------------


def parse_serp(text: str, query: str) -> list[SearchResult]:
    """Pull organic results from a SERP response, tolerating an envelope around the body."""
    data = json.loads(text)
    if isinstance(data, dict) and "organic" not in data and isinstance(data.get("body"), str):
        data = json.loads(data["body"])
    results = []
    for item in data.get("organic", []) or []:
        link = item.get("link") or item.get("url") or ""
        if not link:
            continue
        results.append(
            SearchResult(
                title=item.get("title", "") or "",
                link=link,
                description=item.get("description") or item.get("snippet") or "",
                query=query,
            )
        )
    return results


def _json_records(text: str) -> list[dict]:
    """Accept a JSON array, a single object, or NDJSON."""
    text = text.strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
