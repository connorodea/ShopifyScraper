"""Sitemap parsing tests against committed fixtures."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from apps.scraper.sitemap import (
    apps_from_sitemap_xml,
    categories_from_sitemap_xml,
    extract_app_handle,
    extract_category_handle,
    filter_english_child_sitemaps,
    parse_sitemap,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_sitemap_index() -> None:
    xml = (FIXTURES / "sitemap_root.xml").read_text()
    entries = parse_sitemap(xml)
    assert len(entries) > 10  # many locales
    assert all(e.url.startswith("https://apps.shopify.com/") for e in entries)
    assert any(e.url.endswith("sitemap_apps_en.xml") for e in entries)
    # lastmod parses as a date
    with_lastmod = [e for e in entries if e.lastmod is not None]
    assert with_lastmod
    assert all(isinstance(e.lastmod, date) for e in with_lastmod)


def test_filter_english_children() -> None:
    xml = (FIXTURES / "sitemap_root.xml").read_text()
    entries = parse_sitemap(xml)
    english = filter_english_child_sitemaps(entries)
    assert english
    assert all(e.url.endswith("_en.xml") for e in english)
    assert any("sitemap_apps_en.xml" in e.url for e in english)
    assert any("sitemap_categories_en.xml" in e.url for e in english)


def test_apps_from_sample_sitemap() -> None:
    xml = (FIXTURES / "sitemap_apps_sample.xml").read_text()
    apps = apps_from_sitemap_xml(xml)
    handles = {a.app_handle for a in apps}
    assert {"loop-returns", "parcelpanel", "smart-seo", "returnzap"} <= handles
    # All entries have a lastmod from the sample
    assert all(a.lastmod == date(2026, 6, 8) for a in apps)


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://apps.shopify.com/loop-returns", "loop-returns"),
        ("https://apps.shopify.com/categories/orders-and-shipping", None),
        ("https://apps.shopify.com/partners/aftership", None),
        ("https://apps.shopify.com/collections/built-for-shopify", None),
        ("https://apps.shopify.com/stories/some-story", None),
        ("https://apps.shopify.com/", None),
    ],
)
def test_extract_app_handle(url: str, expected: str | None) -> None:
    assert extract_app_handle(url) == expected


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://apps.shopify.com/categories/orders-and-shipping", "orders-and-shipping"),
        (
            "https://apps.shopify.com/categories/orders-and-shipping-returns-and-warranty-returns-and-exchanges",
            "orders-and-shipping-returns-and-warranty-returns-and-exchanges",
        ),
        ("https://apps.shopify.com/categories/foo/all", "foo"),
        ("https://apps.shopify.com/loop-returns", None),
    ],
)
def test_extract_category_handle(url: str, expected: str | None) -> None:
    assert extract_category_handle(url) == expected


def test_categories_from_real_root_sitemap_have_unique_handles() -> None:
    # The root sitemap is a sitemap-index — no category URLs in it directly.
    # The categories sitemap is separate; we don't have a fixture for it (~20KB
    # in the wild), but verify the parser doesn't return junk when given the
    # index file.
    xml = (FIXTURES / "sitemap_root.xml").read_text()
    cats = categories_from_sitemap_xml(xml)
    assert cats == []
