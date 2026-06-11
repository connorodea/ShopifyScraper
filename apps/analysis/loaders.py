"""DB-backed loaders that hand the analysis layer plain pandas DataFrames.

This is the only place in `apps/analysis` that touches Postgres — all other
modules accept DataFrames so they're trivially unit-testable on synthetic
data.
"""

from __future__ import annotations

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.db import session_scope
from db.models import App, AppCategory, AppPricingPlan, Review


async def load_reviews_df(
    session: AsyncSession | None = None,
    *,
    app_handles: list[str] | None = None,
    min_rating: int | None = None,
    max_rating: int | None = None,
) -> pd.DataFrame:
    """Load reviews into a DataFrame, optionally filtered.

    Columns: app_id, app_handle, rating, review_date, body_text,
             developer_reply_date, merchant_country.
    """
    columns = [
        Review.app_id,
        Review.app_handle,
        Review.rating,
        Review.review_date,
        Review.body_text,
        Review.developer_reply_date,
        Review.merchant_country,
    ]
    stmt = select(*columns)
    if app_handles is not None:
        stmt = stmt.where(Review.app_handle.in_(app_handles))
    if min_rating is not None:
        stmt = stmt.where(Review.rating >= min_rating)
    if max_rating is not None:
        stmt = stmt.where(Review.rating <= max_rating)

    return await _frame_from_select(session, stmt, [c.key for c in columns])


async def load_apps_df(
    session: AsyncSession | None = None,
    *,
    include_delisted: bool = False,
) -> pd.DataFrame:
    columns = [
        App.id.label("app_id"),
        App.app_handle,
        App.name,
        App.developer_name,
        App.avg_rating,
        App.review_count_total,
        App.launched_date,
        App.built_for_shopify_badge,
        App.delisted_at,
    ]
    stmt = select(*columns)
    if not include_delisted:
        stmt = stmt.where(App.delisted_at.is_(None))
    return await _frame_from_select(
        session, stmt,
        ["app_id", "app_handle", "name", "developer_name", "avg_rating",
         "review_count_total", "launched_date", "built_for_shopify_badge",
         "delisted_at"],
    )


async def load_pricing_df(session: AsyncSession | None = None) -> pd.DataFrame:
    columns = [
        AppPricingPlan.app_id,
        AppPricingPlan.name,
        AppPricingPlan.price_monthly,
        AppPricingPlan.is_free_plan,
        AppPricingPlan.plan_order,
    ]
    stmt = select(*columns, App.app_handle).join(App, App.id == AppPricingPlan.app_id)
    cols = ["app_id", "name", "price_monthly", "is_free_plan", "plan_order", "app_handle"]
    return await _frame_from_select(session, stmt, cols)


async def load_categories_df(session: AsyncSession | None = None) -> pd.DataFrame:
    """Long format: one row per (app, category) membership."""
    stmt = select(
        AppCategory.app_id, AppCategory.category_handle, App.app_handle
    ).join(App, App.id == AppCategory.app_id).distinct()
    return await _frame_from_select(session, stmt, ["app_id", "category_handle", "app_handle"])


async def _frame_from_select(
    session: AsyncSession | None, stmt, columns: list[str]
) -> pd.DataFrame:
    if session is not None:
        result = await session.execute(stmt)
        rows = result.all()
    else:
        async with session_scope() as s:
            result = await s.execute(stmt)
            rows = result.all()
    return pd.DataFrame.from_records(rows, columns=columns)
