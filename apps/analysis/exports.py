"""CSV / Parquet exports for phase-2 deliverables.

Step 4 owns:
- returns_deepdive.csv   (thesis gate)
- complaint_clusters.parquet

Step 5 will own:
- opportunity_ranking.csv
- newest_winners.csv
- vulnerable_incumbents.csv
"""

from __future__ import annotations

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
