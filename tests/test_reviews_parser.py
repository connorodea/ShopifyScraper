"""Reviews parser tests against committed fixtures."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from apps.scraper.reviews_parser import (
    ReviewRecord,
    compute_review_hash,
    parse_reviews_page,
)
from apps.scraper.reviews_scraper import build_reviews_url

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text()


# ---------------------------------------------------------------------------
# Page-level happy path across fixtures
# ---------------------------------------------------------------------------

CASES: list[tuple[str, str]] = [
    ("loop-returns", "reviews_loop_returns_p1.html"),
    ("loop-returns", "reviews_loop_returns_p2.html"),
    ("loop-returns", "reviews_loop_returns_1star.html"),
    ("returns-center-by-aftership", "reviews_aftership_p1.html"),
]


@pytest.mark.parametrize("handle,fixture", CASES)
def test_page_yields_reviews_and_next_link(handle: str, fixture: str) -> None:
    page = parse_reviews_page(_load(fixture), handle)
    assert page.reviews, f"{fixture}: expected at least one review"
    assert all(isinstance(r, ReviewRecord) for r in page.reviews)
    # All reviews on a page belong to the same app.
    assert all(r.app_handle == handle for r in page.reviews)
    # Page 1 / earlier pages should have a next link.
    if "p1" in fixture or "1star" in fixture:
        assert page.next_page_url and "page=2" in page.next_page_url


@pytest.mark.parametrize("handle,fixture", CASES)
def test_review_required_fields_present(handle: str, fixture: str) -> None:
    page = parse_reviews_page(_load(fixture), handle)
    for r in page.reviews:
        assert 1 <= r.rating <= 5
        assert isinstance(r.review_date, date)
        assert r.review_hash and len(r.review_hash) == 64  # sha256 hex
        # platform_review_id is a stable integer-string in current markup
        assert r.platform_review_id and r.platform_review_id.isdigit()


def test_loop_returns_p1_first_review_specifics() -> None:
    page = parse_reviews_page(_load("reviews_loop_returns_p1.html"), "loop-returns")
    first = page.reviews[0]
    assert first.rating == 1
    assert first.review_date == date(2026, 6, 9)
    assert first.merchant_name == "United By Blue"
    assert first.merchant_country == "United States"
    assert first.time_using_app and "year" in first.time_using_app.lower()
    assert first.body_text and "log in" in first.body_text.lower()


def test_1star_filter_returns_only_1_star_reviews() -> None:
    page = parse_reviews_page(_load("reviews_loop_returns_1star.html"), "loop-returns")
    assert page.reviews
    assert all(r.rating == 1 for r in page.reviews), [r.rating for r in page.reviews]


def test_aftership_reply_extracted() -> None:
    page = parse_reviews_page(_load("reviews_aftership_p1.html"), "returns-center-by-aftership")
    replied = [r for r in page.reviews if r.developer_reply_text]
    assert replied, "expected at least one review with a developer reply"
    r = replied[0]
    assert r.developer_reply_date is not None
    assert r.developer_reply_date >= r.review_date  # reply can't predate review
    assert len(r.developer_reply_text) > 50


def test_empty_html_returns_empty_page() -> None:
    page = parse_reviews_page("", "loop-returns")
    assert page.reviews == []
    assert page.next_page_url is None


def test_review_body_falls_back_to_none_when_only_rating_present() -> None:
    """Real fixtures contain some rating-only (no-body) reviews; ensure the
    parser yields a record (still dedupe-able) rather than dropping it."""
    page = parse_reviews_page(_load("reviews_loop_returns_p1.html"), "loop-returns")
    rating_only = [r for r in page.reviews if not r.body_text]
    # At least one rating-only review exists in p1 (Emme Parsons, ★5).
    assert any(r.merchant_name == "Emme Parsons" for r in rating_only)


# ---------------------------------------------------------------------------
# Dedupe / hash stability
# ---------------------------------------------------------------------------

def test_review_hash_is_stable_across_runs() -> None:
    a = parse_reviews_page(_load("reviews_loop_returns_p1.html"), "loop-returns")
    b = parse_reviews_page(_load("reviews_loop_returns_p1.html"), "loop-returns")
    assert [r.review_hash for r in a.reviews] == [r.review_hash for r in b.reviews]


def test_review_hashes_unique_within_a_page() -> None:
    page = parse_reviews_page(_load("reviews_loop_returns_p1.html"), "loop-returns")
    hashes = [r.review_hash for r in page.reviews]
    assert len(hashes) == len(set(hashes))


def test_compute_review_hash_changes_when_inputs_change() -> None:
    base = dict(
        app_handle="x",
        merchant_name="Acme",
        review_date=date(2026, 1, 1),
        body_text="great",
        platform_review_id="123",
    )
    h1 = compute_review_hash(**base)
    h2 = compute_review_hash(**{**base, "platform_review_id": "124"})
    h3 = compute_review_hash(**{**base, "body_text": "different body"})
    h4 = compute_review_hash(**{**base, "merchant_name": "Acme Corp"})
    assert h1 != h2 != h3 != h4
    assert len({h1, h2, h3, h4}) == 4


def test_compute_review_hash_tolerates_missing_pieces() -> None:
    h = compute_review_hash(
        app_handle="x",
        merchant_name=None,
        review_date=None,
        body_text=None,
        platform_review_id=None,
    )
    assert len(h) == 64


# ---------------------------------------------------------------------------
# URL builder
# ---------------------------------------------------------------------------

def test_build_reviews_url_includes_ratings_filter() -> None:
    url = build_reviews_url("loop-returns", page=3, ratings_filter=1)
    assert url.startswith("https://apps.shopify.com/loop-returns/reviews?")
    assert "page=3" in url
    assert "ratings%5B%5D=1" in url
    assert "sort_by=newest" in url


def test_build_reviews_url_omits_filter_when_none() -> None:
    url = build_reviews_url("loop-returns", page=1)
    assert "ratings%5B%5D" not in url
