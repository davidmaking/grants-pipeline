"""Search and page fetching without Bright Data: Serper (Google results) and direct HTTP."""

from __future__ import annotations

import random
import re
import time
from html.parser import HTMLParser

import requests

from .brightdata import SearchResult

SERPER_URL = "https://google.serper.dev/search"
USER_AGENT = "Mozilla/5.0 (compatible; grants-pipeline/0.1; research use)"


class WebError(RuntimeError):
    pass


class SerperSearch:
    """Google results via Serper (https://serper.dev)."""

    def __init__(self, api_key: str, timeout: int = 30):
        if not api_key:
            raise WebError("SERPER_API_KEY is not set (see .env.example).")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"X-API-KEY": api_key, "Content-Type": "application/json"})

    def search(self, query: str, recency: str = "w", num: int = 10) -> list[SearchResult]:
        # Free Serper accounts reject num > 10 ("Query pattern not allowed for free accounts").
        body = {"q": query, "num": min(num, 10), "gl": "us", "hl": "en"}
        if recency:
            body["tbs"] = f"qdr:{recency}"
        for attempt in range(4):
            resp = self.session.post(SERPER_URL, json=body, timeout=self.timeout)
            if resp.status_code not in (429, 500, 502, 503, 504):
                break
            time.sleep(2 ** (attempt + 1) + random.uniform(0, 1))
        if resp.status_code != 200:
            raise WebError(f"Serper search failed ({resp.status_code}): {resp.text[:300]}")
        return parse_serper(resp.json(), query)


def parse_serper(data: dict, query: str) -> list[SearchResult]:
    return [
        SearchResult(
            title=item.get("title", "") or "",
            link=item["link"],
            description=item.get("snippet", "") or "",
            query=query,
        )
        for item in data.get("organic", []) or []
        if item.get("link")
    ]


class DirectFetcher:
    """Fetch a page with plain HTTP and reduce it to readable text."""

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def fetch_markdown(self, url: str) -> str:
        try:
            resp = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as err:
            raise WebError(f"Fetch failed for {url}: {err}") from err
        if resp.status_code != 200:
            raise WebError(f"Fetch failed for {url} ({resp.status_code})")
        if "html" not in resp.headers.get("content-type", "html"):
            raise WebError(f"Not an HTML page: {url} ({resp.headers.get('content-type')})")
        text = html_to_text(resp.text)
        if len(text) < 200:  # script-rendered page or a bot-check interstitial
            raise WebError(f"Too little text from {url} ({len(text)} chars)")
        return text


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}
    BLOCK = {"p", "div", "li", "br", "tr", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
            if tag.startswith("h") and len(tag) == 2:
                self.parts.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


SERPER_SCRAPE_URL = "https://scrape.serper.dev"
WAYBACK_AVAILABLE_URL = "https://archive.org/wayback/available"


class SerperScraper:
    """Fetch a page through Serper's scrape service (counts against Serper credits)."""

    def __init__(self, api_key: str, timeout: int = 60):
        if not api_key:
            raise WebError("SERPER_API_KEY is not set (see .env.example).")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"X-API-KEY": api_key, "Content-Type": "application/json"})

    def fetch_markdown(self, url: str) -> str:
        resp = self.session.post(SERPER_SCRAPE_URL, json={"url": url}, timeout=self.timeout)
        if resp.status_code != 200:
            raise WebError(f"Serper scrape failed for {url} ({resp.status_code}): {resp.text[:200]}")
        text = (resp.json().get("text") or "").strip()
        if not text:
            raise WebError(f"Serper scrape returned no text for {url}")
        return text


class WaybackFetcher:
    """The Internet Archive's most recent saved copy of a page, labelled with its date."""

    def __init__(self, timeout: int = 45):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def fetch_markdown(self, url: str) -> str:
        try:
            info = self.session.get(WAYBACK_AVAILABLE_URL, params={"url": url},
                                    timeout=self.timeout).json()
        except (requests.RequestException, ValueError) as err:
            raise WebError(f"Wayback lookup failed for {url}: {err}") from err
        snap = (info.get("archived_snapshots") or {}).get("closest") or {}
        if not snap.get("available"):
            raise WebError(f"No archived copy of {url}")
        ts = snap["timestamp"]
        # "id_" asks for the original page without the archive's toolbar.
        raw_url = f"https://web.archive.org/web/{ts}id_/{url}"
        resp = self.session.get(raw_url, timeout=self.timeout)
        if resp.status_code != 200:
            raise WebError(f"Archived copy unavailable for {url} ({resp.status_code})")
        saved = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        return (f"[Archived copy saved {saved}; details may be out of date]\n\n"
                + html_to_text(resp.text))


class FallbackFetcher:
    """Try each fetcher in order; the first that returns text wins."""

    def __init__(self, fetchers: list):
        self.fetchers = fetchers
        self.used: dict[str, str] = {}  # url -> fetcher class name, for reporting

    def fetch_markdown(self, url: str) -> str:
        errors = []
        for f in self.fetchers:
            try:
                text = f.fetch_markdown(url)
                self.used[url] = type(f).__name__
                return text
            except WebError as err:
                errors.append(str(err))
        raise WebError(" | ".join(errors))
