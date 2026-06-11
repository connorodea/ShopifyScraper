"""Reviews scraping orchestration: paginate, dedupe, persist, resume.

Strategy:
  1. Crawl 1-star reviews first (negative signal density per the spec).
  2. Then 2-star.
  3. Then "all" (sort_by=newest).
  4. Stop a phase when (a) no next link, or (b) `max_pages` reached, or
     (c) every review on a page is already present (so we caught up).

Resume is via `scrape_state` rows keyed `reviews:{app_handle}:{phase}` —
each phase tracks its last completed page.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urlencode

from sqlalchemy import select

from apps.db import session_scope
from apps.logging_setup import get_logger
from apps.scraper.http_client import PoliteClient, polite_client
from apps.scraper.reviews_parser import parse_reviews_page
from apps.scraper.upsert import load_cursor, save_cursor, upsert_reviews
from db.models import App

logger = get_logger(__name__)

REVIEWS_PATH = "https://apps.shopify.com/{app_handle}/reviews"


@dataclass(slots=True)
class ScrapePhaseResult:
    phase: str
    pages_fetched: int
    reviews_received: int
    reviews_inserted: int
    stopped_reason: str

    def as_dict(self) -> dict:
        return {
            "phase": self.phase,
            "pages_fetched": self.pages_fetched,
            "reviews_received": self.reviews_received,
            "reviews_inserted": self.reviews_inserted,
            "stopped_reason": self.stopped_reason,
        }


@dataclass(slots=True)
class ScrapeAppResult:
    app_handle: str
    phases: list[ScrapePhaseResult] = field(default_factory=list)

    @property
    def total_inserted(self) -> int:
        return sum(p.reviews_inserted for p in self.phases)


def build_reviews_url(
    app_handle: str,
    *,
    page: int = 1,
    sort_by: str = "newest",
    ratings_filter: int | None = None,
) -> str:
    params: dict[str, str | int] = {"sort_by": sort_by, "page": page}
    base = REVIEWS_PATH.format(app_handle=app_handle)
    # ratings[] uses bracket-suffix style query parameter
    qs = urlencode(params)
    if ratings_filter is not None:
        qs += f"&ratings%5B%5D={ratings_filter}"
    return f"{base}?{qs}"


async def _resolve_app_id(app_handle: str) -> int | None:
    async with session_scope() as session:
        result = await session.execute(
            select(App.id).where(App.app_handle == app_handle)
        )
        row = result.first()
        return row[0] if row else None


async def scrape_app_reviews(
    app_handle: str,
    *,
    client: PoliteClient | None = None,
    phases: Iterable[tuple[str, int | None]] = (
        ("1star", 1),
        ("2star", 2),
        ("all", None),
    ),
    max_pages_per_phase: int | None = None,
    stop_when_all_seen: bool = True,
) -> ScrapeAppResult:
    """Scrape reviews for one app across the given phases.

    `phases` is a list of (phase_key, ratings_filter) tuples controlling the
    order. The spec wants 1-star first so analysis prioritizes the strongest
    signal, then 2-star, then everything.

    `stop_when_all_seen` ends a phase when an entire page yields 0 new inserts
    (we've caught up to what's already in the DB).
    """
    app_id = await _resolve_app_id(app_handle)
    if app_id is None:
        # Caller (or a prior step) must have run the listing scrape first.
        raise ValueError(f"app_handle {app_handle!r} not in apps table — run discover/listing first")

    result = ScrapeAppResult(app_handle=app_handle)
    owns_client = client is None

    if owns_client:
        ctx = polite_client()
    else:
        from contextlib import nullcontext

        ctx = nullcontext(client)

    async with ctx as c:  # type: ignore[assignment]
        for phase_key, ratings_filter in phases:
            phase_result = await _scrape_phase(
                client=c,
                app_handle=app_handle,
                app_id=app_id,
                phase_key=phase_key,
                ratings_filter=ratings_filter,
                max_pages=max_pages_per_phase,
                stop_when_all_seen=stop_when_all_seen,
            )
            result.phases.append(phase_result)

    return result


async def _scrape_phase(
    *,
    client: PoliteClient,
    app_handle: str,
    app_id: int,
    phase_key: str,
    ratings_filter: int | None,
    max_pages: int | None,
    stop_when_all_seen: bool,
) -> ScrapePhaseResult:
    job_key = f"reviews:{app_handle}:{phase_key}"

    # Resume — pick up where we left off.
    async with session_scope() as session:
        cursor = await load_cursor(session, job_key) or {}

    start_page = int(cursor.get("next_page", 1))
    pages_fetched = 0
    received = 0
    inserted = 0
    stopped_reason = "complete"
    page = start_page

    while True:
        if max_pages is not None and pages_fetched >= max_pages:
            stopped_reason = "max_pages"
            break
        url = build_reviews_url(
            app_handle, page=page, ratings_filter=ratings_filter
        )
        try:
            html = await client.get_text(url)
        except Exception as exc:
            logger.exception("scrape_reviews_fetch_failed", job_key=job_key, url=url, error=str(exc))
            stopped_reason = "fetch_error"
            break

        parsed = parse_reviews_page(html, app_handle)
        pages_fetched += 1
        received += len(parsed.reviews)

        if not parsed.reviews:
            stopped_reason = "empty_page"
            # Persist cursor pointing past this page so resume doesn't refetch.
            async with session_scope() as session:
                await save_cursor(
                    session,
                    job_key=job_key,
                    cursor={"next_page": page + 1},
                    status="done",
                    inc_fetched=pages_fetched,
                    inc_upserted=inserted,
                )
            break

        async with session_scope() as session:
            _, page_inserted = await upsert_reviews(session, app_id=app_id, reviews=parsed.reviews)
            inserted += page_inserted
            await save_cursor(
                session,
                job_key=job_key,
                cursor={"next_page": page + 1},
                status="in_progress",
                inc_fetched=1,
                inc_upserted=page_inserted,
            )

        if stop_when_all_seen and page_inserted == 0:
            stopped_reason = "all_seen"
            break
        if not parsed.next_page_url:
            stopped_reason = "no_next_link"
            break
        page += 1

    async with session_scope() as session:
        await save_cursor(
            session,
            job_key=job_key,
            cursor={"next_page": page + 1},
            status="done" if stopped_reason in {"complete", "no_next_link", "empty_page", "all_seen"} else "stopped",
        )

    return ScrapePhaseResult(
        phase=phase_key,
        pages_fetched=pages_fetched,
        reviews_received=received,
        reviews_inserted=inserted,
        stopped_reason=stopped_reason,
    )
