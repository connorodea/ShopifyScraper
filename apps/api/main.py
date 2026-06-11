"""FastAPI app — currently just a health endpoint.

Query/export routes get added alongside phase-1 scraper data landing.
"""

from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import text

from apps.db import get_engine
from apps.logging_setup import configure_logging

configure_logging()

app = FastAPI(title="AppScope API", version="0.1.0")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, str]:
    engine = get_engine()
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return {"status": "ready"}
