"""Listing parser tests — fixture-based, no network."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from selectolax.parser import HTMLParser

from apps.scraper.listing_parser import (
    ListingRecord,
    extract_json_ld,
    parse_languages_and_works_with,
    parse_launched_date,
    parse_listing,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


# ---------------------------------------------------------------------------
# Per-fixture parametrized happy-path
# ---------------------------------------------------------------------------

CASES: list[tuple[str, str, str]] = [
    ("loop-returns", "listing_loop_returns.html", "Loop Returns & Exchanges"),
    (
        "returns-center-by-aftership",
        "listing_returns_center_by_aftership.html",
        "AfterShip Returns & Exchanges",
    ),
    ("parcelpanel", "listing_parcelpanel.html", "ParcelWILL Order Tracking"),
    ("smart-seo", "listing_smart_seo.html", "Sherpas: Smart SEO"),
]


@pytest.mark.parametrize("handle,fixture,expected_name", CASES)
def test_listing_name_and_core_fields(handle: str, fixture: str, expected_name: str) -> None:
    rec = parse_listing(handle, _load(fixture))
    assert rec.name == expected_name
    assert rec.avg_rating is not None and Decimal("1.0") <= rec.avg_rating <= Decimal("5.0")
    assert rec.review_count_total is not None and rec.review_count_total > 0
    assert rec.developer_name  # at minimum the JSON-LD brand
    assert rec.description and len(rec.description) > 20


@pytest.mark.parametrize("handle,fixture,_", CASES)
def test_listing_has_pricing_plans(handle: str, fixture: str, _: str) -> None:
    rec = parse_listing(handle, _load(fixture))
    assert rec.pricing_plans, f"{handle}: expected at least one plan"
    # Plan orders are 0..N-1 contiguous
    orders = [p.plan_order for p in rec.pricing_plans]
    assert orders == list(range(len(orders)))
    # At least one plan parsed a price OR is_free_plan
    assert any(p.is_free_plan or p.price_monthly is not None for p in rec.pricing_plans)


@pytest.mark.parametrize("handle,fixture,_", CASES)
def test_listing_has_categories(handle: str, fixture: str, _: str) -> None:
    rec = parse_listing(handle, _load(fixture))
    assert rec.categories, f"{handle}: expected at least one category"
    # All handles look like slug-strings
    assert all(c.handle and c.handle.replace("-", "").isalnum() for c in rec.categories)


# ---------------------------------------------------------------------------
# Specific fixture assertions (golden values)
# ---------------------------------------------------------------------------

def test_loop_returns_specifics() -> None:
    rec = parse_listing("loop-returns", _load("listing_loop_returns.html"))
    assert rec.launched_date == date(2021, 5, 27)
    assert rec.developer_name == "Loop"
    assert "English" in rec.languages
    assert "Checkout" in rec.works_with
    handles = {c.handle for c in rec.categories}
    assert "orders-and-shipping-returns-and-warranty-returns-and-exchanges" in handles
    # Plans: 'Free', $155/mo, $340/mo
    prices = {p.price_monthly for p in rec.pricing_plans}
    assert Decimal("155") in prices
    assert Decimal("340") in prices
    assert any(p.is_free_plan for p in rec.pricing_plans)


def test_aftership_specifics() -> None:
    rec = parse_listing(
        "returns-center-by-aftership",
        _load("listing_returns_center_by_aftership.html"),
    )
    assert rec.launched_date == date(2017, 2, 28)
    # Languages list correctly handles "X, Y, and Z" connector.
    assert "Italian" in rec.languages
    assert not any(lang.startswith("and ") for lang in rec.languages)


def test_smart_seo_specifics() -> None:
    rec = parse_listing("smart-seo", _load("listing_smart_seo.html"))
    assert rec.developer_name and "Sherpas" in rec.developer_name


# ---------------------------------------------------------------------------
# Defensiveness / edge cases
# ---------------------------------------------------------------------------

def test_parse_listing_with_missing_html_returns_empty_record() -> None:
    rec = parse_listing("does-not-exist", "")
    assert isinstance(rec, ListingRecord)
    assert rec.app_handle == "does-not-exist"
    assert rec.name is None
    assert rec.pricing_plans == []
    assert rec.categories == []
    assert rec.avg_rating is None
    assert rec.review_count_total is None


def test_parse_listing_garbage_html_returns_record() -> None:
    rec = parse_listing("garbage", "<html><body><h1>hello</h1></body></html>")
    assert rec.app_handle == "garbage"
    assert rec.avg_rating is None


def test_extract_json_ld_loop_returns() -> None:
    tree = HTMLParser(_load("listing_loop_returns.html"))
    blocks = extract_json_ld(tree)
    assert blocks
    types = [b.get("@type") for b in blocks]
    assert "SoftwareApplication" in types


def test_parse_launched_date_recognizes_format() -> None:
    sample = "<p>Launched</p><p>May 27, 2021</p>"
    assert parse_launched_date(sample) == date(2021, 5, 27)


def test_parse_launched_date_returns_none_when_missing() -> None:
    assert parse_launched_date("<p>nothing here</p>") is None


def test_languages_strips_and_connector() -> None:
    html = '<p>Languages</p><div><p>English, French, and Italian</p></div>'
    langs, _ = parse_languages_and_works_with(html)
    assert langs == ["English", "French", "Italian"]


def test_works_with_extracts_anchor_text() -> None:
    html = (
        "<p>Works with</p>"
        '<ul class="x"><li><a href="#">Checkout</a></li>'
        '<li><a href="#">Shopify POS</a></li></ul>'
    )
    _, ww = parse_languages_and_works_with(html)
    assert ww == ["Checkout", "Shopify POS"]


def test_idempotent_parsing() -> None:
    """Calling parse_listing twice on the same HTML yields equal records."""
    html = _load("listing_loop_returns.html")
    a = parse_listing("loop-returns", html)
    b = parse_listing("loop-returns", html)
    assert a == b


def test_built_for_shopify_badge_absent_on_loop() -> None:
    rec = parse_listing("loop-returns", _load("listing_loop_returns.html"))
    assert rec.built_for_shopify_badge is False
