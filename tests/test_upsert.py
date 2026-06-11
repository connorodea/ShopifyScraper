"""Upsert layer — unit tests that don't require a live Postgres.

Focus is on safety invariants (empty-input no-ops, off-by-one delisting logic);
behavior against a real DB is exercised by the (future) integration suite.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from apps.scraper.upsert import detect_delistings


@pytest.mark.asyncio
async def test_detect_delistings_with_empty_seen_handles_is_noop() -> None:
    """Regression: empty seen_handles must NOT trigger an unconstrained UPDATE.

    The earlier implementation collapsed `not_in(empty)` to a literal `True`,
    which combined with `UPDATE apps SET delisted_at = NOW()` would have
    flagged every non-delisted row when discover_all_apps silently returned
    nothing.
    """
    session = AsyncMock()
    result = await detect_delistings(session, seen_handles=set())
    assert result == 0
    session.execute.assert_not_called()


@pytest.mark.asyncio
async def test_detect_delistings_with_nonempty_seen_handles_executes_update() -> None:
    """Sanity: when seen_handles is non-empty, an UPDATE statement is issued."""
    session = AsyncMock()
    fake_result = AsyncMock()
    fake_result.rowcount = 3
    session.execute = AsyncMock(return_value=fake_result)

    n = await detect_delistings(session, seen_handles={"loop-returns", "smart-seo"})
    assert n == 3
    assert session.execute.await_count == 1

    # The compiled SQL must filter on app_handle (NOT IN) — never an empty
    # WHERE clause that would touch the whole table.
    call = session.execute.await_args
    stmt = call.args[0]
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "app_handle NOT IN" in compiled
    assert "delisted_at IS NULL" in compiled
    assert "last_seen_at" in compiled  # cutoff_days is honored
