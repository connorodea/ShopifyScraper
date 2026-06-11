"""Opportunity scoring: weighted composite over six explainable components.

Per spec, every score must be explainable — we always emit each component
alongside the composite so the user can sanity-check why a category ranks
high or low.

Components (each pre-normalized to [0, 1]):
  category_demand_velocity         minmax(total_review_velocity_365d)
  incumbent_weakness               (1 - median_rating/5) blended with
                                   declining trend + slow reply rate (when
                                   the app-level signal is available)
  complaint_density_fixable_by_software
                                   share of clusters in the category that
                                   the labeller marked fixable_by_software,
                                   scaled by cluster count (sqrt damping
                                   so a category with 1 fixable cluster
                                   doesn't score 1.0)
  pricing_ceiling                  minmax(pricing_ceiling_p90)
  low_new_entrant_competition      new_entrant_success_rate (1.0 = new
                                   entrants regularly break in)
  founder_moat_fit                 per-category 0-10 from scoring.yaml,
                                   scaled to [0, 1]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from apps.analysis.complaint_mining import ComplaintCluster
from apps.logging_setup import get_logger

logger = get_logger(__name__)

DEFAULT_CONFIG_PATH = Path("scoring.yaml")

COMPONENT_KEYS = (
    "category_demand_velocity",
    "incumbent_weakness",
    "complaint_density_fixable_by_software",
    "pricing_ceiling",
    "low_new_entrant_competition",
    "founder_moat_fit",
)


@dataclass(slots=True)
class ScoringConfig:
    weights: dict[str, float] = field(default_factory=dict)
    founder_moat_default: float = 5.0
    founder_moat_patterns: dict[str, float] = field(default_factory=dict)
    pin: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> ScoringConfig:
        path = path or DEFAULT_CONFIG_PATH
        if not path.exists():
            logger.warning("scoring_yaml_missing", path=str(path), using="defaults")
            return cls.defaults()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        moat = data.get("founder_moat_fit") or {}
        return cls(
            weights=dict(data.get("weights") or {}),
            founder_moat_default=float(moat.get("default", 5.0)),
            founder_moat_patterns=dict(moat.get("patterns") or {}),
            pin=list(data.get("pin") or []),
            exclude=list(data.get("exclude") or []),
        )

    @classmethod
    def defaults(cls) -> ScoringConfig:
        return cls(
            weights={
                "category_demand_velocity": 0.25,
                "incumbent_weakness": 0.25,
                "complaint_density_fixable_by_software": 0.20,
                "pricing_ceiling": 0.15,
                "low_new_entrant_competition": 0.10,
                "founder_moat_fit": 0.05,
            },
            founder_moat_default=5.0,
            founder_moat_patterns={},
            pin=[],
            exclude=[],
        )

    def founder_moat_for(self, category_handle: str) -> float:
        """Find the most-specific matching pattern (longest pattern wins)."""
        best_score = self.founder_moat_default
        best_len = -1
        for pattern, value in self.founder_moat_patterns.items():
            if pattern in category_handle and len(pattern) > best_len:
                best_score = float(value)
                best_len = len(pattern)
        return best_score


# ---------------------------------------------------------------------------
# Component computations
# ---------------------------------------------------------------------------

def _minmax(series: pd.Series) -> pd.Series:
    """Min-max scale to [0, 1]. NaN-tolerant; constant series → 0.5 (neutral)."""
    values = series.astype(float)
    finite = values[np.isfinite(values)]
    if finite.empty:
        return pd.Series([np.nan] * len(values), index=values.index)
    lo, hi = float(finite.min()), float(finite.max())
    if hi - lo < 1e-9:
        return pd.Series([0.5] * len(values), index=values.index)
    scaled = (values - lo) / (hi - lo)
    return scaled.clip(0.0, 1.0).fillna(0.0)


def component_demand_velocity(category_metrics: pd.DataFrame) -> pd.Series:
    return _minmax(category_metrics["total_review_velocity_365d"])


def component_incumbent_weakness(category_metrics: pd.DataFrame) -> pd.Series:
    """Lower median rating + (later) slower replies = weaker incumbents.

    For step 5 we use median_rating only since the app-level reply signal
    isn't aggregated to the category level yet. Acceptable: this is the
    dominant signal anyway.
    """
    rating = category_metrics["median_rating"].astype(float)
    # Lower rating → higher weakness. 5.0 → 0.0, 0.0 → 1.0.
    weakness_from_rating = ((5.0 - rating) / 5.0).clip(0.0, 1.0).fillna(0.5)
    return weakness_from_rating


def component_complaint_density(
    category_metrics: pd.DataFrame,
    complaint_clusters_by_category: dict[str, list[ComplaintCluster]],
) -> pd.Series:
    """Share of labelled clusters marked fixable_by_software, damped by sqrt
    of the cluster count so a category with one fixable cluster doesn't
    score 1.0.
    """
    scores: list[float] = []
    for handle in category_metrics["category_handle"]:
        clusters = complaint_clusters_by_category.get(handle) or []
        labelled = [c for c in clusters if c.label is not None]
        if not labelled:
            scores.append(0.0)
            continue
        fixable = sum(1 for c in labelled if c.label.fixable_by_software)
        share = fixable / len(labelled)
        # Dampen by sqrt of count — 1 cluster → factor ~1/1=1 still gets weighted,
        # but anything above 4 dominates.
        damping = min(1.0, np.sqrt(len(labelled)) / np.sqrt(10))
        scores.append(float(share * damping))
    return pd.Series(scores, index=category_metrics.index)


def component_pricing_ceiling(category_metrics: pd.DataFrame) -> pd.Series:
    return _minmax(category_metrics["pricing_ceiling_p90"])


def component_low_new_entrant_competition(category_metrics: pd.DataFrame) -> pd.Series:
    """Higher new-entrant success rate → easier for us to break in."""
    return (
        category_metrics["new_entrant_success_rate"].astype(float).fillna(0.0).clip(0.0, 1.0)
    )


def component_founder_moat_fit(
    category_metrics: pd.DataFrame, config: ScoringConfig
) -> pd.Series:
    values = [config.founder_moat_for(h) / 10.0 for h in category_metrics["category_handle"]]
    return pd.Series(values, index=category_metrics.index).clip(0.0, 1.0)


# ---------------------------------------------------------------------------
# Composite
# ---------------------------------------------------------------------------

def compute_opportunity_scores(
    category_metrics: pd.DataFrame,
    complaint_clusters_by_category: dict[str, list[ComplaintCluster]],
    *,
    config: ScoringConfig | None = None,
) -> pd.DataFrame:
    """Score every category. Returns one row per category with each component
    score broken out + the final composite + the rank position.
    """
    config = config or ScoringConfig.defaults()
    if category_metrics.empty:
        return pd.DataFrame()

    df = category_metrics.copy()
    if config.exclude:
        df = df[~df["category_handle"].isin(set(config.exclude))].copy()
    if df.empty:
        return df

    components: dict[str, pd.Series] = {
        "category_demand_velocity": component_demand_velocity(df).reset_index(drop=True),
        "incumbent_weakness": component_incumbent_weakness(df).reset_index(drop=True),
        "complaint_density_fixable_by_software": component_complaint_density(
            df.reset_index(drop=True), complaint_clusters_by_category
        ),
        "pricing_ceiling": component_pricing_ceiling(df).reset_index(drop=True),
        "low_new_entrant_competition": component_low_new_entrant_competition(df).reset_index(drop=True),
        "founder_moat_fit": component_founder_moat_fit(df, config).reset_index(drop=True),
    }
    df = df.reset_index(drop=True)
    for k, v in components.items():
        df[f"score_{k}"] = v.values

    weights = config.weights or ScoringConfig.defaults().weights
    composite = pd.Series([0.0] * len(df))
    for key in COMPONENT_KEYS:
        composite += df[f"score_{key}"].astype(float) * float(weights.get(key, 0.0))
    df["composite_score"] = composite.round(4)

    df = df.sort_values("composite_score", ascending=False).reset_index(drop=True)

    # Honor explicit pin order: pinned categories get the top N slots in the
    # listed order, others fill in below by composite score.
    if config.pin:
        pinned_present = [h for h in config.pin if h in set(df["category_handle"])]
        if pinned_present:
            pinned_df = df.set_index("category_handle").loc[pinned_present].reset_index()
            rest_df = df[~df["category_handle"].isin(set(pinned_present))]
            df = pd.concat([pinned_df, rest_df], ignore_index=True)

    df["rank_position"] = range(1, len(df) + 1)
    return df


def evidence_for_category(
    category_metrics_row: pd.Series,
    complaint_clusters: list[ComplaintCluster],
) -> dict[str, Any]:
    """Compact JSON payload of evidence used in scoring, to land in
    opportunity_scores.evidence (JSONB).
    """
    return {
        "metrics": {
            k: (
                float(category_metrics_row[k])
                if k in category_metrics_row.index and pd.notna(category_metrics_row[k])
                else None
            )
            for k in (
                "app_count",
                "total_review_velocity_365d",
                "saturation",
                "incumbent_strength_hhi_top3",
                "median_rating",
                "new_entrant_success_rate",
                "pricing_ceiling_p90",
            )
        },
        "top_complaints": [
            {
                "theme": c.label.complaint_theme if c.label else None,
                "severity": c.label.severity if c.label else None,
                "fixable_by_software": c.label.fixable_by_software if c.label else None,
                "size": c.summary.size,
            }
            for c in sorted(
                (c for c in complaint_clusters if c.label is not None),
                key=lambda c: c.summary.size,
                reverse=True,
            )[:5]
        ],
    }
