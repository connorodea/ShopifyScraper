"""Shared visual identity for the `shopscraper` CLI.

All output styling routes through here so the look stays consistent across
the three sub-CLIs. Built on top of Rich.

Color philosophy:
- accent (teal-cyan)  for the brand
- success (green)     for completed work / passing states
- warn (amber)        for partial / inconclusive
- error (red)         for failures
- muted (dim grey)    for metadata / supporting text

Tone: technical but warm. No emoji clutter in default output (we use
unicode glyphs sparingly for hierarchy).
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any

from rich.box import HEAVY_HEAD, ROUNDED
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

# ---------------------------------------------------------------------------
# Console + theme
# ---------------------------------------------------------------------------

THEME = Theme(
    {
        "accent": "bold cyan",
        "accent.dim": "cyan",
        "brand": "bold #5eead4",       # teal-300 — distinctive but readable
        "brand.dim": "#5eead4",
        "success": "bold green",
        "success.dim": "green",
        "warn": "bold yellow",
        "error": "bold red",
        "muted": "dim white",
        "kbd": "bold white on grey23",
        "hint": "italic dim cyan",
        "metric.value": "bold white",
        "metric.label": "cyan",
        "rule.line": "bright_black",
    }
)

# Honor NO_COLOR / FORCE_COLOR.
console = Console(
    theme=THEME,
    force_terminal=os.environ.get("FORCE_COLOR") == "1" or None,
    no_color=os.environ.get("NO_COLOR") == "1",
    highlight=False,
)

err_console = Console(stderr=True, theme=THEME, highlight=False)


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------

LOGO = r"""[brand]    ███████ [accent]ShopifyScraper[/accent]
[brand]   ░██░░░░██[/brand]  [muted]Shopify App Store intel pipeline[/muted]
[brand]   ░██   ░██[/brand]  [muted]scrape • score • generate PRDs[/muted]
[brand]   ░███████ [/brand]
[brand]   ░██░░░░  [/brand]
[brand]   ░██      [/brand]
[brand]   ░░       [/brand]"""

TAGLINE = "[muted]The CLI for finding $50k/mo Shopify app opportunities[/muted]"


def render_banner() -> Panel:
    """Banner shown above the root --help screen."""
    body = Text.from_markup(LOGO + "\n\n" + TAGLINE)
    return Panel(
        body,
        border_style="rule.line",
        padding=(1, 2),
        title="[brand]shopscraper[/brand]",
        title_align="left",
        subtitle="[hint]shopscraper <group> <command> --help[/hint]",
        subtitle_align="right",
        box=ROUNDED,
    )


def print_banner() -> None:
    """Print the banner once on root invocation."""
    console.print(render_banner())


# ---------------------------------------------------------------------------
# Section headers
# ---------------------------------------------------------------------------

def section(title: str, subtitle: str | None = None) -> None:
    """Print a horizontal rule with a section title."""
    label = f" [accent]{title}[/accent] "
    if subtitle:
        label += f"[muted]· {subtitle}[/muted] "
    console.print(Rule(label, style="rule.line"))


# ---------------------------------------------------------------------------
# Result tables
# ---------------------------------------------------------------------------

def kv_table(title: str, items: dict[str, Any], *, value_style: str = "metric.value") -> Table:
    """Two-column key/value table for compact result summaries."""
    table = Table(
        title=f"[accent]{title}[/accent]",
        title_justify="left",
        box=ROUNDED,
        show_header=False,
        padding=(0, 1),
        border_style="rule.line",
    )
    table.add_column("key", style="metric.label", no_wrap=True)
    table.add_column("value", style=value_style)
    for k, v in items.items():
        table.add_row(_humanize_key(k), _format_value(v))
    return table


def list_table(title: str, columns: list[str], rows: list[list[Any]]) -> Table:
    """Multi-column table for list-style outputs (e.g. top opportunities)."""
    table = Table(
        title=f"[accent]{title}[/accent]",
        title_justify="left",
        box=HEAVY_HEAD,
        border_style="rule.line",
        header_style="accent",
        show_lines=False,
        padding=(0, 1),
    )
    for col in columns:
        table.add_column(col)
    for row in rows:
        table.add_row(*[_format_value(v) for v in row])
    return table


def print_result(title: str, payload: dict[str, Any]) -> None:
    """Default renderer for command-completion payloads.

    If a value is a list of dicts we render it as a nested table; otherwise
    we use the compact key/value layout. Bridges from the existing dict
    returns to a styled table so we don't have to rewrite every command.
    """
    list_values = {k: v for k, v in payload.items() if _looks_like_list_of_dicts(v)}
    scalars = {k: v for k, v in payload.items() if not _looks_like_list_of_dicts(v)}

    if scalars:
        console.print(kv_table(title, scalars))

    for k, rows in list_values.items():
        if not rows:
            continue
        cols = list(rows[0].keys())
        console.print(
            list_table(
                _humanize_key(k),
                cols,
                [[r.get(c) for c in cols] for r in rows],
            )
        )


# ---------------------------------------------------------------------------
# Status indicators
# ---------------------------------------------------------------------------

@contextmanager
def status(message: str):
    """Wrap a long-running step with a Rich spinner."""
    with console.status(f"[brand]{message}[/brand]", spinner="dots") as s:
        yield s


def progress_bar(description: str = "working"):
    """Return a configured Rich Progress instance for long-running iteration."""
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
        TimeRemainingColumn,
    )

    return Progress(
        SpinnerColumn(style="brand"),
        TextColumn("[brand]{task.description}[/brand]"),
        BarColumn(complete_style="brand", finished_style="success"),
        MofNCompleteColumn(),
        TextColumn("[muted]·[/muted]"),
        TimeElapsedColumn(),
        TextColumn("[muted]/[/muted]"),
        TimeRemainingColumn(),
        console=console,
        transient=False,
    )


def success(message: str, *, label: str = "ok") -> None:
    console.print(f"[success]✔[/success] [success.dim]{label}[/success.dim]  {message}")


def warn(message: str, *, label: str = "warn") -> None:
    console.print(f"[warn]![/warn] [warn]{label}[/warn]  {message}")


def fail(message: str, *, label: str = "fail") -> None:
    err_console.print(f"[error]✘[/error] [error]{label}[/error]  {message}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _humanize_key(key: str) -> str:
    return key.replace("_", " ")


def _format_value(value: Any) -> str:
    if value is None:
        return "[muted]—[/muted]"
    if isinstance(value, bool):
        return "[success]✔[/success]" if value else "[muted]✘[/muted]"
    if isinstance(value, float):
        if 0 <= value <= 1:
            return f"{value:.4f}"
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, (list, tuple)):
        if not value:
            return "[muted]—[/muted]"
        if all(isinstance(v, (str, int, float)) for v in value):
            return ", ".join(str(v) for v in value)
        return f"[muted]{len(value)} items[/muted]"
    if isinstance(value, dict):
        return f"[muted]{len(value)} keys[/muted]"
    return str(value)


def _looks_like_list_of_dicts(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)
