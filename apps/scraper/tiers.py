"""Tier definitions for review-scraping prioritization.

Tier-1 categories per spec: returns/post-purchase + adjacent. These are the
opportunity-thesis categories — we scrape their reviews FIRST so phase-2
analysis can start before the long tail of tiers 2-3 finishes.

Category handles come from the actual Shopify taxonomy (probed live during
step-2 sitemap discovery — see sitemap_categories_en.xml).
"""

from __future__ import annotations

from typing import Final

# Each entry is a substring match against `categories.handle`. Shopify uses
# nested handles like `orders-and-shipping-returns-and-warranty-returns-and-exchanges`
# so we match on the leaf concept and let the SQL do `ILIKE %substr%`.
TIER_1_CATEGORY_PATTERNS: Final[tuple[str, ...]] = (
    "returns-and-exchanges",
    "returns-and-warranty",
    "order-tracking",
    "shipping-solutions",
    "inventory",
    "warehouse",
    "fulfillment",
    "upsell-cross-sell",
    "bundles",
    "analytics",
    "post-purchase",
)
