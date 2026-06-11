"""Celery task definitions for the scraper.

Task surface (phase 1):
- discover_apps()           — sync sitemap → apps + categories tables
- scrape_listing(handle)    — fetch + parse + upsert one app
- refresh_tier_metadata()   — tier-4 metadata pass orchestration

Phase 3 (reviews) tasks land in a follow-up step.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from celery import shared_task

from apps.db import session_scope
from apps.logging_setup import get_logger
from apps.scraper.http_client import _cache_path, polite_client
from apps.scraper.listing_parser import parse_listing
from apps.scraper.reviews_scraper import scrape_app_reviews
from apps.scraper.sitemap import SITEMAP_ROOT_URL, discover_all_apps
from apps.scraper.tiers import TIER_1_CATEGORY_PATTERNS
from apps.scraper.upsert import (
    mark_apps_seen,
    upsert_categories,
    upsert_discovered_apps,
    upsert_listing,
)

logger = get_logger(__name__)


def _run(coro):
    """Run an async coroutine from a sync Celery task body."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():  # pragma: no cover — only inside notebooks etc.
            return asyncio.run_coroutine_threadsafe(coro, loop).result()
    except RuntimeError:
        pass
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# discover_apps
# ---------------------------------------------------------------------------

async def _discover_apps_async() -> dict:
    async with polite_client() as client:
        apps, categories = await discover_all_apps(client, root_url=SITEMAP_ROOT_URL)

    async with session_scope() as session:
        cat_inserted = await upsert_categories(session, categories)
        app_touched, _ = await upsert_discovered_apps(session, apps)
        await mark_apps_seen(session, [a.app_handle for a in apps])

    out = {
        "apps_seen": len(apps),
        "apps_touched": app_touched,
        "categories_seen": len(categories),
        "categories_new": cat_inserted,
        "ran_at": datetime.now(UTC).isoformat(),
    }
    logger.info("discover_apps_done", **out)
    return out


@shared_task(name="apps.scraper.tasks.discover_apps")
def discover_apps() -> dict:
    return _run(_discover_apps_async())


# ---------------------------------------------------------------------------
# scrape_listing
# ---------------------------------------------------------------------------

async def _scrape_listing_async(app_handle: str) -> dict:
    url = f"https://apps.shopify.com/{app_handle}"
    async with polite_client() as client:
        html = await client.get_text(url)
    record = parse_listing(app_handle, html)

    raw_path = str(_cache_path(url, client.cache_dir))
    async with session_scope() as session:
        app_id = await upsert_listing(session, record, raw_html_path=raw_path)

    out = {
        "app_handle": app_handle,
        "app_id": app_id,
        "name": record.name,
        "categories": len(record.categories),
        "pricing_plans": len(record.pricing_plans),
        "review_count": record.review_count_total,
    }
    logger.info("scrape_listing_done", **out)
    return out


@shared_task(
    name="apps.scraper.tasks.scrape_listing",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def scrape_listing(self, app_handle: str) -> dict:
    return _run(_scrape_listing_async(app_handle))


# ---------------------------------------------------------------------------
# refresh_tier_metadata
# ---------------------------------------------------------------------------

async def _scrape_reviews_async(
    app_handle: str,
    *,
    max_pages_per_phase: int | None = None,
) -> dict:
    result = await scrape_app_reviews(app_handle, max_pages_per_phase=max_pages_per_phase)
    return {
        "app_handle": app_handle,
        "phases": [p.as_dict() for p in result.phases],
        "total_inserted": result.total_inserted,
    }


@shared_task(
    name="apps.scraper.tasks.scrape_reviews",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def scrape_reviews(self, app_handle: str, *, max_pages_per_phase: int | None = None) -> dict:
    return _run(_scrape_reviews_async(app_handle, max_pages_per_phase=max_pages_per_phase))


async def _enumerate_tier_1_app_handles() -> list[str]:
    """Return app handles whose category_handle matches any tier-1 pattern."""
    from sqlalchemy import or_, select

    from db.models import App, AppCategory

    patterns = [AppCategory.category_handle.ilike(f"%{p}%") for p in TIER_1_CATEGORY_PATTERNS]
    stmt = (
        select(App.app_handle)
        .join(AppCategory, AppCategory.app_id == App.id)
        .where(or_(*patterns), App.delisted_at.is_(None))
        .distinct()
    )
    async with session_scope() as session:
        result = await session.execute(stmt)
        return [row[0] for row in result.all()]


@shared_task(name="apps.scraper.tasks.refresh_tier_1_reviews")
def refresh_tier_1_reviews(max_pages_per_phase: int | None = None) -> dict:
    """Fan out scrape_reviews for every tier-1 app currently in the DB."""
    handles = _run(_enumerate_tier_1_app_handles())
    for h in handles:
        scrape_reviews.delay(h, max_pages_per_phase=max_pages_per_phase)
    return {"enqueued": len(handles), "handles_sample": handles[:5]}


@shared_task(name="apps.scraper.tasks.refresh_tier_metadata")
def refresh_tier_metadata(limit: int | None = None) -> dict:
    """Fan out scrape_listing for every known app handle in apps table.

    `limit` caps the number for smoke runs.
    """
    from sqlalchemy import select

    from db.models import App

    async def _enqueue() -> list[str]:
        async with session_scope() as session:
            stmt = select(App.app_handle).where(App.delisted_at.is_(None))
            if limit:
                stmt = stmt.limit(limit)
            result = await session.execute(stmt)
            return [row[0] for row in result.all()]

    handles = _run(_enqueue())
    for h in handles:
        scrape_listing.delay(h)
    return {"enqueued": len(handles)}
