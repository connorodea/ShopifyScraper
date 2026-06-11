"""Unified `shopscraper` CLI — entry point for the system-wide alias.

Mounts the three sub-CLIs as subcommand groups so the whole pipeline is
discoverable from one place:

    shopscraper scrape discover
    shopscraper scrape catalog --limit 100
    shopscraper scrape reviews loop-returns
    shopscraper scrape tier-1
    shopscraper analyze metrics
    shopscraper analyze returns-deepdive
    shopscraper analyze run
    shopscraper analyze score
    shopscraper prds list-opportunities
    shopscraper prds generate

The subgroups are imported from the existing per-domain CLI modules so
this file stays thin and adding a command to a sub-CLI surfaces here
automatically.
"""

from __future__ import annotations

import typer

from apps.analysis.cli import app as analysis_app
from apps.prdgen.cli import app as prdgen_app
from apps.scraper.cli import app as scraper_app

app = typer.Typer(
    name="shopscraper",
    no_args_is_help=True,
    add_completion=False,
    help="ShopifyScraper — scrape Shopify App Store, score opportunities, generate PRDs.",
)

app.add_typer(scraper_app, name="scrape", help="Scraper: discover, listings, reviews, tier-1.")
app.add_typer(analysis_app, name="analyze", help="Analysis: metrics, complaint mining, scoring, exports.")
app.add_typer(prdgen_app, name="prds", help="PRD generation: list-opportunities, generate.")


def main() -> None:  # console-script entry point
    app()


if __name__ == "__main__":
    main()
