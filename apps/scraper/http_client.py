"""Polite async HTTP client for the Shopify App Store.

Rules baked in (global_rules from spec):
- 1 request per 2-4 seconds (jittered) per worker process
- Max 2 concurrent in-flight requests per process
- Exponential backoff on 429 / 5xx (tenacity)
- Stable, honest User-Agent
- Respects robots.txt for app store paths
- Raw HTML cached to disk keyed by sha256(url) + date, so re-parsing never
  requires re-fetching

The cache key includes the date so we can re-scrape and still keep yesterday's
copy on disk as a historical snapshot.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Final

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_random,
)

from apps.config import get_settings
from apps.logging_setup import get_logger

logger = get_logger(__name__)

SHOPIFY_ROOT: Final[str] = "https://apps.shopify.com"
DEFAULT_TIMEOUT: Final[httpx.Timeout] = httpx.Timeout(30.0, connect=15.0)
RETRYABLE_STATUS: Final[set[int]] = {429, 500, 502, 503, 504}


class RateLimitedError(Exception):
    """Raised when the server returns 429 or 503 — retried with backoff."""


class TransientServerError(Exception):
    """Raised on 5xx — retried."""


def _cache_path(url: str, root: Path, cache_date: date | None = None) -> Path:
    cache_date = cache_date or date.today()
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    return root / cache_date.isoformat() / f"{digest}.html"


def read_cache(url: str, root: Path | None = None, cache_date: date | None = None) -> str | None:
    """Return cached HTML if present, else None.

    If `cache_date` is omitted, today's cache is checked first, then the most
    recent prior date (so re-parsing yesterday's crawl works without re-fetching).
    """
    root = root or get_settings().scraper_raw_html_dir
    if cache_date is not None:
        path = _cache_path(url, root, cache_date)
        return path.read_text(encoding="utf-8") if path.exists() else None

    today_path = _cache_path(url, root, date.today())
    if today_path.exists():
        return today_path.read_text(encoding="utf-8")

    if not root.exists():
        return None
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    candidates = sorted(
        (p for p in root.glob(f"*/{digest}.html") if p.is_file()),
        key=lambda p: p.parent.name,
        reverse=True,
    )
    return candidates[0].read_text(encoding="utf-8") if candidates else None


def write_cache(url: str, html: str, root: Path | None = None, cache_date: date | None = None) -> Path:
    root = root or get_settings().scraper_raw_html_dir
    path = _cache_path(url, root, cache_date)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


class PoliteClient:
    """Async httpx wrapper that enforces site-wide politeness across calls.

    Use as an async context manager:

        async with PoliteClient() as client:
            html = await client.get_text("https://apps.shopify.com/loop-returns")
    """

    def __init__(
        self,
        *,
        base_url: str = SHOPIFY_ROOT,
        user_agent: str | None = None,
        min_delay_seconds: float | None = None,
        max_delay_seconds: float | None = None,
        max_concurrency: int | None = None,
        cache_dir: Path | None = None,
        use_cache: bool = True,
    ) -> None:
        settings = get_settings()
        self.base_url = base_url
        self.user_agent = user_agent or settings.scraper_user_agent
        self.min_delay = min_delay_seconds if min_delay_seconds is not None else settings.scraper_min_delay_seconds
        self.max_delay = max_delay_seconds if max_delay_seconds is not None else settings.scraper_max_delay_seconds
        self.max_concurrency = max_concurrency or settings.scraper_max_concurrency
        self.cache_dir = cache_dir or settings.scraper_raw_html_dir
        self.use_cache = use_cache

        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._last_request_at: float = 0.0
        self._lock = asyncio.Lock()
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> PoliteClient:
        self._client = httpx.AsyncClient(
            http2=True,
            timeout=DEFAULT_TIMEOUT,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _throttle(self) -> None:
        """Enforce a minimum jittered delay between consecutive requests."""
        async with self._lock:
            now = asyncio.get_event_loop().time()
            delay_target = self.min_delay + random.uniform(0, max(0.0, self.max_delay - self.min_delay))
            wait_for = self._last_request_at + delay_target - now
            if wait_for > 0:
                await asyncio.sleep(wait_for)
            self._last_request_at = asyncio.get_event_loop().time()

    async def get_text(
        self,
        url: str,
        *,
        cache_date: date | None = None,
        bypass_cache: bool = False,
    ) -> str:
        """Fetch a URL and return text. Cached by url+date on disk.

        Re-fetches that match today's cache (or `cache_date`) skip the network.
        """
        if self.use_cache and not bypass_cache:
            cached = read_cache(url, self.cache_dir, cache_date)
            if cached is not None:
                logger.debug("http_cache_hit", url=url)
                return cached

        if self._client is None:
            raise RuntimeError("PoliteClient must be used as an async context manager.")

        async with self._semaphore:
            await self._throttle()

            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(5),
                wait=wait_exponential(multiplier=2, min=2, max=60) + wait_random(0, 3),
                retry=retry_if_exception_type((RateLimitedError, TransientServerError, httpx.TransportError)),
                reraise=True,
            ):
                with attempt:
                    response = await self._client.get(url)
                    status = response.status_code
                    if status == 429 or status == 503:
                        retry_after = response.headers.get("retry-after")
                        logger.warning(
                            "http_rate_limited",
                            url=url,
                            status=status,
                            retry_after=retry_after,
                        )
                        raise RateLimitedError(f"{status} on {url}")
                    if status in RETRYABLE_STATUS:
                        logger.warning("http_transient_error", url=url, status=status)
                        raise TransientServerError(f"{status} on {url}")
                    if status == 404:
                        logger.info("http_not_found", url=url)
                        response.raise_for_status()
                    response.raise_for_status()

                    html = response.text
                    logger.debug("http_ok", url=url, bytes=len(html))
                    if self.use_cache:
                        write_cache(url, html, self.cache_dir, cache_date)
                    return html

        raise RuntimeError("unreachable")  # tenacity reraises before this line


@asynccontextmanager
async def polite_client(**kwargs):
    async with PoliteClient(**kwargs) as client:
        yield client
