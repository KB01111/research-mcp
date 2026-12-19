"""Read-only X search. Set SORSA_API_KEY for Sorsa or TWITTERAPI_IO_KEY for
legacy queries. Without a key this adapter returns no results.
"""
from __future__ import annotations

import logging
import os

import httpx

from .base import SearchResult
from mcp_server.config import settings

log = logging.getLogger(__name__)


class XTwitterAdapter:
    name = "x"

    def __init__(self) -> None:
        self.sorsa_key = os.getenv("SORSA_API_KEY", "").strip()
        self.key = settings.twitterapi_io_key

    async def search(self, query: str, max_results: int = 10) -> list[SearchResult]:
        if max_results <= 0 or not query.strip():
            return []
        if not (self.sorsa_key or self.key):
            log.info("x adapter: no search credentials, skipping")
            return []
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                if self.sorsa_key:
                    r = await c.post(
                        "https://api.sorsa.io/v3/search-tweets",
                        json={"query": query, "order": "popular"},
                        headers={"ApiKey": self.sorsa_key},
                        follow_redirects=False,
                    )
                else:
                    r = await c.get(
                        "https://api.twitterapi.io/twitter/tweet/advanced_search",
                        params={"query": query, "limit": max_results},
                        headers={"x-api-key": self.key},
                    )
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            log.warning("x search failed: %s", e)
            return []

        out: list[SearchResult] = []
        if not isinstance(data, dict):
            return []
        tweets = data.get("tweets") or data.get("data") or []
        if isinstance(tweets, dict):
            tweets = tweets.get("tweets") or []
        for t in tweets:
            if not isinstance(t, dict) or not (t.get("url") or t.get("id")):
                continue
            text = t.get("text") or t.get("full_text") or ""
            author = t.get("author") or t.get("user") or {}
            out.append(
                SearchResult(
                    title=text[:80] + ("…" if len(text) > 80 else "") if text else "Tweet",
                    url=t.get("url") or f"https://x.com/i/status/{t['id']}",
                    snippet=text[:300],
                    content=text,
                    source=self.name,
                    metadata={
                        "author": author.get("userName") or author.get("username"),
                        "likes": t.get("likeCount", t.get("likes_count")),
                    },
                )
            )
            if len(out) >= max_results:
                break
        return out
