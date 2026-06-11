"""Parse a single reviews page into structured ReviewRecord items + a next-page URL.

Each `[data-merchant-review]` block holds:
  - data-review-content-id   (platform_review_id, stable across runs)
  - aria-label="X out of 5"  (rating)
  - a date label like "June 9, 2026"
  - the body (inside [data-truncate-content-copy])
  - merchant_name (span[title])
  - merchant country + time_using_app (two trailing <div>s)
  - optional [data-merchant-review-reply] with header "<dev> replied <date>"

Pagination is signalled by an `<a rel="next">` anchor — present iff another
page exists.

Dedupe key (review_hash): we ALWAYS hash, even when platform_review_id is
present, so the dedupe key is stable across DOM changes. Hash inputs are
chosen to be uniquely identifying and unlikely to drift (merchant + date +
first 80 chars of body).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime

from selectolax.parser import HTMLParser, Node

from apps.logging_setup import get_logger
from apps.scraper import selectors as sel

logger = get_logger(__name__)


@dataclass(slots=True)
class ReviewRecord:
    app_handle: str
    review_hash: str
    platform_review_id: str | None
    rating: int
    review_date: date
    body_text: str | None
    merchant_name: str | None
    merchant_country: str | None
    time_using_app: str | None
    developer_reply_text: str | None
    developer_reply_date: date | None


_RATING_RE = re.compile(r"([0-5])\s*out\s*of\s*5", re.I)
_REVIEW_DATE_FORMATS = ("%B %d, %Y", "%b %d, %Y")
_REPLIED_RE = re.compile(
    r"^(?P<who>.+?)\s+replied\s+(?P<date>[A-Za-z]+\s+\d{1,2},\s+\d{4})\s*$",
    re.I,
)


def _node_text(node: Node | None) -> str:
    if node is None:
        return ""
    raw = node.text(separator=" ", strip=True) or ""
    # Collapse internal whitespace runs (newlines, indentation) to single spaces.
    return re.sub(r"\s+", " ", raw).strip()


def _parse_review_date(raw: str) -> date | None:
    raw = raw.strip()
    for fmt in _REVIEW_DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def compute_review_hash(
    *,
    app_handle: str,
    merchant_name: str | None,
    review_date: date | None,
    body_text: str | None,
    platform_review_id: str | None = None,
) -> str:
    """Stable dedupe key.

    If `platform_review_id` is present, we mix it in so two reviews with
    coincidentally identical leading text don't collide. We still hash on
    the human-visible signals so the key survives a platform_review_id
    naming change.
    """
    body_prefix = (body_text or "")[:80]
    parts = [
        app_handle,
        merchant_name or "",
        review_date.isoformat() if review_date else "",
        body_prefix,
        platform_review_id or "",
    ]
    raw = "|".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------
# Per-review extraction
# ---------------------------------------------------------------------------

def _extract_rating(card: Node) -> int | None:
    star_div = card.css_first(sel.REVIEW_RATING_STARS)
    if star_div is None:
        return None
    aria = star_div.attributes.get("aria-label") or ""
    m = _RATING_RE.search(aria)
    return int(m.group(1)) if m else None


def _extract_review_date(card: Node) -> date | None:
    """Pick the first date-shaped text near the rating stars, NOT inside the
    reply container.
    """
    for node in card.css(sel.REVIEW_DATE_TEXT):
        # Skip nodes inside the reply.
        if _ancestor_with_attr(node, "data-merchant-review-reply"):
            continue
        d = _parse_review_date(_node_text(node))
        if d is not None:
            return d
    return None


def _extract_body(card: Node) -> str | None:
    paragraphs = card.css(sel.REVIEW_BODY_PARAGRAPHS)
    # Filter out paragraphs inside the reply.
    body_paras: list[str] = []
    for p in paragraphs:
        if _ancestor_with_attr(p, "data-merchant-review-reply"):
            continue
        txt = _node_text(p)
        if txt:
            body_paras.append(txt)
    return "\n\n".join(body_paras) or None


def _extract_merchant_name(card: Node) -> str | None:
    for span in card.css(sel.REVIEW_MERCHANT_NAME):
        if _ancestor_with_attr(span, "data-merchant-review-reply"):
            continue
        title = (span.attributes.get("title") or "").strip()
        if title:
            return title
        txt = _node_text(span)
        if txt:
            return txt
    return None


def _extract_country_and_tenure(card: Node) -> tuple[str | None, str | None]:
    """The merchant-info column reliably contains three <div> children:

        [0] merchant heading (name + share button)
        [1] merchant_country
        [2] time_using_app

    We locate the merchant name span, walk to its grandparent (the column
    container), and read indices 1 and 2.
    """
    merchant_span = None
    for span in card.css(sel.REVIEW_MERCHANT_NAME):
        if _ancestor_with_attr(span, "data-merchant-review-reply"):
            continue
        merchant_span = span
        break
    if merchant_span is None:
        return None, None

    container = merchant_span.parent
    if container is None:
        return None, None
    column = container.parent
    if column is None:
        return None, None

    div_texts: list[str] = []
    for child in column.iter():
        if child.tag != "div":
            continue
        txt = _node_text(child)
        if txt:
            div_texts.append(txt)

    country = div_texts[1] if len(div_texts) > 1 else None
    tenure = div_texts[2] if len(div_texts) > 2 else None
    return country, tenure


def _extract_reply(card: Node) -> tuple[str | None, date | None]:
    reply = card.css_first(sel.REVIEW_REPLY_CONTAINER)
    if reply is None:
        return None, None

    # Reply date is in the "X replied Mon DD, YYYY" header.
    reply_date: date | None = None
    for header in reply.css(sel.REVIEW_REPLY_HEADER):
        m = _REPLIED_RE.match(_node_text(header))
        if m:
            reply_date = _parse_review_date(m.group("date"))
            break

    # Reply body — paragraphs inside data-reply-id.
    paras = [_node_text(p) for p in reply.css(sel.REVIEW_REPLY_BODY_PARAGRAPHS) if _node_text(p)]
    reply_text = "\n\n".join(paras) or None

    if reply_text is None and reply_date is None:
        return None, None
    return reply_text, reply_date


def _ancestor_with_attr(node: Node, attr: str) -> bool:
    """Return True if any ancestor of `node` has the given attribute."""
    current = node.parent
    while current is not None:
        if attr in (current.attributes or {}):
            return True
        current = current.parent
    return False


# ---------------------------------------------------------------------------
# Page-level extraction
# ---------------------------------------------------------------------------

def parse_review_card(card: Node, app_handle: str) -> ReviewRecord | None:
    """Parse one [data-merchant-review] card into a ReviewRecord.

    Returns None if the card lacks the minimum fields needed to dedupe
    (rating + date + body or platform_review_id).
    """
    rating = _extract_rating(card)
    review_date = _extract_review_date(card)
    if rating is None or review_date is None:
        return None

    platform_id = (card.attributes.get("data-review-content-id") or "").strip() or None
    body = _extract_body(card)
    merchant = _extract_merchant_name(card)
    country, tenure = _extract_country_and_tenure(card)
    reply_text, reply_date = _extract_reply(card)

    review_hash = compute_review_hash(
        app_handle=app_handle,
        merchant_name=merchant,
        review_date=review_date,
        body_text=body,
        platform_review_id=platform_id,
    )

    return ReviewRecord(
        app_handle=app_handle,
        review_hash=review_hash,
        platform_review_id=platform_id,
        rating=rating,
        review_date=review_date,
        body_text=body,
        merchant_name=merchant,
        merchant_country=country,
        time_using_app=tenure,
        developer_reply_text=reply_text,
        developer_reply_date=reply_date,
    )


@dataclass(slots=True)
class ReviewsPage:
    reviews: list[ReviewRecord]
    next_page_url: str | None


def parse_reviews_page(html: str, app_handle: str) -> ReviewsPage:
    """Parse a single reviews page. Returns the reviews + the next-page URL."""
    tree = HTMLParser(html)
    cards = tree.css(sel.REVIEWS_PAGE_REVIEW_ITEM[0])
    reviews: list[ReviewRecord] = []
    for card in cards:
        rec = parse_review_card(card, app_handle)
        if rec is not None:
            reviews.append(rec)

    # Dedupe within a single page by review_hash — defensive against double
    # selectors picking the same card.
    seen: set[str] = set()
    deduped: list[ReviewRecord] = []
    for r in reviews:
        if r.review_hash in seen:
            continue
        seen.add(r.review_hash)
        deduped.append(r)

    next_link = tree.css_first(sel.REVIEWS_PAGE_PAGINATION_NEXT)
    next_url = (next_link.attributes.get("href") if next_link else None) or None

    return ReviewsPage(reviews=deduped, next_page_url=next_url)
