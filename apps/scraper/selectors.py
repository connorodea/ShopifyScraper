"""DOM selectors for the Shopify App Store.

Per global_rules: "All parsing is defensive: selectors in one module so DOM
changes are a one-file fix."

Selectors here are organized by listing-page section. Each constant is a
list of fallbacks tried in order — the parser uses the first that hits.
"""

from __future__ import annotations

from typing import Final

# Stable semantic section anchors observed in app-listing pages.
SECTION_HERO: Final[str] = "section#adp-hero"
SECTION_DETAILS: Final[str] = "section#adp-details-section"
SECTION_PRICING: Final[str] = "section#adp-pricing"
SECTION_REVIEWS: Final[str] = "section#adp-reviews"
SECTION_DEVELOPER: Final[str] = "section#adp-developer"
SECTION_PERMISSIONS: Final[str] = "section#adp-permissions"

# JSON-LD application/ld+json scripts.
JSON_LD: Final[str] = 'script[type="application/ld+json"]'

# Meta tags that mirror JSON-LD content (fallbacks).
META_OG_TITLE: Final[str] = 'meta[property="og:title"]'
META_OG_DESCRIPTION: Final[str] = 'meta[property="og:description"]'
META_DESCRIPTION: Final[str] = 'meta[name="description"]'

# Hero — visible app title, tagline, developer link.
HERO_TITLE: Final[list[str]] = [
    "section#adp-hero h1",
    "h1.tw-text-display-1",
    "h1",
]

# The "Launched <date>" pattern lives inside #adp-details-section as
# <p>Launched</p> followed by a sibling <p>{date}</p>.
DETAIL_LABEL_PARAGRAPH: Final[str] = "section#adp-details-section p"

# Pricing plan blocks. Each plan's price is in an h3 with this class.
PRICING_PLAN_PRICE_H3: Final[str] = "h3.app-details-pricing-format-group"
PRICING_PLAN_CARD: Final[list[str]] = [
    "section#adp-pricing [data-cy^='pricing-plan']",
    "section#adp-pricing article",
    "section#adp-pricing > div > div",
]

# Categories sidebar links — hrefs may be absolute or relative.
CATEGORY_LINK: Final[list[str]] = [
    'a[href*="/categories/"]',
]

# Built for Shopify badge — image alt text or testid.
BFS_BADGE: Final[list[str]] = [
    'img[alt*="Built for Shopify"]',
    'img[alt*="Built for Shopify badge"]',
    '[data-cy="built-for-shopify-badge"]',
]

# Reviews — the count is shown alongside the Reviews h2 as "(427)".
REVIEWS_HEADING: Final[str] = "section#adp-reviews h2"

# Developer block — developer link in the sidebar / developer section.
DEVELOPER_LINK: Final[list[str]] = [
    "section#adp-developer a[href^='/partners/']",
    "section#adp-hero a[href^='/partners/']",
    "a[href^='/partners/']",
]

# Average rating stars — fallback if JSON-LD missing aggregateRating.
RATING_STARS_TEXT: Final[str] = "section#adp-reviews [aria-label*='out of 5']"

# Rating distribution bars (the 5/4/3/2/1 stack with percentages).
RATING_DISTRIBUTION_ROW: Final[list[str]] = [
    "section#adp-reviews [data-cy='rating-bars'] > *",
    "section#adp-reviews [aria-label*='star reviews']",
]


# ---------------------------------------------------------------------------
# Category index page
# ---------------------------------------------------------------------------

CATEGORY_PAGE_HEADING: Final[str] = "h1"
CATEGORY_APP_CARD_LINK: Final[str] = 'a[href^="/"][data-controller], a[href^="/"]'  # filtered post hoc


# ---------------------------------------------------------------------------
# Reviews page (used in step 3)
# ---------------------------------------------------------------------------

REVIEWS_PAGE_REVIEW_ITEM: Final[list[str]] = [
    "[data-merchant-review]",
    "div[data-review-content-id]",
]
REVIEWS_PAGE_PAGINATION_NEXT: Final[str] = 'a[rel="next"]'

# Inside a single review card:
REVIEW_RATING_STARS: Final[str] = 'div[aria-label*="out of 5 stars"][role="img"]'
REVIEW_DATE_TEXT: Final[str] = "div.tw-text-body-xs.tw-text-fg-tertiary"
REVIEW_BODY_PARAGRAPHS: Final[str] = "[data-truncate-content-copy] p"
REVIEW_MERCHANT_NAME: Final[str] = "span[title]"
REVIEW_REPLY_CONTAINER: Final[str] = "[data-merchant-review-reply]"
REVIEW_REPLY_HEADER: Final[str] = "div.tw-text-body-xs.tw-text-fg-tertiary"
REVIEW_REPLY_BODY_PARAGRAPHS: Final[str] = "[data-reply-id] [data-truncate-content-copy] p"
