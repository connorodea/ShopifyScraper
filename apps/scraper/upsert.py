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
from apps.scraper.sitemap import DiscoveredApp, DiscoveredCategory
from db.models import App, AppCategory, AppPricingPlan, Category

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
