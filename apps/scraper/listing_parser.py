"""Parse a single Shopify App Store listing page into a structured record.

Strategy:
  1. Read JSON-LD (`application/ld+json`) for: name, description, avg rating,
     review count, brand (developer-ish).
  2. Use stable section IDs (#adp-hero, #adp-details-section, #adp-pricing,
     #adp-reviews, #adp-developer) to scope DOM lookups for everything else.
  3. Fall back to meta tags + text-pattern matching where structure is messy.

The parser never raises on missing fields — it returns Nones / empty lists so
the upstream task can upsert whatever it got and the analysis layer can decide
how to handle gaps.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from selectolax.parser import HTMLParser, Node

from apps.logging_setup import get_logger
from apps.scraper import selectors as sel

logger = get_logger(__name__)


@dataclass(slots=True)
class PricingPlan:
    name: str | None
    price_monthly: Decimal | None
    is_free_plan: bool
    trial_days: int | None
    usage_based_note: str | None
    plan_order: int


@dataclass(slots=True)
class CategoryRef:
    handle: str
    display_name: str | None


@dataclass(slots=True)
class ListingRecord:
    app_handle: str
    name: str | None = None
    tagline: str | None = None
    description: str | None = None

    developer_name: str | None = None
    developer_url: str | None = None

    avg_rating: Decimal | None = None
    review_count_total: int | None = None
    rating_distribution: dict[str, int] | None = None

    launched_date: date | None = None
    languages: list[str] = field(default_factory=list)
    works_with: list[str] = field(default_factory=list)
    built_for_shopify_badge: bool = False

    categories: list[CategoryRef] = field(default_factory=list)
    pricing_plans: list[PricingPlan] = field(default_factory=list)

    demo_store_url: str | None = None
    support_email_present: bool = False


# ---------------------------------------------------------------------------
# JSON-LD
# ---------------------------------------------------------------------------

def extract_json_ld(tree: HTMLParser) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for node in tree.css(sel.JSON_LD):
        raw = (node.text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            out.extend(d for d in data if isinstance(d, dict))
        elif isinstance(data, dict):
            out.append(data)
    return out


def _ld_software_application(ld: list[dict[str, Any]]) -> dict[str, Any] | None:
    for block in ld:
        if block.get("@type") == "SoftwareApplication":
            return block
    return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PRICE_RE = re.compile(r"\$([0-9][\d,]*(?:\.\d{1,2})?)\s*/?\s*(month|mo|year|yr)?", re.I)
_TRIAL_RE = re.compile(r"(\d+)\s*-?\s*day(?:s)?\s*free\s*trial", re.I)
_REVIEW_COUNT_RE = re.compile(r"\(\s*([\d,]+)\s*\)")
_LAUNCHED_DATE_RE = re.compile(
    r"Launched\s*</p>\s*<p[^>]*>\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})",
    re.DOTALL,
)


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _node_text(node: Node | None) -> str:
    if node is None:
        return ""
    return (node.text(separator=" ", strip=True) or "").strip()


def _first(tree: HTMLParser, sels: list[str]) -> Node | None:
    for s in sels:
        n = tree.css_first(s)
        if n is not None:
            return n
    return None


# ---------------------------------------------------------------------------
# Field extractors
# ---------------------------------------------------------------------------

def parse_launched_date(html: str) -> date | None:
    """The 'Launched' label is a <p>Launched</p><p>{Month Day, Year}</p> pair."""
    m = _LAUNCHED_DATE_RE.search(html)
    if not m:
        return None
    raw = m.group(1).strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_pricing_plans(tree: HTMLParser) -> list[PricingPlan]:
    section = tree.css_first(sel.SECTION_PRICING)
    if section is None:
        return []
    plans: list[PricingPlan] = []
    for idx, h3 in enumerate(section.css(sel.PRICING_PLAN_PRICE_H3)):
        price_text = _node_text(h3)
        plan_name: str | None = None
        # Plan name is typically a sibling header; walk parent for context.
        parent = h3.parent
        if parent is not None:
            # Look for a heading or label sibling.
            for sibling in parent.iter():
                if sibling is h3:
                    continue
                if sibling.tag in {"h2", "h3", "h4", "h5"}:
                    txt = _node_text(sibling)
                    if txt and txt.lower() not in {"pricing"} and "/" not in txt and "$" not in txt:
                        plan_name = txt
                        break
        is_free = "free" in price_text.lower() and "$" not in price_text
        price = _extract_price(price_text)
        trial = _extract_trial_days(_node_text(parent) if parent else "")
        usage_note = _extract_usage_note(_node_text(parent) if parent else "")
        plans.append(
            PricingPlan(
                name=plan_name or (price_text if is_free else None),
                price_monthly=price,
                is_free_plan=is_free,
                trial_days=trial,
                usage_based_note=usage_note,
                plan_order=idx,
            )
        )
    return plans


def _extract_price(text: str) -> Decimal | None:
    m = _PRICE_RE.search(text)
    if not m:
        return None
    amount = m.group(1).replace(",", "")
    unit = (m.group(2) or "").lower()
    price = _decimal_or_none(amount)
    if price is None:
        return None
    if unit in {"year", "yr"}:
        return (price / Decimal("12")).quantize(Decimal("0.01"))
    return price


def _extract_trial_days(text: str) -> int | None:
    m = _TRIAL_RE.search(text)
    return _int_or_none(m.group(1)) if m else None


def _extract_usage_note(text: str) -> str | None:
    low = text.lower()
    if "per order" in low or "per transaction" in low or "usage" in low:
        # Return a trimmed snippet around the trigger word.
        for kw in ("per order", "per transaction", "usage"):
            i = low.find(kw)
            if i != -1:
                snippet = text[max(0, i - 40) : i + 80].strip()
                return snippet
    return None


def parse_developer(tree: HTMLParser) -> tuple[str | None, str | None]:
    link = _first(tree, sel.DEVELOPER_LINK)
    if link is None:
        return None, None
    name = _node_text(link) or None
    href = link.attributes.get("href")
    url = f"https://apps.shopify.com{href}" if href and href.startswith("/") else href
    return name, url


_CATEGORY_URL_RE = re.compile(r"/categories/([a-z0-9][a-z0-9\-]*)")


def parse_categories(tree: HTMLParser) -> list[CategoryRef]:
    """Extract category memberships.

    Categories appear as anchor links on the page; hrefs may be absolute
    (`https://apps.shopify.com/categories/...`) or relative (`/categories/...`),
    sometimes with a surface_detail query string. We collect all unique handles
    and prefer the most-frequently-mentioned ones (the page lists the same
    category in the sidebar + 'apps in this category' carousel + breadcrumb).
    """
    from collections import Counter

    counts: Counter[str] = Counter()
    text_by_handle: dict[str, str] = {}
    for s in sel.CATEGORY_LINK:
        for a in tree.css(s):
            href = a.attributes.get("href") or ""
            m = _CATEGORY_URL_RE.search(href)
            if not m:
                continue
            handle = m.group(1).split("/")[0].split("?")[0]
            counts[handle] += 1
            text = _node_text(a)
            if text and handle not in text_by_handle:
                text_by_handle[handle] = text

    # Global-nav links appear with frequency 3 across many listings; the
    # actual categories for the app appear far more often. Heuristic: keep
    # any handle that appears > 3 times. If we end up with nothing, fall
    # back to the longest-handle entries (most-specific = leaf categories).
    primary = [h for h, c in counts.most_common() if c > 3]
    if not primary:
        primary = sorted(counts, key=lambda h: (-len(h), h))[:3]
    return [CategoryRef(handle=h, display_name=text_by_handle.get(h)) for h in primary]


def parse_built_for_shopify(tree: HTMLParser) -> bool:
    return any(tree.css_first(s) is not None for s in sel.BFS_BADGE)


def parse_languages_and_works_with(html: str) -> tuple[list[str], list[str]]:
    """Languages and Works with appear as label-then-value blocks within details.

    Structure observed:
      <p>Languages</p><div ...><p>English, French</p></div>
      <p>Works with</p><ul ...><li><a>Checkout</a>,</li><li><a>Custom</a></li></ul>
    """
    languages: list[str] = []
    works_with: list[str] = []

    # Languages — match label, then *any* tags, then capture the next <p> body.
    lang_match = re.search(
        r"Languages\s*</p>\s*(?:<[^>]+>\s*)*<p[^>]*>([^<]+)</p>",
        html,
        re.DOTALL,
    )
    if lang_match:
        raw = lang_match.group(1)
        # "English, French, and Italian" → ["English", "French", "Italian"]
        raw = re.sub(r",?\s+and\s+", ", ", raw)
        languages = [s.strip() for s in raw.split(",") if s.strip()]

    # Works with — capture a UL block, extract anchor texts.
    ww_block = re.search(
        r"Works with\s*</p>\s*<ul[^>]*>(.*?)</ul>",
        html,
        re.DOTALL,
    )
    if ww_block:
        anchors = re.findall(r"<a[^>]*>([^<]+)</a>", ww_block.group(1))
        works_with = [a.strip() for a in anchors if a.strip()]

    return languages, works_with


def parse_review_count_from_dom(tree: HTMLParser) -> int | None:
    heading = tree.css_first(sel.REVIEWS_HEADING)
    if heading is None:
        return None
    m = _REVIEW_COUNT_RE.search(_node_text(heading))
    if not m:
        return None
    return _int_or_none(m.group(1).replace(",", ""))


def parse_rating_distribution(tree: HTMLParser) -> dict[str, int] | None:
    """Find the 5/4/3/2/1-star bars with their counts.

    Distribution rows expose `aria-label="X star reviews: N"` or a "N" sibling.
    Returns None if nothing can be parsed.
    """
    out: dict[str, int] = {}
    candidates: list[Node] = []
    for s in sel.RATING_DISTRIBUTION_ROW:
        candidates.extend(tree.css(s))
    for row in candidates:
        text = (row.attributes.get("aria-label") or _node_text(row)).strip()
        # patterns like "5 star reviews: 380" or "5 stars 380"
        m = re.match(r"(\d)\s*star[s]?(?:\s*reviews)?[:\s]+([\d,]+)", text, re.I)
        if m:
            out[m.group(1)] = int(m.group(2).replace(",", ""))
    return out or None


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def parse_listing(app_handle: str, html: str) -> ListingRecord:
    tree = HTMLParser(html)
    rec = ListingRecord(app_handle=app_handle)

    ld_blocks = extract_json_ld(tree)
    sw = _ld_software_application(ld_blocks)
    if sw:
        rec.name = sw.get("name") or rec.name
        rec.description = sw.get("description") or rec.description
        agg = sw.get("aggregateRating") or {}
        rec.avg_rating = _decimal_or_none(agg.get("ratingValue"))
        rec.review_count_total = _int_or_none(agg.get("ratingCount"))
        # JSON-LD `brand` is a reasonable fallback for developer name when no
        # /partners/ link is present on the listing (smaller / older apps).
        brand = sw.get("brand")
        brand_name = brand.get("name") if isinstance(brand, dict) else brand
        if isinstance(brand_name, str) and brand_name.strip():
            rec.developer_name = brand_name.strip()

    # Fallbacks for name + description
    if not rec.name:
        og = tree.css_first(sel.META_OG_TITLE)
        if og is not None:
            content = og.attributes.get("content") or ""
            rec.name = content.split(" | Shopify")[0].strip() or None
    if not rec.description:
        meta = tree.css_first(sel.META_DESCRIPTION)
        if meta is not None:
            rec.description = (meta.attributes.get("content") or "").strip() or None

    # Tagline = the long h1/h2 heading near the top of details.
    h1 = _first(tree, sel.HERO_TITLE)
    if h1 is not None:
        rec.tagline = _node_text(h1) or None

    # Developer — JSON-LD brand may have populated developer_name already.
    dev_name, dev_url = parse_developer(tree)
    if dev_name:
        rec.developer_name = dev_name
    rec.developer_url = dev_url

    # Launched date
    rec.launched_date = parse_launched_date(html)

    # Pricing
    rec.pricing_plans = parse_pricing_plans(tree)

    # Categories
    rec.categories = parse_categories(tree)

    # Built for Shopify
    rec.built_for_shopify_badge = parse_built_for_shopify(tree)

    # Languages + Works with
    rec.languages, rec.works_with = parse_languages_and_works_with(html)

    # Review count fallback from DOM if JSON-LD missing it.
    if rec.review_count_total is None:
        rec.review_count_total = parse_review_count_from_dom(tree)

    # Rating distribution (only available via DOM)
    rec.rating_distribution = parse_rating_distribution(tree)

    return rec
