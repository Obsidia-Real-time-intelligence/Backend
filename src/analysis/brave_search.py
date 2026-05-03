"""Brave Search integration — gives the AI agent real-time web context.

Used as a tool by the AI analyst to research:
  - Recent crypto news (especially SOL-specific)
  - Macro events (FOMC, CPI, jobs reports)
  - Major exchange events (hacks, listings, delistings)
  - Specific whale wallet activity if a label is mentioned
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"


class BraveSearchError(Exception):
    pass


def _get_api_key() -> str:
    raw = os.getenv("BRAVE_API_KEY", "").strip()
    # python-dotenv normally strips quotes, but be defensive
    return raw.strip("'").strip('"')


async def search(
    query: str,
    *,
    count: int = 5,
    freshness: str | None = "pw",  # past week by default — relevant for trading
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    """Run a Brave web search and return parsed results.

    Args:
        query: Search query
        count: Max number of results (1-20, default 5)
        freshness: 'pd' past day, 'pw' past week, 'pm' past month, None=any
        timeout: Request timeout in seconds

    Returns:
        List of {title, url, description, age, age_label} dicts
    """
    api_key = _get_api_key()
    if not api_key:
        raise BraveSearchError("BRAVE_API_KEY not set in environment")

    params: dict[str, Any] = {
        "q": query,
        "count": min(max(count, 1), 20),
        "result_filter": "web",
    }
    if freshness:
        params["freshness"] = freshness

    headers = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "X-Subscription-Token": api_key,
    }

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(BRAVE_SEARCH_URL, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            logger.warning("brave search HTTP %s: %s", e.response.status_code, e.response.text[:200])
            raise BraveSearchError(f"Brave API returned {e.response.status_code}") from e
        except (httpx.RequestError, ValueError) as e:
            logger.warning("brave search request failed: %s", e)
            raise BraveSearchError(str(e)) from e

    web_results = data.get("web", {}).get("results", [])
    parsed = []
    for r in web_results[:count]:
        parsed.append({
            "title": r.get("title", "").strip(),
            "url": r.get("url", ""),
            "description": r.get("description", "").strip(),
            "age": r.get("age", ""),
            "age_label": r.get("page_age", ""),
        })
    return parsed


async def search_summary(query: str, count: int = 5, freshness: str = "pd") -> str:
    """Return a compact bulletin-style summary suitable for an LLM prompt."""
    try:
        results = await search(query, count=count, freshness=freshness)
    except BraveSearchError as e:
        return f"[search failed: {e}]"

    if not results:
        return f"[no results for '{query}']"

    lines = [f"Query: '{query}' (last {freshness}, {len(results)} results):"]
    for i, r in enumerate(results, 1):
        title = r["title"][:120]
        desc = r["description"][:200]
        age = f" [{r['age']}]" if r["age"] else ""
        lines.append(f"{i}. {title}{age}")
        if desc:
            lines.append(f"   {desc}")
    return "\n".join(lines)


# ── Trading-specific search helpers ─────────────────────────────────

async def sol_news_brief(hours: int = 24) -> str:
    """Headlines about SOL/Solana from the last N hours."""
    freshness = "pd" if hours <= 24 else "pw"
    return await search_summary(
        query="Solana SOL crypto news",
        count=5,
        freshness=freshness,
    )


async def macro_event_check() -> str:
    """Upcoming macro events that could move crypto markets."""
    return await search_summary(
        query="FOMC meeting CPI inflation rate decision schedule this week",
        count=4,
        freshness="pw",
    )


async def liquidation_news() -> str:
    """Recent major liquidation or hack events."""
    return await search_summary(
        query="crypto liquidation cascade exchange hack today",
        count=4,
        freshness="pd",
    )


# ── CLI test ────────────────────────────────────────────────────────

async def _test():
    print("=" * 60)
    print("Brave Search test")
    print("=" * 60)

    print("\n[1/3] SOL news (24h):")
    print(await sol_news_brief())

    print("\n[2/3] Macro events:")
    print(await macro_event_check())

    print("\n[3/3] Liquidation news:")
    print(await liquidation_news())


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    asyncio.run(_test())
