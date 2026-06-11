"""CSV / Parquet exports for phase-2 deliverables.

Owned here:
- returns_deepdive.csv      (step 4 — thesis gate)
- complaint_clusters.parquet (step 4)
- opportunity_ranking.csv    (step 5)
- newest_winners.csv         (step 5)
- vulnerable_incumbents.csv  (step 5)
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from apps.analysis.complaint_mining import ComplaintCluster
from apps.analysis.metrics import REVIEW_COLS  # noqa: F401 — re-export shape
from apps.logging_setup import get_logger
from apps.scraper.tiers import TIER_1_CATEGORY_PATTERNS

logger = get_logger(__name__)

DEFAULT_EXPORT_DIR = Path("data/exports")

RETURNS_PATTERNS = (
    "returns-and-exchanges",
    "returns-and-warranty",
    "post-purchase",
)


def returns_categories(categories: pd.DataFrame) -> pd.DataFrame:
    """Subset of the categories DataFrame matching the returns thesis."""
    if categories.empty:
        return categories
    mask = categories["category_handle"].apply(
        lambda h: any(p in h for p in RETURNS_PATTERNS)
    )
    return categories[mask].copy()


def build_returns_deepdive(
    app_metrics: pd.DataFrame,
    apps_info: pd.DataFrame,
    categories: pd.DataFrame,
    category_metrics: pd.DataFrame,
    complaint_clusters_by_category: dict[str, list[ComplaintCluster]],
) -> pd.DataFrame:
    """One row per app in the returns categories.

    Joins per-app metrics + static apps info + category-level signals +
    a compact summary of the top complaint clusters for the apps' category.
    This is the "validates or kills the RecoverIQ thesis with data" gate.
    """
    rc = returns_categories(categories)
    if rc.empty or app_metrics.empty:
        return pd.DataFrame()

    df = rc.merge(app_metrics, on="app_handle", how="left")
    df = df.merge(
        apps_info[
            [
                "app_handle", "name", "developer_name", "avg_rating",
                "review_count_total", "launched_date", "built_for_shopify_badge",
            ]
        ],
        on="app_handle", how="left",
    )

    cat_cols = [
        "category_handle",
        "app_count",
        "total_review_velocity_365d",
        "saturation",
        "incumbent_strength_hhi_top3",
        "median_rating",
        "pricing_ceiling_p90",
        "new_entrant_success_rate",
    ]
    cat_slim = category_metrics[
        [c for c in cat_cols if c in category_metrics.columns]
    ].copy()
    df = df.merge(cat_slim, on="category_handle", how="left")

    # Tack on a top-3 complaint summary per category for at-a-glance reading.
    def _top_complaints(handle: str) -> str:
        clusters = complaint_clusters_by_category.get(handle, [])
        labelled = [c for c in clusters if c.label is not None]
        labelled.sort(key=lambda c: c.summary.size, reverse=True)
        if not labelled:
            return ""
        bullets = [
            f"[{c.summary.size}] {c.label.complaint_theme} ({c.label.severity})"
            for c in labelled[:3]
        ]
        return " | ".join(bullets)

    df["top_complaint_clusters"] = df["category_handle"].apply(_top_complaints)

    df = df.sort_values(
        ["category_handle", "review_count_365d"], ascending=[True, False]
    ).reset_index(drop=True)
    return df


def write_returns_deepdive_csv(
    df: pd.DataFrame, export_dir: Path = DEFAULT_EXPORT_DIR
) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "returns_deepdive.csv"
    df.to_csv(path, index=False)
    logger.info("returns_deepdive_written", rows=len(df), path=str(path))
    return path


def write_complaint_clusters_parquet(
    clusters_by_category: dict[str, list[ComplaintCluster]],
    export_dir: Path = DEFAULT_EXPORT_DIR,
) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "complaint_clusters.parquet"
    rows: list[dict] = []
    for category_handle, clusters in clusters_by_category.items():
        for c in clusters:
            row = {
                "category_handle": category_handle,
                "cluster_id": c.summary.cluster_id,
                "size": c.summary.size,
                "representative_app_handles": c.summary.representative_app_handles,
                "sample_quote_count": len(c.sample_quotes),
            }
            if c.label is not None:
                row.update(c.label.as_dict())
            else:
                row.update(
                    {
                        "complaint_theme": None,
                        "severity": None,
                        "fixable_by_software": None,
                        "product_implication": None,
                    }
                )
            rows.append(row)
    pd.DataFrame(rows).to_parquet(path, index=False)
    logger.info("complaint_clusters_written", rows=len(rows), path=str(path))
    return path


def tier_1_categories(categories: pd.DataFrame) -> pd.DataFrame:
    """Categories matching any tier-1 substring pattern (returns + adjacent)."""
    if categories.empty:
        return categories
    mask = categories["category_handle"].apply(
        lambda h: any(p in h for p in TIER_1_CATEGORY_PATTERNS)
    )
    return categories[mask].copy()


# ---------------------------------------------------------------------------
# Step 5: opportunity_ranking, newest_winners, vulnerable_incumbents
# ---------------------------------------------------------------------------

def write_opportunity_ranking_csv(
    scored: pd.DataFrame, export_dir: Path = DEFAULT_EXPORT_DIR
) -> Path:
    """One row per category with the composite score + each component score +
    rank_position. Per the spec acceptance criterion, every score is
    explainable — we keep component columns alongside the composite.
    """
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "opportunity_ranking.csv"
    cols = (
        ["rank_position", "category_handle", "composite_score"]
        + [c for c in scored.columns if c.startswith("score_")]
        + [
            c
            for c in (
                "app_count",
                "total_review_velocity_365d",
                "saturation",
                "incumbent_strength_hhi_top3",
                "median_rating",
                "new_entrant_success_rate",
                "pricing_ceiling_p90",
            )
            if c in scored.columns
        ]
    )
    out = scored[cols].copy() if not scored.empty else scored
    out.to_csv(path, index=False)
    logger.info("opportunity_ranking_written", rows=len(out), path=str(path))
    return path


def build_newest_winners(
    app_metrics: pd.DataFrame,
    apps_info: pd.DataFrame,
    *,
    asof: date | None = None,
    months: int = 18,
    top_percentile: float = 0.90,
) -> pd.DataFrame:
    """Apps launched in the last `months` months whose review_count_365d is
    in the top `top_percentile` of all apps. "Validated demand list."
    """
    if app_metrics.empty or apps_info.empty:
        return pd.DataFrame()
    asof = asof or date.today()
    cutoff = asof - timedelta(days=months * 30)
    info = apps_info.copy()
    info["launched_date"] = pd.to_datetime(info["launched_date"], errors="coerce").dt.date

    merged = app_metrics.merge(info, on="app_handle", how="inner")
    newer = merged[merged["launched_date"].apply(lambda d: bool(d) and d >= cutoff)]
    if newer.empty:
        return newer

    threshold = newer["review_count_365d"].quantile(top_percentile)
    winners = newer[newer["review_count_365d"] >= threshold].copy()
    return winners.sort_values("review_count_365d", ascending=False).reset_index(drop=True)


def write_newest_winners_csv(
    df: pd.DataFrame, export_dir: Path = DEFAULT_EXPORT_DIR
) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "newest_winners.csv"
    df.to_csv(path, index=False)
    logger.info("newest_winners_written", rows=len(df), path=str(path))
    return path


def build_vulnerable_incumbents(
    app_metrics: pd.DataFrame,
    apps_info: pd.DataFrame,
    *,
    min_review_count_percentile: float = 0.75,
    rating_trend_max: float = 0.0,
    reply_rate_max_percentile: float = 0.5,
) -> pd.DataFrame:
    """Apps that look attackable:
      - In the top `min_review_count_percentile` of review_count_total
        (high installs)
      - rating_trend_90d <= rating_trend_max (declining)
      - developer_reply_rate_365d below the catalog median (slow/no support)
    """
    if app_metrics.empty:
        return pd.DataFrame()

    merged = app_metrics.merge(
        apps_info[["app_handle", "name", "developer_name", "avg_rating", "review_count_total"]],
        on="app_handle", how="inner", suffixes=("", "_apps"),
    )
    review_threshold = merged["review_count_total"].quantile(min_review_count_percentile)
    reply_threshold = merged["developer_reply_rate_365d"].quantile(reply_rate_max_percentile)
    mask = (
        (merged["review_count_total"] >= review_threshold)
        & (merged["rating_trend_90d"] <= rating_trend_max)
        & (merged["developer_reply_rate_365d"] <= reply_threshold)
    )
    vuln = merged[mask].copy()
    return vuln.sort_values(
        ["review_count_total", "rating_trend_90d"], ascending=[False, True]
    ).reset_index(drop=True)


def write_vulnerable_incumbents_csv(
    df: pd.DataFrame, export_dir: Path = DEFAULT_EXPORT_DIR
) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "vulnerable_incumbents.csv"
    df.to_csv(path, index=False)
    logger.info("vulnerable_incumbents_written", rows=len(df), path=str(path))
    return path
