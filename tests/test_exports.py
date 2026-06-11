"""Exports module — verifies the returns deepdive and parquet writers."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from apps.analysis.complaint_mining import (
    ClusterLabel,
    ClusterSummary,
    ComplaintCluster,
)
from apps.analysis.exports import (
    build_returns_deepdive,
    returns_categories,
    write_complaint_clusters_parquet,
    write_returns_deepdive_csv,
)


def test_returns_categories_filters_to_returns_handles() -> None:
    cats = pd.DataFrame(
        {
            "app_handle": ["a", "b", "c", "d"],
            "category_handle": [
                "orders-and-shipping-returns-and-warranty-returns-and-exchanges",
                "orders-and-shipping-orders-order-tracking",
                "marketing-and-conversion",
                "post-purchase-something",
            ],
        }
    )
    out = returns_categories(cats)
    assert set(out["app_handle"]) == {"a", "d"}


def test_build_returns_deepdive_joins_metrics_and_complaints(tmp_path: Path) -> None:
    cats = pd.DataFrame(
        {
            "app_handle": ["loop", "rivals"],
            "category_handle": [
                "orders-and-shipping-returns-and-warranty-returns-and-exchanges",
                "orders-and-shipping-returns-and-warranty-returns-and-exchanges",
            ],
        }
    )
    app_metrics = pd.DataFrame(
        {
            "app_handle": ["loop", "rivals"],
            "review_count_total": [427, 50],
            "review_count_365d": [100, 20],
            "negative_share_365d": [0.10, 0.40],
            "developer_reply_rate_365d": [0.90, 0.30],
        }
    )
    apps_info = pd.DataFrame(
        {
            "app_handle": ["loop", "rivals"],
            "name": ["Loop", "Rivals"],
            "developer_name": ["Loop Inc", "Rivals LLC"],
            "avg_rating": [4.7, 3.4],
            "review_count_total": [427, 50],
            "launched_date": [date(2021, 5, 27), date(2025, 1, 1)],
            "built_for_shopify_badge": [False, False],
        }
    )
    cat_metrics = pd.DataFrame(
        {
            "category_handle": [
                "orders-and-shipping-returns-and-warranty-returns-and-exchanges"
            ],
            "app_count": [2],
            "total_review_velocity_365d": [120],
            "saturation": [0.01667],
            "incumbent_strength_hhi_top3": [0.7],
            "median_rating": [4.05],
            "pricing_ceiling_p90": [340.0],
            "new_entrant_success_rate": [0.5],
        }
    )
    cluster = ComplaintCluster(
        summary=ClusterSummary(
            cluster_id=0,
            category_handle="orders-and-shipping-returns-and-warranty-returns-and-exchanges",
            size=42,
            representative_review_indices=[1, 2, 3],
            representative_app_handles=["loop", "rivals"],
            centroid=[0.1] * 4,
        ),
        label=ClusterLabel(
            complaint_theme="exchange logic breaks",
            severity="high",
            fixable_by_software=True,
            product_implication="ship deterministic exchange workflows",
        ),
        sample_quotes=["q1", "q2", "q3"],
    )
    deepdive = build_returns_deepdive(
        app_metrics,
        apps_info,
        cats,
        cat_metrics,
        {cats.iloc[0]["category_handle"]: [cluster]},
    )
    assert len(deepdive) == 2
    assert {"loop", "rivals"} == set(deepdive["app_handle"])
    # Joined columns are present
    for col in (
        "saturation",
        "incumbent_strength_hhi_top3",
        "pricing_ceiling_p90",
        "top_complaint_clusters",
    ):
        assert col in deepdive.columns
    assert "exchange logic breaks" in deepdive.iloc[0]["top_complaint_clusters"]

    # CSV writer round-trip
    path = write_returns_deepdive_csv(deepdive, export_dir=tmp_path)
    assert path.exists()
    roundtrip = pd.read_csv(path)
    assert len(roundtrip) == 2


def test_write_complaint_clusters_parquet_roundtrips(tmp_path: Path) -> None:
    cluster = ComplaintCluster(
        summary=ClusterSummary(
            cluster_id=1,
            category_handle="x",
            size=10,
            representative_review_indices=[0, 1],
            representative_app_handles=["a", "b"],
            centroid=[0.0, 0.0],
        ),
        label=ClusterLabel(
            complaint_theme="t",
            severity="low",
            fixable_by_software=False,
            product_implication="implication",
        ),
        sample_quotes=["q"],
    )
    path = write_complaint_clusters_parquet({"x": [cluster]}, export_dir=tmp_path)
    df = pd.read_parquet(path)
    assert len(df) == 1
    assert df.iloc[0]["complaint_theme"] == "t"
    assert df.iloc[0]["severity"] == "low"
    assert df.iloc[0]["fixable_by_software"] is False or df.iloc[0]["fixable_by_software"] == False  # noqa: E712


def test_build_returns_deepdive_empty_returns_empty_frame() -> None:
    empty = pd.DataFrame()
    out = build_returns_deepdive(empty, empty, empty, empty, {})
    assert out.empty
