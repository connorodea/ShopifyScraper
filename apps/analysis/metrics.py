"""Per-app metrics computed from the reviews table.

Pure pandas functions so unit tests don't need a live DB. The DB-backed
entry point `load_reviews_df` is the only place that touches Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from apps.logging_setup import get_logger

logger = get_logger(__name__)


# Columns expected in the input reviews DataFrame.
REVIEW_COLS = (
    "app_handle",
    "app_id",
    "rating",
    "review_date",
    "developer_reply_date",
)


@dataclass(frozen=True, slots=True)
class MetricsWindow:
    """The windows we compute over. asof is the cut-off date (default = today)."""

    asof: date
    d30: date
    d90: date
    d365: date

    @classmethod
    def from_asof(cls, asof: date | None = None) -> MetricsWindow:
        asof = asof or date.today()
        return cls(
            asof=asof,
            d30=asof - timedelta(days=30),
            d90=asof - timedelta(days=90),
            d365=asof - timedelta(days=365),
        )


def _ensure_date_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Force review_date / developer_reply_date to `date` (not Timestamp).

    Some callers pass parquet/CSV-loaded data where the columns are Timestamp;
    others pass synthetic Python dates. Normalise once.
    """
    out = df.copy()
    if "review_date" in out.columns:
        out["review_date"] = pd.to_datetime(out["review_date"], errors="coerce").dt.date
    if "developer_reply_date" in out.columns:
        out["developer_reply_date"] = pd.to_datetime(
            out["developer_reply_date"], errors="coerce"
        ).dt.date
    return out


def compute_app_metrics(
    reviews: pd.DataFrame,
    *,
    asof: date | None = None,
) -> pd.DataFrame:
    """Compute per-app metrics from a flat reviews DataFrame.

    Required columns: app_handle, rating (1-5), review_date.
    Optional: developer_reply_date.

    Returns one row per app_handle with:
        review_count_total
        review_count_30d / 90d / 365d
        avg_rating_lifetime
        avg_rating_90d
        rating_trend_90d              (avg_rating_90d - avg_rating_lifetime)
        negative_share_365d           (share of ratings <=2 in trailing 12mo)
        developer_reply_rate_365d
        developer_reply_median_latency_days
    """
    if reviews.empty:
        return pd.DataFrame(columns=[
            "app_handle", "review_count_total",
            "review_count_30d", "review_count_90d", "review_count_365d",
            "avg_rating_lifetime", "avg_rating_90d", "rating_trend_90d",
            "negative_share_365d", "developer_reply_rate_365d",
            "developer_reply_median_latency_days",
        ])

    df = _ensure_date_columns(reviews)
    win = MetricsWindow.from_asof(asof)

    def _agg(group: pd.DataFrame) -> pd.Series:
        total = len(group)
        in_30 = (group["review_date"] >= win.d30).sum()
        in_90 = (group["review_date"] >= win.d90).sum()
        in_365 = (group["review_date"] >= win.d365).sum()

        avg_lifetime = float(group["rating"].mean())
        last_90 = group[group["review_date"] >= win.d90]
        avg_90 = float(last_90["rating"].mean()) if len(last_90) else np.nan

        last_365 = group[group["review_date"] >= win.d365]
        if len(last_365):
            neg_share = float(((last_365["rating"] <= 2).sum()) / len(last_365))
        else:
            neg_share = np.nan

        if "developer_reply_date" in group.columns and len(last_365):
            replied = last_365["developer_reply_date"].notna()
            reply_rate = float(replied.sum() / len(last_365))
            if replied.any():
                lat = (
                    pd.to_datetime(last_365.loc[replied, "developer_reply_date"])
                    - pd.to_datetime(last_365.loc[replied, "review_date"])
                ).dt.days
                median_lat = float(lat.median())
            else:
                median_lat = np.nan
        else:
            reply_rate = np.nan
            median_lat = np.nan

        return pd.Series(
            {
                "review_count_total": total,
                "review_count_30d": int(in_30),
                "review_count_90d": int(in_90),
                "review_count_365d": int(in_365),
                "avg_rating_lifetime": round(avg_lifetime, 4),
                "avg_rating_90d": (round(avg_90, 4) if not np.isnan(avg_90) else np.nan),
                "rating_trend_90d": (
                    round(avg_90 - avg_lifetime, 4) if not np.isnan(avg_90) else np.nan
                ),
                "negative_share_365d": (
                    round(neg_share, 4) if not np.isnan(neg_share) else np.nan
                ),
                "developer_reply_rate_365d": (
                    round(reply_rate, 4) if not np.isnan(reply_rate) else np.nan
                ),
                "developer_reply_median_latency_days": (
                    round(median_lat, 2) if not np.isnan(median_lat) else np.nan
                ),
            }
        )

    out = df.groupby("app_handle", as_index=False).apply(_agg, include_groups=False)
    return out.reset_index(drop=True)


