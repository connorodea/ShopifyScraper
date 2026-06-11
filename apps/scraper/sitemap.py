"""Sitemap-based discovery of Shopify App Store listings.

Strategy:
  1. Fetch /sitemap.xml (a sitemap index of per-locale child sitemaps).
  2. Filter to English locale: sitemap_apps_en.xml + sitemap_categories_en.xml.
  3. Parse the app sitemap into (app_handle, lastmod) records.
  4. Parse the categories sitemap into (category_handle, lastmod) records.

App handle = the final URL path segment, e.g. "loop-returns".
Category handle = the final segment of /categories/{handle}.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final
from urllib.parse import urlparse

from apps.logging_setup import get_logger
from apps.scraper.http_client import PoliteClient

logger = get_logger(__name__)

SITEMAP_ROOT_URL: Final[str] = "https://apps.shopify.com/sitemap.xml"
DEFAULT_LOCALE_SUFFIX: Final[str] = "_en.xml"


@dataclass(frozen=True, slots=True)
class SitemapEntry:
    url: str
    lastmod: date | None


@dataclass(frozen=True, slots=True)
class DiscoveredApp:
    app_handle: str
    url: str
    lastmod: date | None


@dataclass(frozen=True, slots=True)
class DiscoveredCategory:
    category_handle: str
    url: str
    lastmod: date | None


# Permissive XML parser — sitemap files use a stable namespace; we just regex
# <loc> and <lastmod> pairs because BS4/lxml on a 20KB sitemap is overkill and
# adds an import that doesn't gain us much defensiveness.
_LOC_RE = re.compile(r"<loc>([^<]+)</loc>")
_PAIR_RE = re.compile(
    r"<url>\s*<loc>([^<]+)</loc>\s*(?:<lastmod>([^<]+)</lastmod>)?\s*</url>"
    r"|<sitemap>\s*<loc>([^<]+)</loc>\s*(?:<lastmod>([^<]+)</lastmod>)?\s*</sitemap>",
    re.DOTALL,
)


def parse_sitemap(xml: str) -> list[SitemapEntry]:
    """Parse a sitemap or sitemap-index XML into entries.

    Works for both flavors — the regex captures both `<url>` and `<sitemap>`
    blocks. Order is preserved from the source.
    """
    entries: list[SitemapEntry] = []
    for m in _PAIR_RE.finditer(xml):
        loc = m.group(1) or m.group(3)
        lastmod_raw = m.group(2) or m.group(4)
        if not loc:
            continue
        lastmod = _parse_lastmod(lastmod_raw) if lastmod_raw else None
        entries.append(SitemapEntry(url=loc.strip(), lastmod=lastmod))
    return entries


def _parse_lastmod(raw: str) -> date | None:
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.date()
        except ValueError:
            continue
    # Fall back to ISO date prefix.
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def filter_english_child_sitemaps(entries: list[SitemapEntry]) -> list[SitemapEntry]:
    return [e for e in entries if e.url.endswith(DEFAULT_LOCALE_SUFFIX)]


def extract_app_handle(url: str) -> str | None:
    """Return the final URL path segment for an app listing, or None.

    Excludes category / partner / collection / story URLs.
    """
    path = urlparse(url).path.strip("/")
    if not path:
        return None
    if path.startswith(
        (
            "categories/",
            "partners/",
            "collections/",
            "stories/",
            "extensions/",
            "built-in-features/",
            "category-features/",
        )
    ):
        return None
    if "/" in path:
        return None
    return path


def extract_category_handle(url: str) -> str | None:
    path = urlparse(url).path.strip("/")
    if not path.startswith("categories/"):
        return None
    handle = path[len("categories/") :]
    # Strip nested suffixes (e.g. /all)
    return handle.split("/")[0] or None


def apps_from_sitemap_xml(xml: str) -> list[DiscoveredApp]:
    out: list[DiscoveredApp] = []
    for entry in parse_sitemap(xml):
        handle = extract_app_handle(entry.url)
        if not handle:
            continue
        out.append(DiscoveredApp(app_handle=handle, url=entry.url, lastmod=entry.lastmod))
    return out


def categories_from_sitemap_xml(xml: str) -> list[DiscoveredCategory]:
    out: list[DiscoveredCategory] = []
    seen: set[str] = set()
    for entry in parse_sitemap(xml):
        handle = extract_category_handle(entry.url)
        if not handle or handle in seen:
            continue
        seen.add(handle)
        out.append(DiscoveredCategory(category_handle=handle, url=entry.url, lastmod=entry.lastmod))
    return out


async def discover_all_apps(
    client: PoliteClient,
    *,
    root_url: str = SITEMAP_ROOT_URL,
) -> tuple[list[DiscoveredApp], list[DiscoveredCategory]]:
    """End-to-end: fetch the sitemap index, the EN child sitemaps, and return apps + categories.

    Two network hops minimum (root + apps_en) plus one for categories_en.
    """
    root_xml = await client.get_text(root_url)
    children = filter_english_child_sitemaps(parse_sitemap(root_xml))

    apps: list[DiscoveredApp] = []
    categories: list[DiscoveredCategory] = []

    for child in children:
        if "sitemap_apps_en" in child.url:
            xml = await client.get_text(child.url)
            apps = apps_from_sitemap_xml(xml)
            logger.info("sitemap_apps_parsed", count=len(apps), url=child.url)
        elif "sitemap_categories_en" in child.url:
            xml = await client.get_text(child.url)
            categories = categories_from_sitemap_xml(xml)
            logger.info("sitemap_categories_parsed", count=len(categories), url=child.url)

    return apps, categories
