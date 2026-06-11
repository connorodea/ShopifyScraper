"""Typer CLI for the scraper. Wired into the Makefile via `make scrape-catalog`."""

from __future__ import annotations

import asyncio

import typer

from apps.logging_setup import configure_logging, get_logger
from apps.scraper.tasks import (
    _discover_apps_async,
    _scrape_listing_async,
)

configure_logging()
logger = get_logger(__name__)

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command("discover")
def discover() -> None:
    """Pull sitemap.xml and upsert all app handles + categories."""
    result = asyncio.run(_discover_apps_async())
    typer.echo(result)


@app.command("scrape-listing")
def scrape_listing(app_handle: str) -> None:
    """Fetch + parse + upsert a single listing by handle (e.g. 'loop-returns')."""
    result = asyncio.run(_scrape_listing_async(app_handle))
    typer.echo(result)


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
        for handle in handles:
            try:
                await _scrape_listing_async(handle)
                ok += 1
            except Exception as exc:
                logger.exception("scrape_listing_failed", app_handle=handle, error=str(exc))
                fail += 1
        logger.info("scrape_catalog_done", ok=ok, fail=fail)

    if inline:
        asyncio.run(_run())
        return

    # Celery mode: fire-and-forget enqueue
    from apps.scraper.tasks import discover_apps, refresh_tier_metadata

    discover_apps.delay()
    refresh_tier_metadata.delay(limit=limit)
    typer.echo("enqueued discover_apps + refresh_tier_metadata")


if __name__ == "__main__":
    app()
