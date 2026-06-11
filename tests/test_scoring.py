"""Opportunity scoring tests — synthetic frames + cluster lists."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from apps.analysis.complaint_mining import (
    ClusterLabel,
    ClusterSummary,
    ComplaintCluster,
)
from apps.analysis.exports import (
    build_newest_winners,
    build_vulnerable_incumbents,
    write_opportunity_ranking_csv,
)
from apps.analysis.scoring import (
    COMPONENT_KEYS,
    ScoringConfig,
    _minmax,
    component_complaint_density,
    component_demand_velocity,
    component_founder_moat_fit,
    component_incumbent_weakness,
    component_low_new_entrant_competition,
    component_pricing_ceiling,
    compute_opportunity_scores,
    evidence_for_category,
)


def _cluster(category: str, *, size: int, fixable: bool, theme: str = "x") -> ComplaintCluster:
    return ComplaintCluster(
        summary=ClusterSummary(
            cluster_id=0,
            category_handle=category,
            size=size,
            representative_review_indices=[],
            representative_app_handles=[],
            centroid=[0.0],
        ),
        label=ClusterLabel(
            complaint_theme=theme,
            severity="medium",
            fixable_by_software=fixable,
            product_implication="ship a thing",
        ),
        sample_quotes=[],
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def test_minmax_constant_input_returns_neutral_half() -> None:
    out = _minmax(pd.Series([5, 5, 5]))
    assert (out == 0.5).all()


def test_minmax_normalizes_endpoints() -> None:
    out = _minmax(pd.Series([0, 50, 100]))
    assert out.iloc[0] == 0.0
    assert out.iloc[-1] == 1.0
    assert out.iloc[1] == pytest.approx(0.5)


def test_minmax_handles_nans() -> None:
    out = _minmax(pd.Series([np.nan, 1, 2, np.nan]))
    # NaN inputs end up at 0.0 (treated as lower bound after clip+fillna)
    assert pd.notna(out.iloc[0])
    assert out.iloc[1] < out.iloc[2]


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

def test_scoring_config_defaults_sum_to_one() -> None:
    cfg = ScoringConfig.defaults()
    total = sum(cfg.weights[k] for k in COMPONENT_KEYS)
    assert total == pytest.approx(1.0, abs=1e-9)


def test_scoring_config_from_yaml_uses_repo_default() -> None:
    cfg = ScoringConfig.from_yaml(Path("scoring.yaml"))
    assert cfg.weights["category_demand_velocity"] == pytest.approx(0.25)
    # Returns categories should have a fit boost configured.
    assert cfg.founder_moat_for(
        "orders-and-shipping-returns-and-warranty-returns-and-exchanges"
    ) == 10.0


def test_founder_moat_default_for_unknown_category() -> None:
    cfg = ScoringConfig.defaults()
    assert cfg.founder_moat_for("unknown-category") == 5.0


def test_founder_moat_longest_pattern_wins() -> None:
    cfg = ScoringConfig(
        founder_moat_default=5.0,
        founder_moat_patterns={
            "returns": 7.0,
            "returns-and-exchanges": 10.0,
        },
    )
    assert (
        cfg.founder_moat_for(
            "orders-shipping-returns-and-exchanges"
        )
        == 10.0
    )


# ---------------------------------------------------------------------------
# components
# ---------------------------------------------------------------------------

def _cat_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "category_handle": ["a", "b", "c"],
            "app_count": [5, 10, 2],
            "total_review_velocity_365d": [100.0, 500.0, 50.0],
            "saturation": [0.05, 0.02, 0.04],
            "incumbent_strength_hhi_top3": [0.5, 0.7, 0.3],
            "median_rating": [4.5, 2.0, 3.5],
            "new_entrant_success_rate": [0.1, 0.8, 0.5],
            "pricing_ceiling_p90": [50.0, 300.0, 150.0],
        }
    )


def test_component_demand_velocity_minmax() -> None:
    df = _cat_frame()
    s = component_demand_velocity(df)
    assert s.iloc[0] == pytest.approx((100 - 50) / (500 - 50))
    assert s.iloc[1] == 1.0
    assert s.iloc[2] == 0.0


def test_component_incumbent_weakness_inverts_rating() -> None:
    df = _cat_frame()
    s = component_incumbent_weakness(df)
    # rating 5.0 → 0.0 weakness; rating 2.0 → 0.6 weakness
    assert s.iloc[0] == pytest.approx(0.1)
    assert s.iloc[1] == pytest.approx(0.6)
    assert s.iloc[2] == pytest.approx(0.3)


def test_component_complaint_density_scales_with_fixable_share() -> None:
    df = _cat_frame()
    clusters = {
        "a": [_cluster("a", size=20, fixable=True) for _ in range(8)],
        "b": [_cluster("b", size=20, fixable=True) for _ in range(2)]
              + [_cluster("b", size=10, fixable=False) for _ in range(2)],
        "c": [],  # no clusters → 0
    }
    s = component_complaint_density(df, clusters)
    # 'a': 8/8 fixable, damping sqrt(8)/sqrt(10) ~ 0.894 → ~0.894
    assert s.iloc[0] == pytest.approx(np.sqrt(8) / np.sqrt(10), abs=1e-3)
    # 'b': 2/4 fixable, damping sqrt(4)/sqrt(10) ~ 0.632 → 0.5 * 0.632 ~ 0.316
    assert s.iloc[1] == pytest.approx(0.5 * np.sqrt(4) / np.sqrt(10), abs=1e-3)
    assert s.iloc[2] == 0.0


def test_component_pricing_ceiling_minmax() -> None:
    df = _cat_frame()
    s = component_pricing_ceiling(df)
    assert s.iloc[1] == 1.0  # 300 is max
    assert s.iloc[0] == 0.0  # 50 is min


def test_component_low_new_entrant_competition_passthrough() -> None:
    df = _cat_frame()
    s = component_low_new_entrant_competition(df)
    assert list(s.values) == [0.1, 0.8, 0.5]


def test_component_founder_moat_fit_uses_config() -> None:
    df = _cat_frame()
    cfg = ScoringConfig(
        founder_moat_default=5.0,
        founder_moat_patterns={"b": 10.0},
    )
    s = component_founder_moat_fit(df, cfg)
    assert s.iloc[0] == 0.5
    assert s.iloc[1] == 1.0
    assert s.iloc[2] == 0.5


# ---------------------------------------------------------------------------
# composite
# ---------------------------------------------------------------------------

def test_compute_opportunity_scores_returns_explainable_rows() -> None:
    df = _cat_frame()
    clusters = {
        "a": [_cluster("a", size=10, fixable=True)],
        "b": [_cluster("b", size=10, fixable=True), _cluster("b", size=10, fixable=True)],
        "c": [],
    }
    cfg = ScoringConfig.defaults()
    scored = compute_opportunity_scores(df, clusters, config=cfg)
    assert len(scored) == 3
    # Every component score column exists
    for k in COMPONENT_KEYS:
        assert f"score_{k}" in scored.columns
    assert "composite_score" in scored.columns
    assert "rank_position" in scored.columns
    # Ranks are 1..n unique
    assert sorted(scored["rank_position"].tolist()) == [1, 2, 3]
    # Composite scores are in [0, 1]
    assert scored["composite_score"].between(0.0, 1.0).all()


def test_compute_opportunity_scores_honors_exclude() -> None:
    df = _cat_frame()
    cfg = ScoringConfig(
        weights=ScoringConfig.defaults().weights, exclude=["b"]
    )
    scored = compute_opportunity_scores(df, {}, config=cfg)
    assert "b" not in scored["category_handle"].values
    assert len(scored) == 2


def test_compute_opportunity_scores_honors_pin() -> None:
    df = _cat_frame()
    cfg = ScoringConfig(weights=ScoringConfig.defaults().weights, pin=["c", "a"])
    scored = compute_opportunity_scores(df, {}, config=cfg)
    # 'c' and 'a' should rank 1 and 2 regardless of composite.
    assert scored.iloc[0]["category_handle"] == "c"
    assert scored.iloc[1]["category_handle"] == "a"


def test_compute_opportunity_scores_empty_input_returns_empty() -> None:
    out = compute_opportunity_scores(pd.DataFrame(), {})
    assert out.empty


def test_evidence_for_category_payload_shape() -> None:
    row = pd.Series(
        {
            "category_handle": "a",
            "app_count": 5,
            "total_review_velocity_365d": 100.0,
            "saturation": 0.05,
            "incumbent_strength_hhi_top3": 0.5,
            "median_rating": 4.0,
            "new_entrant_success_rate": 0.2,
            "pricing_ceiling_p90": 200.0,
        }
    )
    clusters = [_cluster("a", size=20, fixable=True, theme="refunds")]
    out = evidence_for_category(row, clusters)
    assert "metrics" in out and "top_complaints" in out
    assert out["top_complaints"][0]["theme"] == "refunds"
    assert out["metrics"]["app_count"] == 5


# ---------------------------------------------------------------------------
# newest_winners + vulnerable_incumbents
# ---------------------------------------------------------------------------

def test_build_newest_winners_filters_by_age_and_velocity() -> None:
    asof = date(2026, 6, 1)
    app_metrics = pd.DataFrame(
        {
            "app_handle": ["young_winner", "young_loser", "old_winner"],
            "review_count_365d": [500, 5, 1000],
        }
    )
    apps_info = pd.DataFrame(
        {
            "app_handle": ["young_winner", "young_loser", "old_winner"],
            "name": ["YW", "YL", "OW"],
            "launched_date": [
                date(2025, 6, 1),  # ~12mo old → within 18mo window
                date(2025, 6, 1),
                date(2020, 1, 1),  # too old
            ],
        }
    )
    out = build_newest_winners(app_metrics, apps_info, asof=asof, top_percentile=0.5)
    handles = set(out["app_handle"])
    assert "old_winner" not in handles
    assert "young_winner" in handles


def test_build_vulnerable_incumbents_filters_by_signals() -> None:
    app_metrics = pd.DataFrame(
        {
            "app_handle": ["bigslow", "bigfast", "smallslow", "smallfast"],
            "review_count_total": [1000, 1000, 50, 50],
            "rating_trend_90d": [-0.5, 0.1, -0.5, -0.5],
            "developer_reply_rate_365d": [0.10, 0.95, 0.10, 0.10],
        }
    )
    apps_info = pd.DataFrame(
        {
            "app_handle": ["bigslow", "bigfast", "smallslow", "smallfast"],
            "name": ["a", "b", "c", "d"],
            "developer_name": ["x", "y", "z", "w"],
            "avg_rating": [4.0, 4.5, 3.0, 3.5],
            "review_count_total": [1000, 1000, 50, 50],
        }
    )
    out = build_vulnerable_incumbents(
        app_metrics, apps_info,
        min_review_count_percentile=0.5,
        rating_trend_max=0.0,
        reply_rate_max_percentile=0.5,
    )
    handles = set(out["app_handle"])
    assert "bigslow" in handles
    # bigfast has positive trend and high reply rate — excluded
    assert "bigfast" not in handles


def test_write_opportunity_ranking_csv_roundtrips(tmp_path: Path) -> None:
    df = _cat_frame()
    scored = compute_opportunity_scores(df, {}, config=ScoringConfig.defaults())
    path = write_opportunity_ranking_csv(scored, export_dir=tmp_path)
    assert path.exists()
    roundtrip = pd.read_csv(path)
    assert "rank_position" in roundtrip.columns
    assert "composite_score" in roundtrip.columns
    for k in COMPONENT_KEYS:
        assert f"score_{k}" in roundtrip.columns
