"""
Free internet-search fallback using DuckDuckGo (no API key required).
"""

from typing import Optional


def web_search(query: str, max_results: int = 5) -> Optional[str]:
    """Return formatted web-search results, or None on failure."""
    try:
        from duckduckgo_search import DDGS

        parts = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                title = r.get("title", "")
                url = r.get("href", "")
                body = r.get("body", "")
                parts.append(f"Title: {title}\nURL: {url}\nSummary: {body}")

        return "\n\n---\n\n".join(parts) if parts else None

    except Exception as exc:
        print(f"[WARN] web search failed: {exc}")
        return None