def estimate_mrr_proxy(
    metrics: pd.DataFrame,
    pricing: pd.DataFrame,
    *,
    install_to_review_ratio: float = 30.0,
) -> pd.DataFrame:
    """Add `estimated_mrr_proxy_monthly` to per-app metrics.

    Formula (documented as a *proxy*, NOT ground truth):
        installs_proxy = review_velocity_30d × install_to_review_ratio × 30
                       (i.e. 30d reviews × ratio × 30 ≈ monthly installs)
        blended_price   = median(price_monthly) over the app's paid plans,
                          or `0` if only free plans exist
        mrr_proxy       = installs_proxy × blended_price × adoption_assumption

    Where `adoption_assumption` is the % of installs that upgrade to a paid
    plan. We use 0.05 (5%) as a conservative default — this is the lever the
    user tunes in scoring.yaml later.

    Returns the input `metrics` DataFrame with a new `estimated_mrr_proxy`
    column. NaN where pricing is unknown.
    """
    if metrics.empty:
        out = metrics.copy()
        out["estimated_mrr_proxy"] = pd.Series(dtype=float)
        return out

    paid = pricing[pricing["price_monthly"].notna() & (pricing["price_monthly"] > 0)]
    median_paid = paid.groupby("app_handle")["price_monthly"].median().rename("blended_price")
    enriched = metrics.merge(median_paid, on="app_handle", how="left")

    adoption_assumption = Decimal("0.05")
    enriched["estimated_mrr_proxy"] = (
        enriched["review_count_30d"].astype(float)
        * install_to_review_ratio
        * enriched["blended_price"].astype(float)
        * float(adoption_assumption)
    ).round(2)
    enriched.drop(columns=["blended_price"], inplace=True)
    return enriched


def pricing_position(
    metrics: pd.DataFrame,
    pricing: pd.DataFrame,
    categories: pd.DataFrame,
) -> pd.DataFrame:
    """Add a `pricing_position` column: the app's blended paid price as a
    ratio of its category median.

    Categories is a long-format DataFrame with (app_handle, category_handle).
    An app in multiple categories gets the MIN ratio (cheapest peer set).
    """
    if metrics.empty or categories.empty:
        out = metrics.copy()
        out["pricing_position"] = pd.Series(dtype=float)
        return out

    paid = pricing[pricing["price_monthly"].notna() & (pricing["price_monthly"] > 0)]
    blended = (
        paid.groupby("app_handle")["price_monthly"]
        .median()
        .rename("blended_price")
        .reset_index()
    )

    cat_join = categories.merge(blended, on="app_handle", how="inner")
    cat_median = (
        cat_join.groupby("category_handle")["blended_price"]
        .median()
        .rename("category_median_price")
        .reset_index()
    )

    long_form = (
        categories.merge(blended, on="app_handle", how="inner")
        .merge(cat_median, on="category_handle", how="inner")
    )
    long_form["pricing_position"] = (
        long_form["blended_price"] / long_form["category_median_price"]
    )

    ratio_per_app = (
        long_form.groupby("app_handle")["pricing_position"]
        .min()
        .reset_index()
    )

    return metrics.merge(ratio_per_app, on="app_handle", how="left")
