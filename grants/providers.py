"""Build the search, fetch and LinkedIn providers named in settings."""

from __future__ import annotations

from .settings import Settings


def make_providers(s: Settings, *, linkedin: bool = True):
    """Return (search, fetcher, linkedin_or_None)."""
    bd = None

    def brightdata():
        nonlocal bd
        if bd is None:
            from .brightdata import BrightData

            bd = BrightData(s.brightdata_api_key, s.serp_zone, s.unlocker_zone)
        return bd

    if s.search_provider == "serper":
        from .web import SerperSearch

        search = SerperSearch(s.serper_api_key)
    elif s.search_provider == "brightdata":
        search = brightdata()
    else:
        raise ValueError(f"Unknown SEARCH_PROVIDER: {s.search_provider!r} (use serper or brightdata)")

    if s.fetch_provider == "direct":
        from .web import DirectFetcher

        fetcher = DirectFetcher()
    elif s.fetch_provider == "brightdata":
        fetcher = brightdata()
    else:
        raise ValueError(f"Unknown FETCH_PROVIDER: {s.fetch_provider!r} (use direct or brightdata)")

    # LinkedIn post text needs Bright Data; only used when Bright Data is already in play.
    return search, fetcher, (bd if (linkedin and bd is not None) else None)
