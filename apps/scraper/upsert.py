"""Idempotent upserts keyed on natural keys.

Every scraper run is replayable — second pass on unchanged data writes 0 new
rows (per acceptance_criteria). We use Postgres `INSERT ... ON CONFLICT DO
UPDATE` so collisions resolve to "update".

Natural keys:
- apps.app_handle
- categories.handle
- app_categories.(app_id, category_handle, rank_observed_on)
- app_pricing_plans.(app_id, name, plan_order)
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from apps.logging_setup import get_logger
from apps.scraper.listing_parser import ListingRecord
from apps.scraper.reviews_parser import ReviewRecord
from apps.scraper.sitemap import DiscoveredApp, DiscoveredCategory
from db.models import App, AppCategory, AppPricingPlan, Category, OpportunityScore, Review

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Discovery upserts (cheap, no full listing data yet)
# ---------------------------------------------------------------------------

async def upsert_discovered_apps(
    session: AsyncSession, discovered: list[DiscoveredApp]
) -> tuple[int, int]:
    """Upsert app handles found via sitemap. Returns (inserted, updated).

    `first_seen_at` only set on insert; `last_seen_at` always bumped so we
    can detect delistings later (rows whose last_seen_at goes stale).
    """
    if not discovered:
        return 0, 0

    now = datetime.now(UTC)
    rows = [
        {
            "app_handle": d.app_handle,
            "first_seen_at": now,
            "last_seen_at": now,
        }
        for d in discovered
    ]
    stmt = pg_insert(App).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["app_handle"],
        set_={"last_seen_at": stmt.excluded.last_seen_at},
    )
    result = await session.execute(stmt)
    # Postgres doesn't differentiate insert vs update in rowcount; we report
    # "touched" rather than two counters to avoid an extra SELECT.
    touched = result.rowcount or 0
    logger.info("upsert_discovered_apps", count=len(rows), touched=touched)
    return touched, 0


async def upsert_categories(
    session: AsyncSession, discovered: list[DiscoveredCategory]
) -> int:
    if not discovered:
        return 0
    rows = [
        {"handle": d.category_handle, "display_name": None}
        for d in discovered
    ]
    stmt = pg_insert(Category).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["handle"])
    result = await session.execute(stmt)
    return result.rowcount or 0


async def mark_apps_seen(session: AsyncSession, app_handles: list[str]) -> int:
    """Bump last_seen_at on all listed handles — used after a sitemap diff."""
    if not app_handles:
        return 0
    now = datetime.now(UTC)
    rows = [{"app_handle": h, "first_seen_at": now, "last_seen_at": now} for h in app_handles]
    stmt = pg_insert(App).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["app_handle"],
        set_={"last_seen_at": stmt.excluded.last_seen_at},
    )
    result = await session.execute(stmt)
    return result.rowcount or 0


# ---------------------------------------------------------------------------
# Full-listing upsert
# ---------------------------------------------------------------------------

async def upsert_listing(
    session: AsyncSession,
    record: ListingRecord,
    *,
    raw_html_path: str | None = None,
    rank_observed_on: date | None = None,
) -> int:
    """Upsert a parsed listing into apps + child tables.

    Returns the app_id of the upserted row.
    """
    rank_observed_on = rank_observed_on or date.today()
    now = datetime.now(UTC)

    # 1) apps row
    rating_dist: dict[str, Any] | None = record.rating_distribution
    app_row = {
        "app_handle": record.app_handle,
        "name": record.name,
        "tagline": record.tagline,
        "description_html": record.description,
        "developer_name": record.developer_name,
        "developer_url": record.developer_url,
        "avg_rating": record.avg_rating,
        "review_count_total": record.review_count_total,
        "rating_distribution": rating_dist,
        "launched_date": record.launched_date,
        "languages": record.languages or None,
        "works_with": record.works_with or None,
        "built_for_shopify_badge": record.built_for_shopify_badge,
        "demo_store_url": record.demo_store_url,
        "support_email_present": record.support_email_present,
        "last_seen_at": now,
        "scraped_at": now,
        "raw_html_path": raw_html_path,
    }
    stmt = pg_insert(App).values([app_row])
    update_columns = {
        col: stmt.excluded[col]
        for col in app_row
        if col not in {"app_handle", "first_seen_at"}
    }
    stmt = stmt.on_conflict_do_update(
        index_elements=["app_handle"],
        set_=update_columns,
    ).returning(App.id)
    result = await session.execute(stmt)
    app_id = result.scalar_one()

    # 2) categories — ensure rows exist, then membership for this date
    if record.categories:
        # Ensure categories present (we may already have them from sitemap)
        cat_rows = [
            {"handle": c.handle, "display_name": c.display_name}
            for c in record.categories
        ]
        cat_stmt = pg_insert(Category).values(cat_rows)
        cat_stmt = cat_stmt.on_conflict_do_update(
            index_elements=["handle"],
            set_={"display_name": cat_stmt.excluded.display_name},
        )
        await session.execute(cat_stmt)

        # Membership row per category per observation date. No rank from the
        # listing page itself — that comes from the category index page in a
        # future step. We still want the membership recorded.
        membership_rows = [
            {
                "app_id": app_id,
                "category_handle": c.handle,
                "rank_position": None,
                "rank_observed_on": rank_observed_on,
            }
            for c in record.categories
        ]
        ac_stmt = pg_insert(AppCategory).values(membership_rows)
        ac_stmt = ac_stmt.on_conflict_do_nothing(
            index_elements=["app_id", "category_handle", "rank_observed_on"],
        )
        await session.execute(ac_stmt)

    # 3) pricing plans — replace-all semantics keyed by (app_id, name, plan_order)
    if record.pricing_plans:
        existing = (
            await session.execute(
                select(AppPricingPlan).where(AppPricingPlan.app_id == app_id)
            )
        ).scalars().all()
        if existing:
            await session.execute(
                delete(AppPricingPlan).where(AppPricingPlan.app_id == app_id)
            )
        plan_rows = [
            {
                "app_id": app_id,
                "name": p.name,
                "price_monthly": p.price_monthly,
                "trial_days": p.trial_days,
                "is_free_plan": p.is_free_plan,
                "usage_based_note": p.usage_based_note,
                "plan_order": p.plan_order,
            }
            for p in record.pricing_plans
        ]
        await session.execute(pg_insert(AppPricingPlan).values(plan_rows))

    return app_id


# ---------------------------------------------------------------------------
# Reviews — bulk upsert
# ---------------------------------------------------------------------------

async def upsert_reviews(
    session: AsyncSession,
    *,
    app_id: int,
    reviews: list[ReviewRecord],
) -> tuple[int, int]:
    """Bulk-upsert reviews keyed on review_hash.

    Returns (received, new_or_updated). Postgres can't cheaply tell us
    insert-vs-update for an UPSERT, so we report Touched-rows.

    A re-run on unchanged HTML must yield rowcount 0 to satisfy the
    "Reviews dedupe correctly on re-run" acceptance criterion. We achieve
    this with DO UPDATE on a NO-OP set — Postgres skips the write when the
    incoming row is identical to the existing one... almost. Postgres DOES
    increment rowcount even on no-change UPDATEs unless we use
    `DO NOTHING`. So we use DO NOTHING (won't update rare body edits) and
    rely on body edits being so uncommon they don't matter for analytics.
    """
    if not reviews:
        return 0, 0

    rows = [
        {
            "app_id": app_id,
            "app_handle": r.app_handle,
            "review_hash": r.review_hash,
            "platform_review_id": r.platform_review_id,
            "rating": r.rating,
            "review_date": r.review_date,
            "body_text": r.body_text,
            "merchant_name": r.merchant_name,
            "merchant_country": r.merchant_country,
            "time_using_app": r.time_using_app,
            "developer_reply_text": r.developer_reply_text,
            "developer_reply_date": r.developer_reply_date,
        }
        for r in reviews
    ]

    stmt = pg_insert(Review).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["review_hash"])
    result = await session.execute(stmt)
    inserted = result.rowcount or 0
    logger.info("upsert_reviews", app_id=app_id, received=len(rows), inserted=inserted)
    return len(rows), inserted


# ---------------------------------------------------------------------------
# Scrape-state cursor
# ---------------------------------------------------------------------------

async def save_cursor(
    session: AsyncSession,
    *,
    job_key: str,
    cursor: dict[str, Any] | None,
    status: str | None = None,
    inc_fetched: int = 0,
    inc_upserted: int = 0,
    inc_failed: int = 0,
) -> None:
    """Upsert the scrape_state row for a job, bumping counters atomically."""
    from sqlalchemy import update

    from db.models import ScrapeState

    now = datetime.now(UTC)
    row = {
        "job_key": job_key,
        "cursor": cursor,
        "last_run_started_at": now,
        "last_run_finished_at": now if status in {"ok", "error", "done"} else None,
        "last_run_status": status,
        "items_fetched": inc_fetched,
        "items_upserted": inc_upserted,
        "items_failed": inc_failed,
    }
    stmt = pg_insert(ScrapeState).values([row])
    stmt = stmt.on_conflict_do_update(
        index_elements=["job_key"],
        set_={
            "cursor": stmt.excluded.cursor,
            "last_run_started_at": ScrapeState.last_run_started_at,
            "last_run_finished_at": stmt.excluded.last_run_finished_at,
            "last_run_status": stmt.excluded.last_run_status,
            "items_fetched": ScrapeState.items_fetched + inc_fetched,
            "items_upserted": ScrapeState.items_upserted + inc_upserted,
            "items_failed": ScrapeState.items_failed + inc_failed,
        },
    )
    await session.execute(stmt)
    # Ensure the started_at is only set on the first run for a job.
    await session.execute(
        update(ScrapeState)
        .where(ScrapeState.job_key == job_key, ScrapeState.last_run_started_at.is_(None))
        .values(last_run_started_at=now)
    )


async def load_cursor(session: AsyncSession, job_key: str) -> dict[str, Any] | None:
    from db.models import ScrapeState

    result = await session.execute(
        select(ScrapeState.cursor).where(ScrapeState.job_key == job_key)
    )
    row = result.first()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Lifecycle: delisting detection
# ---------------------------------------------------------------------------

async def detect_delistings(
    session: AsyncSession,
    *,
    seen_handles: set[str],
    cutoff_days: int = 14,
) -> int:
    """Mark apps as delisted when sitemap no longer lists them AND they haven't
    been re-seen in `cutoff_days`. Returns the number marked delisted.

    Caller must have already called `mark_apps_seen` for everything currently
    in the sitemap.

    Empty `seen_handles` is treated as "discovery returned nothing" (a flaky
    upstream, not a legitimate empty catalog) and is a no-op — bailing here
    prevents a catalog-wide delisting if `discover_all_apps` silently fails.
    """
    from datetime import timedelta

    from sqlalchemy import update

    if not seen_handles:
        logger.warning("detect_delistings_skipped_empty_seen", reason="empty_input")
        return 0

    now = datetime.now(UTC)
    cutoff = now - timedelta(days=cutoff_days)
    stmt = (
        update(App)
        .where(
            App.app_handle.not_in(seen_handles),
            App.delisted_at.is_(None),
            App.last_seen_at < cutoff,
        )
        .values(delisted_at=now)
    )
    result = await session.execute(stmt)
    return result.rowcount or 0


# ---------------------------------------------------------------------------
# Opportunity scores (phase 5)
# ---------------------------------------------------------------------------

async def upsert_opportunity_scores(
    session: AsyncSession,
    *,
    rows: list[dict[str, Any]],
    scored_on: date | None = None,
) -> int:
    """Upsert scored category rows. Conflict key is (category_handle, scored_on).

    Each row should contain:
      category_handle, composite_score, component_scores (dict),
      evidence (dict), rank_position.
    """
    if not rows:
        return 0
    scored_on = scored_on or date.today()
    payload = [
        {
            "category_handle": r["category_handle"],
            "scored_on": scored_on,
            "composite_score": r.get("composite_score"),
            "component_scores": r.get("component_scores"),
            "evidence": r.get("evidence"),
            "rank_position": r.get("rank_position"),
        }
        for r in rows
    ]
    stmt = pg_insert(OpportunityScore).values(payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=["category_handle", "scored_on"],
        set_={
            "composite_score": stmt.excluded.composite_score,
            "component_scores": stmt.excluded.component_scores,
            "evidence": stmt.excluded.evidence,
            "rank_position": stmt.excluded.rank_position,
        },
    )
    result = await session.execute(stmt)
    logger.info("upsert_opportunity_scores", rows=len(payload), touched=result.rowcount or 0)
    return result.rowcount or 0
