"""Smoke test for the unified `shopscraper` CLI surface."""

from __future__ import annotations

from typer.testing import CliRunner

from apps.cli import app


def test_root_cli_lists_three_subgroups() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "scrape" in result.stdout
    assert "analyze" in result.stdout
    assert "prds" in result.stdout


def test_root_cli_routes_scrape_subcommands() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["scrape", "--help"])
    assert result.exit_code == 0
    assert "discover" in result.stdout
    assert "scrape-reviews" in result.stdout


def test_root_cli_routes_analyze_subcommands() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["analyze", "--help"])
    assert result.exit_code == 0
    assert "metrics" in result.stdout
    assert "returns-deepdive" in result.stdout
    assert "score" in result.stdout


def test_root_cli_routes_prds_subcommands() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["prds", "--help"])
    assert result.exit_code == 0
    assert "generate" in result.stdout
    assert "list-opportunities" in result.stdout
