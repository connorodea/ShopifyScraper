"""Unified `shopscraper` CLI — entry point for the system-wide alias.

Mounts the three sub-CLIs as subcommand groups so the whole pipeline is
reachable from one place. Output styling is centralized in apps/cli_style.
"""

from __future__ import annotations

import sys

import typer

from apps.analysis.cli import app as analysis_app
from apps.cli_style import console, render_banner, section
from apps.prdgen.cli import app as prdgen_app
from apps.scraper.cli import app as scraper_app

HELP_EPILOG = (
    "Run [accent]shopscraper <group> --help[/accent] to see commands.\n"
    "Pipeline order: [brand]scrape[/brand] → [brand]analyze[/brand] → [brand]prds[/brand]."
)

app = typer.Typer(
    name="shopscraper",
    no_args_is_help=False,
    add_completion=False,
    pretty_exceptions_show_locals=False,
    rich_markup_mode="rich",
    help=(
        "[brand]ShopifyScraper[/brand] — scrape the Shopify App Store, "
        "score market opportunities, and generate PRDs for the top buildable wedges."
    ),
    epilog=HELP_EPILOG,
)


@app.callback(invoke_without_command=True)
def _root(ctx: typer.Context) -> None:
    """Show the banner when invoked with no subcommand."""
    if ctx.invoked_subcommand is None:
        console.print(render_banner())
        console.print()
        section("Command groups")
        console.print(
            "  [brand]scrape[/brand]   discover apps, listings, reviews, tier-1\n"
            "  [brand]analyze[/brand]  metrics, complaint mining, opportunity scoring\n"
            "  [brand]prds[/brand]     list opportunities, generate PRDs\n"
        )
        console.print(
            "[hint]Try:[/hint]  shopscraper scrape --help\n"
            "[hint]Try:[/hint]  shopscraper analyze returns-deepdive\n"
            "[hint]Try:[/hint]  shopscraper prds list-opportunities\n"
        )
        raise typer.Exit(code=0)


app.add_typer(
    scraper_app,
    name="scrape",
    help="[brand]Scraper[/brand] — discover apps, fetch listings, paginate reviews.",
    rich_help_panel="Pipeline",
)
app.add_typer(
    analysis_app,
    name="analyze",
    help="[brand]Analysis[/brand] — metrics, complaint clusters, opportunity scoring.",
    rich_help_panel="Pipeline",
)
app.add_typer(
    prdgen_app,
    name="prds",
    help="[brand]PRDs[/brand] — assemble evidence packs, generate PRDs (stops at human review gate).",
    rich_help_panel="Pipeline",
)


def main() -> None:  # console-script entry point
    try:
        app()
    except KeyboardInterrupt:
        console.print()
        console.print("[warn]interrupted[/warn]")
        sys.exit(130)


if __name__ == "__main__":
    main()
