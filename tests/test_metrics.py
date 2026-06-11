"""Pure-pandas tests for the analysis layer."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from apps.analysis.category_metrics import _hhi_top_n, compute_category_metrics
from apps.analysis.metrics import (
    compute_app_metrics,
    estimate_mrr_proxy,
    pricing_position,
)

ASOF = date(2026, 6, 1)


def _make_reviews(rows: list[tuple]) -> pd.DataFrame:
    """rows = [(app_handle, rating, review_date, reply_date?)]"""
    return pd.DataFrame(
        rows,
        columns=["app_handle", "rating", "review_date", "developer_reply_date"],
    )


def test_compute_app_metrics_empty_input_returns_empty_frame() -> None:
    out = compute_app_metrics(pd.DataFrame(), asof=ASOF)
    assert out.empty
    assert "review_count_total" in out.columns


def test_compute_app_metrics_basic_windows() -> None:
    rows = [
        # Within 30d: 2
        ("foo", 5, ASOF - timedelta(days=5), None),
        ("foo", 4, ASOF - timedelta(days=15), None),
        # Within 90d (not 30d): 1
        ("foo", 5, ASOF - timedelta(days=60), None),
        # Within 365d (not 90d): 2 — one negative
        ("foo", 2, ASOF - timedelta(days=200), None),
        ("foo", 1, ASOF - timedelta(days=300), None),
        # Older than 365d
        ("foo", 5, ASOF - timedelta(days=400), None),
    ]
    out = compute_app_metrics(_make_reviews(rows), asof=ASOF)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["app_handle"] == "foo"
    assert row["review_count_total"] == 6
    assert row["review_count_30d"] == 2
    assert row["review_count_90d"] == 3
    assert row["review_count_365d"] == 5
    # Negative share over trailing 365d = 2/5
    assert row["negative_share_365d"] == pytest.approx(0.4)


def test_compute_app_metrics_rating_trend_sign() -> None:
    """Falling rating: avg_90d < avg_lifetime → rating_trend_90d negative."""
    rows = [
        ("foo", 5, ASOF - timedelta(days=300), None),
        ("foo", 5, ASOF - timedelta(days=280), None),
        ("foo", 5, ASOF - timedelta(days=250), None),
        ("foo", 1, ASOF - timedelta(days=10), None),
        ("foo", 2, ASOF - timedelta(days=5), None),
    ]
    out = compute_app_metrics(_make_reviews(rows), asof=ASOF)
    row = out.iloc[0]
    assert row["avg_rating_lifetime"] > row["avg_rating_90d"]
    assert row["rating_trend_90d"] < 0


def test_compute_app_metrics_developer_reply_latency() -> None:
    rows = [
        # 3 reviews, 2 replied — latencies 2d and 10d → median 6
        ("foo", 1, ASOF - timedelta(days=20), ASOF - timedelta(days=18)),
        ("foo", 2, ASOF - timedelta(days=50), ASOF - timedelta(days=40)),
        ("foo", 3, ASOF - timedelta(days=80), None),
    ]
    out = compute_app_metrics(_make_reviews(rows), asof=ASOF)
    row = out.iloc[0]
    assert row["developer_reply_rate_365d"] == pytest.approx(2 / 3, abs=1e-3)
    assert row["developer_reply_median_latency_days"] == pytest.approx(6.0)


def test_compute_app_metrics_multiple_apps_isolated() -> None:
    rows = [
        ("foo", 5, ASOF - timedelta(days=5), None),
        ("foo", 4, ASOF - timedelta(days=10), None),
        ("bar", 1, ASOF - timedelta(days=5), None),
    ]
    out = compute_app_metrics(_make_reviews(rows), asof=ASOF).set_index("app_handle")
    assert out.loc["foo"]["review_count_total"] == 2
    assert out.loc["bar"]["review_count_total"] == 1
    assert out.loc["bar"]["avg_rating_lifetime"] == 1.0


# ---------------------------------------------------------------------------
# MRR proxy
# ---------------------------------------------------------------------------

def test_estimate_mrr_proxy_uses_paid_plans_only() -> None:
    metrics = pd.DataFrame(
        {"app_handle": ["foo"], "review_count_30d": [10]}
    )
    pricing = pd.DataFrame(
        {
            "app_handle": ["foo", "foo", "foo"],
            "price_monthly": [None, 100, 200],  # one free, two paid; median = 150
            "is_free_plan": [True, False, False],
        }
    )
    out = estimate_mrr_proxy(metrics, pricing, install_to_review_ratio=30)
    # 10 reviews × 30 ratio × 150 blended × 0.05 adoption = 2,250
    assert out.iloc[0]["estimated_mrr_proxy"] == pytest.approx(2250.0)


def test_estimate_mrr_proxy_nan_when_no_paid_plans() -> None:
    metrics = pd.DataFrame({"app_handle": ["foo"], "review_count_30d": [10]})
    pricing = pd.DataFrame(
        {"app_handle": ["foo"], "price_monthly": [None], "is_free_plan": [True]}
    )
    out = estimate_mrr_proxy(metrics, pricing)
    assert pd.isna(out.iloc[0]["estimated_mrr_proxy"])


# ---------------------------------------------------------------------------
# Pricing position
# ---------------------------------------------------------------------------

def test_pricing_position_cheaper_than_median() -> None:
    metrics = pd.DataFrame({"app_handle": ["foo", "bar", "baz"]})
    pricing = pd.DataFrame(
        {
            "app_handle": ["foo", "bar", "baz"],
            "price_monthly": [50, 150, 250],
            "is_free_plan": [False, False, False],
        }
    )
    categories = pd.DataFrame(
        {"app_handle": ["foo", "bar", "baz"], "category_handle": ["x", "x", "x"]}
    )
    out = pricing_position(metrics, pricing, categories).set_index("app_handle")
    # category median = 150 → foo's ratio = 50/150 ≈ 0.333
    assert out.loc["foo"]["pricing_position"] == pytest.approx(1 / 3, abs=1e-3)
    assert out.loc["bar"]["pricing_position"] == pytest.approx(1.0)
    assert out.loc["baz"]["pricing_position"] == pytest.approx(250 / 150, abs=1e-3)


# ---------------------------------------------------------------------------
# Category metrics
# ---------------------------------------------------------------------------

def test_hhi_top_n_single_dominant_app() -> None:
    """One app owns 90% of velocity → very high HHI."""
    v = pd.Series([90, 5, 5])
    assert _hhi_top_n(v, n=3) == pytest.approx(0.9**2 + 0.05**2 + 0.05**2)


def test_hhi_top_n_evenly_split() -> None:
    v = pd.Series([33, 33, 34])  # roughly equal three-way split
    hhi = _hhi_top_n(v, n=3)
    # Each share ≈ 0.333, sum of squares ≈ 0.333
    assert hhi == pytest.approx(0.3334, abs=0.01)


def test_hhi_top_n_empty_returns_nan() -> None:
    v = pd.Series([], dtype=float)
    assert np.isnan(_hhi_top_n(v))


def test_compute_category_metrics_smoke() -> None:
    app_metrics = pd.DataFrame(
        {
            "app_handle": ["a", "b", "c"],
            "review_count_365d": [100, 50, 10],
            "avg_rating_lifetime": [4.5, 3.0, 2.5],
        }
    )
    pricing = pd.DataFrame(
        {
            "app_handle": ["a", "a", "b", "c"],
            "price_monthly": [None, 100, 50, 200],
            "is_free_plan": [True, False, False, False],
        }
    )
    categories = pd.DataFrame(
        {
            "app_handle": ["a", "b", "c"],
            "category_handle": ["x", "x", "x"],
        }
    )
    apps_info = pd.DataFrame(
        {
            "app_handle": ["a", "b", "c"],
            "launched_date": [
                date(2020, 1, 1),
                date(2025, 6, 1),  # within new-entrant window
                date(2024, 1, 1),
            ],
            "review_count_total": [200, 60, 20],
        }
    )
    out = compute_category_metrics(
        app_metrics, pricing, categories, apps_info, asof=ASOF
    )
    assert len(out) == 1
    row = out.iloc[0]
    assert row["category_handle"] == "x"
    assert row["app_count"] == 3
    assert row["total_review_velocity_365d"] == 160
    # HHI: shares = [100/160, 50/160, 10/160]
    expected_hhi = (100 / 160) ** 2 + (50 / 160) ** 2 + (10 / 160) ** 2
    assert row["incumbent_strength_hhi_top3"] == pytest.approx(expected_hhi, abs=1e-3)
    assert row["median_rating"] == 3.0
    # b launched in window, has 60 reviews ≥50 → 1/1 = 1.0
    assert row["new_entrant_success_rate"] == pytest.approx(1.0)
    # pricing ceiling = p90 of [100, 50, 200]
    assert row["pricing_ceiling_p90"] > 100
