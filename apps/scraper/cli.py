"""Typer CLI for the scraper. Wired into the Makefile via `make scrape-catalog`."""

from __future__ import annotations

import asyncio

import typer

from apps.cli_style import print_result, progress_bar, status
from apps.logging_setup import configure_logging, get_logger
from apps.scraper.tasks import (
    _discover_apps_async,
    _enumerate_tier_1_app_handles,
    _scrape_listing_async,
    _scrape_reviews_async,
)

configure_logging()
logger = get_logger(__name__)

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
    help="Discover apps, fetch listings, paginate reviews.",
)


@app.command("discover")
def discover() -> None:
    """Pull sitemap.xml and upsert all app handles + categories."""
    with status("fetching sitemap + child indexes"):
        result = asyncio.run(_discover_apps_async())
    print_result("Discovery complete", result)


@app.command("scrape-listing")
def scrape_listing(app_handle: str) -> None:
    """Fetch + parse + upsert a single listing by handle (e.g. 'loop-returns')."""
    with status(f"scraping listing [brand]{app_handle}[/brand]"):
        result = asyncio.run(_scrape_listing_async(app_handle))
    print_result(f"Listing: {app_handle}", result)


@app.command("scrape-catalog")
def scrape_catalog(
    limit: int | None = typer.Option(None, help="Cap on number of listings to scrape"),
    sample: list[str] = typer.Option(  # noqa: B008 — typer idiom
        None,
        "--sample",
        "-s",
        help="Specific app handles to scrape (skip sitemap-driven enumeration).",
    ),
    inline: bool = typer.Option(
        True,
        "--inline/--celery",
        help="Run inline (foreground, sequential, polite). --celery enqueues tasks instead.",
    ),
) -> None:
    """Tier-4 metadata pass: discover + scrape all listings (or a sample).

    Inline mode runs everything in a single async loop respecting global rate
    limits — best for smoke runs / first crawl. Celery mode fans out via the
    worker pool.
    """

    async def _run() -> None:
        # Always refresh discovery first so the apps table is current.
        await _discover_apps_async()

        if sample:
            handles = list(sample)
        else:
            from sqlalchemy import select

            from apps.db import session_scope
            from db.models import App

            async with session_scope() as session:
                stmt = select(App.app_handle).where(App.delisted_at.is_(None))
                if limit:
                    stmt = stmt.limit(limit)
                result = await session.execute(stmt)
                handles = [row[0] for row in result.all()]

        logger.info("scrape_catalog_starting", target=len(handles))
        ok = 0
        fail = 0
        with progress_bar() as bar:
            task = bar.add_task("scraping listings", total=len(handles))
            for handle in handles:
                try:
                    await _scrape_listing_async(handle)
                    ok += 1
                except Exception as exc:
                    logger.exception("scrape_listing_failed", app_handle=handle, error=str(exc))
                    fail += 1
                bar.update(task, advance=1, description=f"scraping listings · [muted]{handle}[/muted]")
        logger.info("scrape_catalog_done", ok=ok, fail=fail)
        print_result("Catalog crawl complete", {"ok": ok, "failed": fail, "target": len(handles)})

    if inline:
        asyncio.run(_run())
        return

    # Celery mode: fire-and-forget enqueue
    from apps.scraper.tasks import discover_apps, refresh_tier_metadata

    discover_apps.delay()
    refresh_tier_metadata.delay(limit=limit)
    print_result(
        "Enqueued via Celery",
        {"discover_apps": True, "refresh_tier_metadata_limit": limit},
    )


@app.command("scrape-reviews")
def scrape_reviews_cmd(
    app_handle: str = typer.Argument(..., help="App handle (e.g. 'loop-returns')."),
    max_pages_per_phase: int | None = typer.Option(
        None,
        "--max-pages",
        help="Cap on pages per phase (1star/2star/all). Useful for smoke runs.",
    ),
) -> None:
    """Scrape reviews for one app: 1-star then 2-star then everything (resumable)."""
    with status(f"scraping reviews [brand]{app_handle}[/brand]"):
        result = asyncio.run(
            _scrape_reviews_async(app_handle, max_pages_per_phase=max_pages_per_phase)
        )
    print_result(f"Reviews: {app_handle}", result)


@app.command("scrape-tier-1")
def scrape_tier_1(
    max_pages_per_phase: int | None = typer.Option(
        None, "--max-pages", help="Cap pages per phase per app"
    ),
    limit: int | None = typer.Option(
        None, "--limit", help="Cap on number of apps (for smoke runs)"
    ),
    inline: bool = typer.Option(
        True,
        "--inline/--celery",
        help="Inline (foreground, polite) vs Celery fan-out.",
    ),
) -> None:
    """Tier-1 review crawl: returns + adjacent categories first.

    Requires that listings have been scraped (so app_categories is populated).
    """
    async def _run() -> None:
        with status("enumerating tier-1 apps"):
            handles = await _enumerate_tier_1_app_handles()
        if limit:
            handles = handles[:limit]
        logger.info("tier_1_reviews_starting", target=len(handles))
        ok = 0
        fail = 0
        with progress_bar() as bar:
            task = bar.add_task("tier-1 reviews", total=len(handles))
            for h in handles:
                try:
                    await _scrape_reviews_async(h, max_pages_per_phase=max_pages_per_phase)
                    ok += 1
                except Exception as exc:
                    logger.exception("scrape_reviews_failed", app_handle=h, error=str(exc))
                    fail += 1
                bar.update(task, advance=1, description=f"tier-1 reviews · [muted]{h}[/muted]")
        logger.info("tier_1_reviews_done", ok=ok, fail=fail)
        print_result("Tier-1 reviews complete", {"ok": ok, "failed": fail, "target": len(handles)})

    if inline:
        asyncio.run(_run())
        return
    from apps.scraper.tasks import refresh_tier_1_reviews
    refresh_tier_1_reviews.delay(max_pages_per_phase=max_pages_per_phase)
    print_result("Enqueued tier-1 reviews via Celery", {"max_pages_per_phase": max_pages_per_phase})


if __name__ == "__main__":
    app()
