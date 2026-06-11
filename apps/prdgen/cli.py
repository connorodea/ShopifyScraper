"""PRD generation CLI — `make prds` lands here.

The default `generate` command runs end-to-end:
  1. Load metrics + clusters from the DB (re-computing from raw reviews).
  2. Score categories with current scoring.yaml.
  3. Select top-N opportunities (returns slot-1 if data qualifies).
  4. Assemble an evidence pack per opportunity.
  5. Call Claude → markdown PRD.
  6. Write to data/exports/prds/{rank:02d}_{slug}/PRD.md.
  7. Stop. Human review gate per spec — no app build kicks off here.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer

from apps.analysis.category_metrics import compute_category_metrics
from apps.analysis.complaint_mining import (
    ComplaintCluster,
    label_clusters_claude,
    mine_category_complaints,
)
from apps.analysis.exports import build_newest_winners, tier_1_categories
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
)
from apps.cli_style import console, list_table, print_result, status
from apps.logging_setup import configure_logging, get_logger
from apps.prdgen.evidence import assemble_evidence_pack
from apps.prdgen.generator import (
    DEFAULT_PRD_DIR,
    GeneratedPRD,
    generate_prd,
    write_prd_to_disk,
)
from apps.prdgen.selection import (
    OpportunitiesConfig,
    select_opportunities,
)

configure_logging()
logger = get_logger(__name__)

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command("generate")
def generate_cmd(
    n: int = typer.Option(5, "--n", help="Number of PRDs to generate."),
    no_label: bool = typer.Option(
        False,
        "--no-label",
        help="Skip Claude labeling of complaint clusters (faster; lower-quality evidence).",
    ),
    output_dir: str = typer.Option(
        str(DEFAULT_PRD_DIR), "--out", help="Output dir for generated PRDs."
    ),
    scoring_config: str = typer.Option(
        "scoring.yaml", "--scoring-config", help="Path to scoring config."
    ),
    opportunities_config: str = typer.Option(
        "opportunities.yaml", "--opportunities-config",
        help="Path to opportunities config (pin/exclude/returns_slot_1).",
    ),
) -> None:
    """Generate top-N PRDs. Stops at the human-review gate."""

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

        # Mine tier-1 categories (returns + adjacent) for complaints. This
        # is where most of the labeling cost lives.
        tier_1 = tier_1_categories(categories)
        labeler = None if no_label else label_clusters_claude
        complaints_by_cat: dict[str, list[ComplaintCluster]] = {}
        for handle in tier_1["category_handle"].unique():
            in_cat = tier_1[tier_1["category_handle"] == handle]["app_handle"].tolist()
            sliced = reviews_neg[reviews_neg["app_handle"].isin(in_cat)]
            complaints_by_cat[handle] = mine_category_complaints(
                sliced, handle, labeler=labeler
            )

        # Score + select
        scoring_cfg = ScoringConfig.from_yaml(Path(scoring_config))
        opp_cfg = OpportunitiesConfig.from_yaml(Path(opportunities_config))
        scored = compute_opportunity_scores(
            cat_metrics, complaints_by_cat, config=scoring_cfg
        )
        selected = select_opportunities(scored, complaints_by_cat, n=n, config=opp_cfg)

        if not selected:
            return {"generated": 0, "note": "no opportunities qualified"}

        winners_all = build_newest_winners(app_metrics, apps_info)
        out_root = Path(output_dir)
        generated: list[GeneratedPRD] = []
        for opp in selected:
            cat_row = cat_metrics[
                cat_metrics["category_handle"] == opp.category_handle
            ].iloc[0]
            scored_row = scored[scored["category_handle"] == opp.category_handle].iloc[0]
            component_scores = {
                k: float(scored_row.get(f"score_{k}", 0.0)) for k in COMPONENT_KEYS
            }
            pack = assemble_evidence_pack(
                rank=opp.rank,
                category_handle=opp.category_handle,
                is_returns_slot=opp.is_returns_disposition_slot,
                category_metrics_row=cat_row,
                component_scores=component_scores,
                categories=categories,
                app_metrics=app_metrics,
                apps_info=apps_info,
                pricing=pricing,
                reviews=reviews_all,
                complaint_clusters=complaints_by_cat.get(opp.category_handle, []),
                newest_winners=winners_all,
            )
            try:
                prd = generate_prd(pack, slug=opp.slug)
            except Exception as exc:
                logger.exception(
                    "prd_generation_failed",
                    rank=opp.rank,
                    category=opp.category_handle,
                    error=str(exc),
                )
                continue
            write_prd_to_disk(prd, root=out_root)
            generated.append(prd)

        return {
            "generated": len(generated),
            "paths": [str(p.path) for p in generated],
            "quote_counts": {p.rank: p.quote_count for p in generated},
            "missing_build_kickoff": [
                p.rank for p in generated if not p.has_build_kickoff
            ],
        }

    with status("assembling evidence + generating PRDs"):
        result = asyncio.run(_run())
    print_result("PRD generation", result)
    console.print(
        "[hint]Human review gate:[/hint] inspect "
        "[brand]data/exports/prds/[/brand] before any build kicks off."
    )


@app.command("list-opportunities")
def list_opportunities(
    n: int = typer.Option(10, "--n", help="How many to show."),
    opportunities_config: str = typer.Option(
        "opportunities.yaml", "--opportunities-config"
    ),
    scoring_config: str = typer.Option("scoring.yaml", "--scoring-config"),
) -> None:
    """Dry-run: show the top-N opportunities and slot-1 qualification status."""

    async def _run() -> list[dict]:
        reviews_all = await load_reviews_df()
        reviews_neg = reviews_all[reviews_all["rating"].between(1, 3)]
        pricing = await load_pricing_df()
        apps_info = await load_apps_df()
        categories = await load_categories_df()

        app_metrics = compute_app_metrics(reviews_all)
        app_metrics = estimate_mrr_proxy(app_metrics, pricing)
        cat_metrics = compute_category_metrics(
            app_metrics, pricing, categories, apps_info
        )
        tier_1 = tier_1_categories(categories)
        complaints_by_cat: dict[str, list[ComplaintCluster]] = {}
        for handle in tier_1["category_handle"].unique():
            in_cat = tier_1[tier_1["category_handle"] == handle]["app_handle"].tolist()
            sliced = reviews_neg[reviews_neg["app_handle"].isin(in_cat)]
            complaints_by_cat[handle] = mine_category_complaints(
                sliced, handle, labeler=None
            )

        scoring_cfg = ScoringConfig.from_yaml(Path(scoring_config))
        opp_cfg = OpportunitiesConfig.from_yaml(Path(opportunities_config))
        scored = compute_opportunity_scores(
            cat_metrics, complaints_by_cat, config=scoring_cfg
        )
        selected = select_opportunities(scored, complaints_by_cat, n=n, config=opp_cfg)
        return [
            {
                "rank": o.rank,
                "category_handle": o.category_handle,
                "slug": o.slug,
                "composite_score": round(o.composite_score, 4),
                "is_returns_disposition_slot": o.is_returns_disposition_slot,
                "pinned_reason": o.pinned_reason,
            }
            for o in selected
        ]

    with status("ranking + filtering opportunities"):
        rows = asyncio.run(_run())
    if not rows:
        console.print("[warn]No opportunities qualified — check scoring.yaml / data freshness.[/warn]")
        return
    columns = ["rank", "category_handle", "slug", "composite_score", "returns_slot", "pinned"]
    table_rows = [
        [
            r["rank"],
            r["category_handle"],
            r["slug"],
            r["composite_score"],
            r["is_returns_disposition_slot"],
            r["pinned_reason"] or "",
        ]
        for r in rows
    ]
    console.print(list_table("Top opportunities", columns, table_rows))


if __name__ == "__main__":
    app()
