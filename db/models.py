"""Phase-1 + phase-2 ORM models for AppScope.

Natural keys:
- apps.app_handle (the URL slug, e.g. 'loop-returns')
- categories.handle
- reviews.review_hash (sha256 of merchant_name + date + first 80 chars of body, or
  the platform review_id if available)

All upserts target these natural keys.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base, TimestampMixin

# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

class App(Base, TimestampMixin):
    __tablename__ = "apps"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    app_handle: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)

    name: Mapped[str | None] = mapped_column(String(512))
    tagline: Mapped[str | None] = mapped_column(Text)
    description_html: Mapped[str | None] = mapped_column(Text)

    developer_name: Mapped[str | None] = mapped_column(String(512), index=True)
    developer_url: Mapped[str | None] = mapped_column(Text)
    developer_app_count: Mapped[int | None] = mapped_column(Integer)

    avg_rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    review_count_total: Mapped[int | None] = mapped_column(Integer)

    rating_distribution: Mapped[dict | None] = mapped_column(JSONB)

    launched_date: Mapped[date | None] = mapped_column(Date, index=True)

    languages: Mapped[list | None] = mapped_column(JSONB)
    works_with: Mapped[list | None] = mapped_column(JSONB)

    built_for_shopify_badge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    demo_store_url: Mapped[str | None] = mapped_column(Text)
    support_email_present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Lifecycle tracking — sitemap diffing.
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    delisted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    scraped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_html_path: Mapped[str | None] = mapped_column(Text)

    # Relationships
    categories: Mapped[list[AppCategory]] = relationship(back_populates="app", cascade="all, delete-orphan")
    pricing_plans: Mapped[list[AppPricingPlan]] = relationship(back_populates="app", cascade="all, delete-orphan")
    reviews: Mapped[list[Review]] = relationship(back_populates="app", cascade="all, delete-orphan")
    metrics: Mapped[list[AppMetricsDaily]] = relationship(back_populates="app", cascade="all, delete-orphan")


class Category(Base, TimestampMixin):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    handle: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(512))
    parent_handle: Mapped[str | None] = mapped_column(String(255), index=True)


class AppCategory(Base):
    """M2M between apps and categories, plus per-category rank position per crawl date."""

    __tablename__ = "app_categories"

    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("apps.id", ondelete="CASCADE"), primary_key=True
    )
    category_handle: Mapped[str] = mapped_column(
        String(255), ForeignKey("categories.handle", ondelete="CASCADE"), primary_key=True
    )
    rank_position: Mapped[int | None] = mapped_column(Integer)
    rank_observed_on: Mapped[date | None] = mapped_column(Date, primary_key=True, default=date.today)

    app: Mapped[App] = relationship(back_populates="categories")

    __table_args__ = (
        Index("ix_app_categories_category_rank", "category_handle", "rank_observed_on", "rank_position"),
    )


class AppPricingPlan(Base, TimestampMixin):
    __tablename__ = "app_pricing_plans"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("apps.id", ondelete="CASCADE"), nullable=False, index=True
    )

    name: Mapped[str | None] = mapped_column(String(255))
    # Monthly price in USD. NULL = "Free" or "Contact sales".
    price_monthly: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    trial_days: Mapped[int | None] = mapped_column(Integer)
    is_free_plan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    usage_based_note: Mapped[str | None] = mapped_column(Text)
    plan_order: Mapped[int | None] = mapped_column(SmallInteger)

    app: Mapped[App] = relationship(back_populates="pricing_plans")

    __table_args__ = (
        UniqueConstraint("app_id", "name", "plan_order", name="uq_app_pricing_plan_app_name_order"),
    )


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------

class Review(Base, TimestampMixin):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("apps.id", ondelete="CASCADE"), nullable=False
    )
    app_handle: Mapped[str] = mapped_column(String(255), nullable=False, index=True)

    review_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    platform_review_id: Mapped[str | None] = mapped_column(String(128), index=True)

    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    review_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    body_text: Mapped[str | None] = mapped_column(Text)

    merchant_name: Mapped[str | None] = mapped_column(String(512))
    merchant_country: Mapped[str | None] = mapped_column(String(128), index=True)
    time_using_app: Mapped[str | None] = mapped_column(String(255))

    developer_reply_text: Mapped[str | None] = mapped_column(Text)
    developer_reply_date: Mapped[date | None] = mapped_column(Date)

    scraped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    app: Mapped[App] = relationship(back_populates="reviews")

    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        Index("ix_reviews_app_date_rating", "app_id", "review_date", "rating"),
    )


# ---------------------------------------------------------------------------
# Time-series metrics (snapshot_metrics task writes nightly)
# ---------------------------------------------------------------------------

class AppMetricsDaily(Base):
    __tablename__ = "app_metrics_daily"

    app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("apps.id", ondelete="CASCADE"), primary_key=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)

    review_count_total: Mapped[int | None] = mapped_column(Integer)
    avg_rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    review_count_30d: Mapped[int | None] = mapped_column(Integer)
    review_count_90d: Mapped[int | None] = mapped_column(Integer)
    review_count_365d: Mapped[int | None] = mapped_column(Integer)
    avg_rating_90d: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    negative_share_365d: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    developer_reply_rate_365d: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    developer_reply_median_latency_days: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    app: Mapped[App] = relationship(back_populates="metrics")


# ---------------------------------------------------------------------------
# Scrape state + errors (resumability)
# ---------------------------------------------------------------------------

class ScrapeState(Base, TimestampMixin):
    """Cursor / resume state per scrape job.

    `job_key` is unique per logical job, e.g.:
      - 'sitemap:discover'
      - 'listing:full'
      - 'reviews:tier-1'
      - 'reviews:{app_handle}'
    """

    __tablename__ = "scrape_state"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    cursor: Mapped[dict | None] = mapped_column(JSONB)
    last_run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(64))
    items_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ScrapeError(Base):
    __tablename__ = "scrape_errors"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_key: Mapped[str | None] = mapped_column(String(255), index=True)
    url: Mapped[str | None] = mapped_column(Text)
    app_handle: Mapped[str | None] = mapped_column(String(255), index=True)
    status_code: Mapped[int | None] = mapped_column(Integer)
    error_class: Mapped[str | None] = mapped_column(String(255))
    error_message: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


# ---------------------------------------------------------------------------
# Phase 2 — complaint clusters + opportunity scores
# ---------------------------------------------------------------------------

class ComplaintCluster(Base, TimestampMixin):
    __tablename__ = "complaint_clusters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    category_handle: Mapped[str | None] = mapped_column(String(255), index=True)
    cluster_label: Mapped[str | None] = mapped_column(String(512))
    complaint_theme: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(String(32))
    frequency: Mapped[int | None] = mapped_column(Integer)
    fixable_by_software: Mapped[bool | None] = mapped_column(Boolean)
    product_implication: Mapped[str | None] = mapped_column(Text)
    representative_review_ids: Mapped[list | None] = mapped_column(JSONB)
    representative_app_handles: Mapped[list | None] = mapped_column(JSONB)
    embedding_centroid: Mapped[list | None] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OpportunityScore(Base, TimestampMixin):
    __tablename__ = "opportunity_scores"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    category_handle: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    scored_on: Mapped[date] = mapped_column(Date, nullable=False)
    composite_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    component_scores: Mapped[dict | None] = mapped_column(JSONB)
    evidence: Mapped[dict | None] = mapped_column(JSONB)
    rank_position: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("category_handle", "scored_on", name="uq_opportunity_scores_cat_date"),
    )
