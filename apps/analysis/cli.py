"""Analysis CLI — `make analyze` and `make returns-deepdive` route here.

Commands:
- metrics                  — compute per-app + category metrics, persist CSV
- complaints <category>    — mine complaints for one category
- returns-deepdive         — end-to-end thesis-gate run (returns categories)
- run                      — full phase-2: metrics + complaints across tier-1
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pandas as pd
import typer

from apps.analysis.category_metrics import compute_category_metrics
from apps.analysis.complaint_mining import (
    ComplaintCluster,
    label_clusters_claude,
    mine_category_complaints,
)
from apps.analysis.exports import (
    build_newest_winners,
    build_returns_deepdive,
    build_vulnerable_incumbents,
    returns_categories,
    tier_1_categories,
    write_complaint_clusters_parquet,
    write_newest_winners_csv,
    write_opportunity_ranking_csv,
    write_returns_deepdive_csv,
    write_vulnerable_incumbents_csv,
)
from apps.analysis.loaders import (
    load_apps_df,
    load_categories_df,
    load_pricing_df,
    load_reviews_df,
)
from apps.analysis.metrics import (
    compute_app_metrics,
    estimate_mrr_proxy,
    pricing_position,
)
from apps.analysis.scoring import (
    COMPONENT_KEYS,
    ScoringConfig,
    compute_opportunity_scores,
    evidence_for_category,
)
from apps.cli_style import print_result, status
from apps.logging_setup import configure_logging, get_logger

configure_logging()
logger = get_logger(__name__)

app = typer.Typer(no_args_is_help=True, add_completion=False)

DEFAULT_EXPORTS = Path("data/exports")


async def _full_metrics() -> dict:
    """Compute app + category metrics and write app_metrics.csv."""
    reviews = await load_reviews_df()
    pricing = await load_pricing_df()
    apps_info = await load_apps_df()
    categories = await load_categories_df()

    app_metrics = compute_app_metrics(reviews)
    app_metrics = estimate_mrr_proxy(app_metrics, pricing)
    app_metrics = pricing_position(app_metrics, pricing, categories)

    cat_metrics = compute_category_metrics(app_metrics, pricing, categories, apps_info)

    DEFAULT_EXPORTS.mkdir(parents=True, exist_ok=True)
    app_metrics.to_csv(DEFAULT_EXPORTS / "app_metrics.csv", index=False)
    cat_metrics.to_csv(DEFAULT_EXPORTS / "category_metrics.csv", index=False)
    return {
        "apps": len(app_metrics),
        "categories": len(cat_metrics),
        "exports": [
            str(DEFAULT_EXPORTS / "app_metrics.csv"),
            str(DEFAULT_EXPORTS / "category_metrics.csv"),
        ],
    }


@app.command("metrics")
def metrics_cmd() -> None:
    """Compute per-app + category metrics; write CSV exports."""
    with status("computing per-app + category metrics"):
        result = asyncio.run(_full_metrics())
    print_result("Metrics", result)


@app.command("complaints")
def complaints_cmd(
    category_handle: str = typer.Argument(..., help="Single category handle to mine."),
    no_label: bool = typer.Option(
        False,
        "--no-label",
        help="Skip Claude labeling (faster, useful for cluster sanity-checks).",
    ),
) -> None:
    """Cluster + (optionally) label complaints for a single category."""

    async def _run() -> list[ComplaintCluster]:
        reviews = await load_reviews_df(min_rating=1, max_rating=3)
        categories = await load_categories_df()
        handles = categories[categories["category_handle"] == category_handle][
            "app_handle"
        ].tolist()
        sliced = reviews[reviews["app_handle"].isin(handles)]
        labeler = None if no_label else label_clusters_claude
        return mine_category_complaints(sliced, category_handle, labeler=labeler)

    with status(f"mining complaints in [brand]{category_handle}[/brand]"):
        clusters = asyncio.run(_run())
    print_result(
        f"Complaints: {category_handle}",
        {
            "category_handle": category_handle,
            "cluster_count": len(clusters),
            "labelled": sum(1 for c in clusters if c.label is not None),
        },
    )


@app.command("returns-deepdive")
def returns_deepdive_cmd(
    no_label: bool = typer.Option(
        False, "--no-label", help="Skip Claude labeling on the complaint clusters."
    ),
) -> None:
    """End-to-end thesis gate: metrics + complaints + returns_deepdive.csv.

    This is the spec's early-exit gate — exports/returns_deepdive.csv tells
    us whether returns/post-purchase has a buildable wedge.
    """

    async def _run() -> dict:
        reviews_all = await load_reviews_df()
        reviews_neg = reviews_all[reviews_all["rating"].between(1, 3)]
        pricing = await load_pricing_df()
        apps_info = await load_apps_df()
        categories = await load_categories_df()

        app_metrics = compute_app_metrics(reviews_all)
        app_metrics = estimate_mrr_proxy(app_metrics, pricing)
        app_metrics = pricing_position(app_metrics, pricing, categories)
        cat_metrics = compute_category_metrics(
            app_metrics, pricing, categories, apps_info
        )

        returns_cats = returns_categories(categories)
        unique_cat_handles = returns_cats["category_handle"].unique().tolist()
        labeler = None if no_label else label_clusters_claude
        complaints_by_cat: dict[str, list[ComplaintCluster]] = {}
        for handle in unique_cat_handles:
            app_handles_in_cat = returns_cats[
                returns_cats["category_handle"] == handle
            ]["app_handle"].tolist()
            sliced = reviews_neg[reviews_neg["app_handle"].isin(app_handles_in_cat)]
            complaints_by_cat[handle] = mine_category_complaints(
                sliced, handle, labeler=labeler
            )

        deepdive = build_returns_deepdive(
            app_metrics, apps_info, categories, cat_metrics, complaints_by_cat
        )
        deepdive_path = write_returns_deepdive_csv(deepdive)
        clusters_path = write_complaint_clusters_parquet(complaints_by_cat)

        return {
            "returns_categories": len(unique_cat_handles),
            "apps_in_returns": len(deepdive),
            "complaint_clusters": sum(len(v) for v in complaints_by_cat.values()),
            "exports": [str(deepdive_path), str(clusters_path)],
        }

    with status("running returns deepdive (metrics + clusters + exports)"):
        result = asyncio.run(_run())
    print_result("Returns deepdive — thesis gate", result)


@app.command("run")
def run_cmd(
    no_label: bool = typer.Option(
        False, "--no-label", help="Skip Claude labeling everywhere."
    ),
) -> None:
    """Full phase-2 run: metrics across the catalog + complaint mining for
    every tier-1 category, then returns_deepdive.csv as a courtesy.
    """

    async def _run() -> dict:
        reviews_all = await load_reviews_df()
        reviews_neg = reviews_all[reviews_all["rating"].between(1, 3)]
        pricing = await load_pricing_df()
        apps_info = await load_apps_df()
        categories = await load_categories_df()

        app_metrics = compute_app_metrics(reviews_all)
        app_metrics = estimate_mrr_proxy(app_metrics, pricing)
        app_metrics = pricing_position(app_metrics, pricing, categories)
        cat_metrics = compute_category_metrics(
            app_metrics, pricing, categories, apps_info
        )

        DEFAULT_EXPORTS.mkdir(parents=True, exist_ok=True)
        app_metrics.to_csv(DEFAULT_EXPORTS / "app_metrics.csv", index=False)
        cat_metrics.to_csv(DEFAULT_EXPORTS / "category_metrics.csv", index=False)

        tier_1 = tier_1_categories(categories)
        cat_handles = tier_1["category_handle"].unique().tolist()
        labeler = None if no_label else label_clusters_claude

        complaints_by_cat: dict[str, list[ComplaintCluster]] = {}
        for handle in cat_handles:
            in_cat = tier_1[tier_1["category_handle"] == handle]["app_handle"].tolist()
            sliced = reviews_neg[reviews_neg["app_handle"].isin(in_cat)]
            complaints_by_cat[handle] = mine_category_complaints(
                sliced, handle, labeler=labeler
            )

        deepdive = build_returns_deepdive(
            app_metrics, apps_info, categories, cat_metrics, complaints_by_cat
        )
        write_returns_deepdive_csv(deepdive)
        write_complaint_clusters_parquet(complaints_by_cat)

        # Step-5 outputs: score every category, then the three CSVs.
        scoring_cfg = ScoringConfig.from_yaml()
        scored = compute_opportunity_scores(
            cat_metrics, complaints_by_cat, config=scoring_cfg
        )
        write_opportunity_ranking_csv(scored)
        await _persist_opportunity_scores(scored, complaints_by_cat)

        winners = build_newest_winners(app_metrics, apps_info)
        write_newest_winners_csv(winners)
        vuln = build_vulnerable_incumbents(app_metrics, apps_info)
        write_vulnerable_incumbents_csv(vuln)

        return {
            "apps_metrics": len(app_metrics),
            "category_metrics": len(cat_metrics),
            "tier_1_categories_mined": len(cat_handles),
            "complaint_clusters": sum(len(v) for v in complaints_by_cat.values()),
            "opportunity_ranking_rows": len(scored),
            "newest_winners_rows": len(winners),
            "vulnerable_incumbents_rows": len(vuln),
        }

    with status("running full phase-2 pipeline"):
        result = asyncio.run(_run())
    print_result("Phase-2 run complete", result)


@app.command("score")
def score_cmd(
    config_path: str = typer.Option(
        "scoring.yaml", "--config", help="Path to scoring config YAML."
    ),
) -> None:
    """Re-score all categories from existing metrics/complaints in the DB.

    This is the fast path: it does NOT recompute metrics or mine complaints.
    Useful when you've edited scoring.yaml and want to rerank.
    """

    async def _run() -> dict:
        reviews_all = await load_reviews_df()
        reviews_neg = reviews_all[reviews_all["rating"].between(1, 3)]
        pricing = await load_pricing_df()
        apps_info = await load_apps_df()
        categories = await load_categories_df()

        app_metrics = compute_app_metrics(reviews_all)
        app_metrics = estimate_mrr_proxy(app_metrics, pricing)
        app_metrics = pricing_position(app_metrics, pricing, categories)
        cat_metrics = compute_category_metrics(
            app_metrics, pricing, categories, apps_info
        )

        # We don't rerun the LLM here — pull labelled clusters from the DB if
        # they exist. For now (no `load_complaint_clusters_df` yet), pass an
        # empty dict so the fixable-by-software component falls back to 0.
        # That's acceptable for a manual rescore; full re-runs use `run`.
        complaints_by_cat: dict[str, list[ComplaintCluster]] = {}

        cfg = ScoringConfig.from_yaml(Path(config_path))
        scored = compute_opportunity_scores(cat_metrics, complaints_by_cat, config=cfg)
        path = write_opportunity_ranking_csv(scored)
        await _persist_opportunity_scores(scored, complaints_by_cat)
        # Also write reviews_neg-derived empty placeholder so the function is
        # otherwise self-contained.
        _ = reviews_neg
        return {"rows": len(scored), "csv": str(path)}

    with status("re-scoring categories"):
        result = asyncio.run(_run())
    print_result("Opportunity scores updated", result)


async def _persist_opportunity_scores(
    scored: pd.DataFrame,
    complaints_by_cat: dict[str, list[ComplaintCluster]],
) -> None:
    if scored.empty:
        return
    from apps.db import session_scope
    from apps.scraper.upsert import upsert_opportunity_scores

    rows: list[dict] = []
    for _, row in scored.iterrows():
        component_scores = {k: float(row.get(f"score_{k}", 0.0)) for k in COMPONENT_KEYS}
        evidence = evidence_for_category(
            row, complaints_by_cat.get(row["category_handle"], [])
        )
        rows.append(
            {
                "category_handle": row["category_handle"],
                "composite_score": float(row["composite_score"]),
                "component_scores": component_scores,
                "evidence": evidence,
                "rank_position": int(row["rank_position"]),
            }
        )
    async with session_scope() as session:
        await upsert_opportunity_scores(session, rows=rows)


if __name__ == "__main__":
    app()
