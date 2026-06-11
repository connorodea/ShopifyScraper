"""Per-opportunity evidence pack: everything the LLM needs to draft a PRD.

Pure-pandas — inputs are DataFrames + dicts so this is unit-testable without
a DB.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from apps.analysis.complaint_mining import ComplaintCluster
from apps.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass(slots=True)
class IncumbentProfile:
    app_handle: str
    name: str | None
    developer_name: str | None
    avg_rating: float | None
    review_count_total: int | None
    review_count_365d: int | None
    rating_trend_90d: float | None
    developer_reply_rate_365d: float | None
    negative_share_365d: float | None
    pricing_plans: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "app_handle": self.app_handle,
            "name": self.name,
            "developer_name": self.developer_name,
            "avg_rating": self.avg_rating,
            "review_count_total": self.review_count_total,
            "review_count_365d": self.review_count_365d,
            "rating_trend_90d": self.rating_trend_90d,
            "developer_reply_rate_365d": self.developer_reply_rate_365d,
            "negative_share_365d": self.negative_share_365d,
            "pricing_plans": self.pricing_plans,
        }


@dataclass(slots=True)
class ComplaintClusterEvidence:
    cluster_id: int
    size: int
    complaint_theme: str | None
    severity: str | None
    fixable_by_software: bool | None
    product_implication: str | None
    representative_app_handles: list[str]
    sample_quotes: list[str]

    def as_dict(self) -> dict:
        return self.__dict__


@dataclass(slots=True)
class EvidencePack:
    category_handle: str
    rank: int
    is_returns_disposition_slot: bool

    category_metrics: dict[str, Any]
    incumbents: list[IncumbentProfile]
    complaint_clusters: list[ComplaintClusterEvidence]
    verbatim_negative_reviews: list[dict[str, Any]]  # rating + body + merchant
    newest_winners: list[dict[str, Any]]
    component_scores: dict[str, float]

    def quote_count(self) -> int:
        """Total verbatim review quotes the LLM can cite."""
        c = sum(len(cl.sample_quotes) for cl in self.complaint_clusters)
        return c + len(self.verbatim_negative_reviews)

    def as_dict(self) -> dict:
        return {
            "category_handle": self.category_handle,
            "rank": self.rank,
            "is_returns_disposition_slot": self.is_returns_disposition_slot,
            "category_metrics": self.category_metrics,
            "incumbents": [i.as_dict() for i in self.incumbents],
            "complaint_clusters": [c.as_dict() for c in self.complaint_clusters],
            "verbatim_negative_reviews": self.verbatim_negative_reviews,
            "newest_winners": self.newest_winners,
            "component_scores": self.component_scores,
        }


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def _top_incumbents(
    category_apps: pd.DataFrame,
    app_metrics: pd.DataFrame,
    apps_info: pd.DataFrame,
    pricing: pd.DataFrame,
    *,
    n: int = 3,
) -> list[IncumbentProfile]:
    if category_apps.empty:
        return []
    enriched = (
        category_apps[["app_handle"]]
        .drop_duplicates()
        .merge(app_metrics, on="app_handle", how="left")
        .merge(
            apps_info[
                ["app_handle", "name", "developer_name", "avg_rating", "review_count_total"]
            ],
            on="app_handle", how="left", suffixes=("", "_apps"),
        )
    )
    if "review_count_total_apps" in enriched.columns:
        enriched["review_count_total"] = enriched["review_count_total"].fillna(
            enriched["review_count_total_apps"]
        )
        enriched = enriched.drop(columns=["review_count_total_apps"])

    top = enriched.sort_values(
        "review_count_365d", ascending=False, na_position="last"
    ).head(n)

    out: list[IncumbentProfile] = []
    for _, row in top.iterrows():
        handle = row["app_handle"]
        plans = (
            pricing[pricing["app_handle"] == handle][
                ["name", "price_monthly", "is_free_plan", "plan_order"]
            ].to_dict(orient="records")
            if not pricing.empty
            else []
        )
        out.append(
            IncumbentProfile(
                app_handle=handle,
                name=row.get("name"),
                developer_name=row.get("developer_name"),
                avg_rating=_to_float(row.get("avg_rating")),
                review_count_total=_to_int(row.get("review_count_total")),
                review_count_365d=_to_int(row.get("review_count_365d")),
                rating_trend_90d=_to_float(row.get("rating_trend_90d")),
                developer_reply_rate_365d=_to_float(row.get("developer_reply_rate_365d")),
                negative_share_365d=_to_float(row.get("negative_share_365d")),
                pricing_plans=plans,
            )
        )
    return out


def _top_clusters(
    clusters: list[ComplaintCluster], *, n: int = 10
) -> list[ComplaintClusterEvidence]:
    ranked = sorted(clusters, key=lambda c: c.summary.size, reverse=True)[:n]
    return [
        ComplaintClusterEvidence(
            cluster_id=c.summary.cluster_id,
            size=c.summary.size,
            complaint_theme=c.label.complaint_theme if c.label else None,
            severity=c.label.severity if c.label else None,
            fixable_by_software=c.label.fixable_by_software if c.label else None,
            product_implication=c.label.product_implication if c.label else None,
            representative_app_handles=c.summary.representative_app_handles,
            sample_quotes=c.sample_quotes,
        )
        for c in ranked
    ]


def _verbatim_negatives(
    reviews: pd.DataFrame,
    category_apps: pd.DataFrame,
    *,
    n: int = 30,
    max_per_app: int = 3,
) -> list[dict[str, Any]]:
    """Pull up to N 1-2 star reviews from incumbents in the category, capped per app
    so a single noisy app doesn't dominate the evidence.
    """
    if reviews.empty or category_apps.empty:
        return []
    handles = set(category_apps["app_handle"].unique())
    neg = reviews[
        reviews["app_handle"].isin(handles) & reviews["rating"].between(1, 2)
    ].copy()
    if neg.empty:
        return []

    neg["review_date"] = pd.to_datetime(neg["review_date"], errors="coerce")
    neg = neg.sort_values("review_date", ascending=False)

    selected: list[dict[str, Any]] = []
    per_app_counts: dict[str, int] = {}
    for _, row in neg.iterrows():
        handle = row["app_handle"]
        if per_app_counts.get(handle, 0) >= max_per_app:
            continue
        body = (row.get("body_text") or "").strip()
        if not body:
            continue
        selected.append(
            {
                "app_handle": handle,
                "rating": int(row["rating"]),
                "review_date": (
                    row["review_date"].date().isoformat()
                    if pd.notna(row["review_date"]) else None
                ),
                "body_text": body,
                "merchant_country": row.get("merchant_country"),
            }
        )
        per_app_counts[handle] = per_app_counts.get(handle, 0) + 1
        if len(selected) >= n:
            break
    return selected


def _newest_winners_in_category(
    newest_winners: pd.DataFrame, category_apps: pd.DataFrame, *, n: int = 10
) -> list[dict[str, Any]]:
    if newest_winners.empty or category_apps.empty:
        return []
    handles = set(category_apps["app_handle"].unique())
    sliced = newest_winners[newest_winners["app_handle"].isin(handles)].head(n)
    if sliced.empty:
        return []
    cols = [
        c for c in (
            "app_handle", "name", "developer_name", "launched_date",
            "review_count_365d", "avg_rating_lifetime",
        ) if c in sliced.columns
    ]
    return sliced[cols].to_dict(orient="records")


def assemble_evidence_pack(
    *,
    rank: int,
    category_handle: str,
    is_returns_slot: bool,
    category_metrics_row: pd.Series,
    component_scores: dict[str, float],
    categories: pd.DataFrame,
    app_metrics: pd.DataFrame,
    apps_info: pd.DataFrame,
    pricing: pd.DataFrame,
    reviews: pd.DataFrame,
    complaint_clusters: list[ComplaintCluster],
    newest_winners: pd.DataFrame,
) -> EvidencePack:
    """Build the full evidence pack for one opportunity.

    All inputs are DataFrames; the only DB-touching layer is the CLI that
    composes them.
    """
    cat_apps = categories[categories["category_handle"] == category_handle]
    incumbents = _top_incumbents(cat_apps, app_metrics, apps_info, pricing, n=3)
    clusters_evidence = _top_clusters(complaint_clusters, n=10)
    quotes = _verbatim_negatives(reviews, cat_apps, n=30)
    winners = _newest_winners_in_category(newest_winners, cat_apps, n=10)

    cat_metrics = {}
    for k in (
        "app_count",
        "total_review_velocity_365d",
        "saturation",
        "incumbent_strength_hhi_top3",
        "median_rating",
        "new_entrant_success_rate",
        "pricing_ceiling_p90",
    ):
        if k in category_metrics_row.index:
            cat_metrics[k] = _to_float(category_metrics_row[k])

    return EvidencePack(
        category_handle=category_handle,
        rank=rank,
        is_returns_disposition_slot=is_returns_slot,
        category_metrics=cat_metrics,
        incumbents=incumbents,
        complaint_clusters=clusters_evidence,
        verbatim_negative_reviews=quotes,
        newest_winners=winners,
        component_scores=component_scores,
    )


def _to_float(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
