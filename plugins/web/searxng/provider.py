"""SearXNG search via a user-hosted instance (``/search?format=json``).

Search-only — SearXNG aggregates upstream engines but does not fetch URLs.
Env: ``SEARXNG_URL=http://localhost:8080``.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Dict
from urllib.parse import urlsplit

import httpx

from agent.web_search_provider import query_fingerprint
from plugins.web._common import BaseWebSearchProvider, provider_env, search_fail, setup_schema

logger = logging.getLogger(__name__)


def _is_loopback(url: str) -> bool:
    """Whether the instance runs on this machine, where a proxy can only get in the way."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    dns_host = host.removesuffix(".")
    if dns_host == "localhost" or dns_host.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return addr.is_loopback


class SearXNGWebSearchProvider(BaseWebSearchProvider):
    """Search via a user-hosted SearXNG instance."""

    NAME = "searxng"
    DISPLAY_NAME = "SearXNG"
    KEY_ENV = "SEARXNG_URL"

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        base_url = provider_env("SEARXNG_URL").rstrip("/")
        if not base_url:
            return search_fail("SEARXNG_URL is not set")
        query_sha256 = query_fingerprint(query)
        try:
            response = httpx.get(
                f"{base_url}/search", params={"q": query, "format": "json", "pageno": 1},
                headers={"Accept": "application/json"}, timeout=15,
                # httpx ignores the macOS proxy exception list, so a system proxy would get loopback calls.
                trust_env=not _is_loopback(base_url),
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            logger.warning("SearXNG HTTP error: status=%d query_sha256=%s", exc.response.status_code, query_sha256[:12])
            return search_fail(f"SearXNG returned HTTP {exc.response.status_code}")
        except httpx.RequestError as exc:
            logger.warning("SearXNG request error: type=%s query_sha256=%s", type(exc).__name__, query_sha256[:12])
            return search_fail(f"Could not reach SearXNG at {base_url} ({type(exc).__name__})")
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("SearXNG response parse error: %s", exc)
            return search_fail("Could not parse SearXNG response as JSON")
        raw_results = data.get("results", [])
        # SearXNG may return a score field; sort descending and cap to limit.
        sorted_results = sorted(raw_results, key=lambda r: float(r.get("score", 0)), reverse=True)[:limit]
        web_results = [
            {
                "title": str(row.get("title", "")), "url": str(row.get("url", "")),
                "description": str(row.get("content", "")), "position": index + 1,
                "engine": str(row.get("engine", "")),
                "engines": [str(engine) for engine in (row.get("engines") or [])],
            }
            for index, row in enumerate(sorted_results)
        ]
        logger.info("SearXNG search query_sha256=%s: %d results (from %d raw, limit %d)",
                    query_sha256[:12], len(web_results), len(raw_results), limit)
        return {"success": True, "data": {"web": web_results,
                                               "unresponsive_engines": data.get("unresponsive_engines", [])}}

    def get_setup_schema(self) -> dict[str, Any]:
        return setup_schema(
            "SearXNG", "free · self-hosted", "Free, privacy-respecting metasearch. Point SEARXNG_URL at your instance.",
            "SEARXNG_URL", "SearXNG instance URL (e.g. http://localhost:8080)", "https://searx.space/",
        )
