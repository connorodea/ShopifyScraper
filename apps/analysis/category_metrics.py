"""Category-level aggregates.

Inputs are pandas DataFrames; the DB sits behind `loaders.py`. Pure functions
keep the analytic surface unit-testable.

Per spec, we compute:
- saturation         = app_count / total category review_velocity_365d
                       (demand_per_competitor — higher = less competition)
- incumbent_strength = HHI of review_velocity_365d among top 3 (0-1 scale,
                       1 = one app owns the category)
- median_rating      = median avg_rating_lifetime across category apps
- new_entrant_success_rate = share of apps launched <18mo ago with
                       review_count_total >= 50
- pricing_ceiling    = p90 of paid price_monthly across the category
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from apps.logging_setup import get_logger

logger = get_logger(__name__)


def _hhi_top_n(velocities: pd.Series, n: int = 3) -> float:
    """Herfindahl-Hirschman Index on the top-N values, normalized 0..1.

    HHI on shares (not the SEC 0-10000 scale). If the category has fewer than
    `n` apps, the missing slots count as zero share (i.e., low concentration).
    """
    v = velocities.dropna()
    if v.empty:
        return float("nan")
    total = float(v.sum())
    if total <= 0:
        return 0.0
    top = v.sort_values(ascending=False).head(n)
    shares = top / total
    return float((shares**2).sum())


def compute_category_metrics(
    app_metrics: pd.DataFrame,
    pricing: pd.DataFrame,
    categories: pd.DataFrame,
    apps_info: pd.DataFrame,
    *,
    asof: date | None = None,
    new_entrant_months: int = 18,
    new_entrant_review_threshold: int = 50,
) -> pd.DataFrame:
    """Compute per-category aggregates.

    Required:
      app_metrics: output of compute_app_metrics (has review_count_365d etc.)
      pricing:    long-form, columns include app_handle, price_monthly
      categories: long-form, columns include app_handle, category_handle
      apps_info:  per-app static info, must include app_handle, launched_date,
                  review_count_total
    """
    asof = asof or date.today()
    cutoff = asof - timedelta(days=new_entrant_months * 30)

    if categories.empty:
        return pd.DataFrame(
            columns=[
                "category_handle", "app_count",
                "total_review_velocity_365d", "saturation",
                "incumbent_strength_hhi_top3", "median_rating",
                "new_entrant_count", "new_entrant_success_rate",
                "pricing_ceiling_p90",
            ]
        )

    velocity = app_metrics[["app_handle", "review_count_365d"]].rename(
        columns={"review_count_365d": "velocity_365d"}
    )
    rated = app_metrics[["app_handle", "avg_rating_lifetime"]]
    info = apps_info[["app_handle", "launched_date", "review_count_total"]].copy()
    info["launched_date"] = pd.to_datetime(info["launched_date"], errors="coerce").dt.date

    cat_velocity = categories.merge(velocity, on="app_handle", how="left")
    cat_rated = categories.merge(rated, on="app_handle", how="left")
    cat_info = categories.merge(info, on="app_handle", how="left")

    rows: list[dict] = []
    for handle, group in cat_velocity.groupby("category_handle"):
        velocities = group["velocity_365d"].fillna(0)
        app_count = group["app_handle"].nunique()
        total_v = float(velocities.sum())
        saturation = float(app_count / total_v) if total_v > 0 else float("nan")
        hhi = _hhi_top_n(velocities, n=3)

        rated_group = cat_rated[cat_rated["category_handle"] == handle]
        median_rating = float(rated_group["avg_rating_lifetime"].median())

        info_group = cat_info[cat_info["category_handle"] == handle].copy()
        is_new = info_group["launched_date"].apply(
            lambda d: bool(d and d >= cutoff)
        )
        new_count = int(is_new.sum())
        if new_count > 0:
            successful = (
                (is_new) & (info_group["review_count_total"].fillna(0) >= new_entrant_review_threshold)
            ).sum()
            new_rate = float(successful / new_count)
        else:
            new_rate = float("nan")

        price_group = pricing.merge(
            group[["app_handle"]], on="app_handle", how="inner"
        )
        paid = price_group[
            price_group["price_monthly"].notna()
            & (price_group["price_monthly"] > 0)
        ]
        ceiling = (
            float(np.nanpercentile(paid["price_monthly"].astype(float), 90))
            if not paid.empty else float("nan")
        )

        rows.append(
            {
                "category_handle": handle,
                "app_count": app_count,
                "total_review_velocity_365d": total_v,
                "saturation": saturation,
                "incumbent_strength_hhi_top3": hhi,
                "median_rating": median_rating if not np.isnan(median_rating) else None,
                "new_entrant_count": new_count,
                "new_entrant_success_rate": new_rate,
                "pricing_ceiling_p90": ceiling,
            }
        )

    return pd.DataFrame(rows).sort_values("total_review_velocity_365d", ascending=False).reset_index(drop=True)
