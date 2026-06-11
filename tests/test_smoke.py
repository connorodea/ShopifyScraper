"""Smoke tests — verify the scaffold imports and metadata is well-formed.

These run without a database; they only validate that step-1 wiring is correct
before steps 2-7 start adding scraper logic.
"""

from __future__ import annotations


def test_models_register_on_metadata():
    from db import models  # noqa: F401
    from db.base import Base

    expected = {
        "apps",
        "categories",
        "app_categories",
        "app_pricing_plans",
        "reviews",
        "app_metrics_daily",
        "scrape_state",
        "scrape_errors",
        "complaint_clusters",
        "opportunity_scores",
    }
    actual = set(Base.metadata.tables.keys())
    missing = expected - actual
    assert not missing, f"missing tables on metadata: {missing}"


def test_settings_load_defaults():
    from apps.config import Settings

    s = Settings()
    assert s.scraper_min_delay_seconds >= 1.0
    assert s.scraper_max_concurrency >= 1
    assert s.database_url.startswith("postgresql+asyncpg://")


def test_celery_app_instantiates():
    from apps.scraper.celery_app import celery_app

    assert celery_app.main == "appscope"
    assert celery_app.conf.task_acks_late is True


def test_fastapi_app_has_health_route():
    from apps.api.main import app

    routes = {r.path for r in app.routes}
    assert "/healthz" in routes
    assert "/readyz" in routes
