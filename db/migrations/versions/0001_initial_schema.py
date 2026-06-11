"""initial schema: apps + categories + reviews + state + analysis

Revision ID: 0001_initial
Revises:
Create Date: 2026-06-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- categories ---
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("handle", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=512)),
        sa.Column("parent_handle", sa.String(length=255)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("handle", name=op.f("uq_categories_handle")),
    )
    op.create_index(op.f("ix_categories_handle"), "categories", ["handle"], unique=False)
    op.create_index(op.f("ix_categories_parent_handle"), "categories", ["parent_handle"], unique=False)

    # --- apps ---
    op.create_table(
        "apps",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("app_handle", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=512)),
        sa.Column("tagline", sa.Text()),
        sa.Column("description_html", sa.Text()),
        sa.Column("developer_name", sa.String(length=512)),
        sa.Column("developer_url", sa.Text()),
        sa.Column("developer_app_count", sa.Integer()),
        sa.Column("avg_rating", sa.Numeric(precision=3, scale=2)),
        sa.Column("review_count_total", sa.Integer()),
        sa.Column("rating_distribution", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("launched_date", sa.Date()),
        sa.Column("languages", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("works_with", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("built_for_shopify_badge", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("demo_store_url", sa.Text()),
        sa.Column("support_email_present", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("delisted_at", sa.DateTime(timezone=True)),
        sa.Column("scraped_at", sa.DateTime(timezone=True)),
        sa.Column("raw_html_path", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_apps")),
        sa.UniqueConstraint("app_handle", name=op.f("uq_apps_app_handle")),
    )
    op.create_index(op.f("ix_apps_app_handle"), "apps", ["app_handle"], unique=False)
    op.create_index(op.f("ix_apps_developer_name"), "apps", ["developer_name"], unique=False)
    op.create_index(op.f("ix_apps_launched_date"), "apps", ["launched_date"], unique=False)
    op.create_index(op.f("ix_apps_last_seen_at"), "apps", ["last_seen_at"], unique=False)
    op.create_index(op.f("ix_apps_delisted_at"), "apps", ["delisted_at"], unique=False)

    # --- app_categories ---
    op.create_table(
        "app_categories",
        sa.Column("app_id", sa.BigInteger(), nullable=False),
        sa.Column("category_handle", sa.String(length=255), nullable=False),
        sa.Column("rank_position", sa.Integer()),
        sa.Column("rank_observed_on", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["app_id"], ["apps.id"], name=op.f("fk_app_categories_app_id_apps"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["category_handle"], ["categories.handle"],
            name=op.f("fk_app_categories_category_handle_categories"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("app_id", "category_handle", "rank_observed_on", name=op.f("pk_app_categories")),
    )
    op.create_index(
        "ix_app_categories_category_rank",
        "app_categories",
        ["category_handle", "rank_observed_on", "rank_position"],
        unique=False,
    )

    # --- app_pricing_plans ---
    op.create_table(
        "app_pricing_plans",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("app_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=255)),
        sa.Column("price_monthly", sa.Numeric(precision=10, scale=2)),
        sa.Column("trial_days", sa.Integer()),
        sa.Column("is_free_plan", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("usage_based_note", sa.Text()),
        sa.Column("plan_order", sa.SmallInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["app_id"], ["apps.id"], name=op.f("fk_app_pricing_plans_app_id_apps"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_pricing_plans")),
        sa.UniqueConstraint("app_id", "name", "plan_order", name="uq_app_pricing_plan_app_name_order"),
    )
    op.create_index(op.f("ix_app_pricing_plans_app_id"), "app_pricing_plans", ["app_id"], unique=False)

    # --- reviews ---
    op.create_table(
        "reviews",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("app_id", sa.BigInteger(), nullable=False),
        sa.Column("app_handle", sa.String(length=255), nullable=False),
        sa.Column("review_hash", sa.String(length=64), nullable=False),
        sa.Column("platform_review_id", sa.String(length=128)),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("review_date", sa.Date(), nullable=False),
        sa.Column("body_text", sa.Text()),
        sa.Column("merchant_name", sa.String(length=512)),
        sa.Column("merchant_country", sa.String(length=128)),
        sa.Column("time_using_app", sa.String(length=255)),
        sa.Column("developer_reply_text", sa.Text()),
        sa.Column("developer_reply_date", sa.Date()),
        sa.Column("scraped_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["app_id"], ["apps.id"], name=op.f("fk_reviews_app_id_apps"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
        sa.UniqueConstraint("review_hash", name=op.f("uq_reviews_review_hash")),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f("ck_reviews_rating_range")),
    )
    op.create_index(op.f("ix_reviews_review_hash"), "reviews", ["review_hash"], unique=False)
    op.create_index(op.f("ix_reviews_platform_review_id"), "reviews", ["platform_review_id"], unique=False)
    op.create_index(op.f("ix_reviews_app_handle"), "reviews", ["app_handle"], unique=False)
    op.create_index(op.f("ix_reviews_review_date"), "reviews", ["review_date"], unique=False)
    op.create_index(op.f("ix_reviews_merchant_country"), "reviews", ["merchant_country"], unique=False)
    op.create_index("ix_reviews_app_date_rating", "reviews", ["app_id", "review_date", "rating"], unique=False)

    # --- app_metrics_daily ---
    op.create_table(
        "app_metrics_daily",
        sa.Column("app_id", sa.BigInteger(), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("review_count_total", sa.Integer()),
        sa.Column("avg_rating", sa.Numeric(precision=3, scale=2)),
        sa.Column("review_count_30d", sa.Integer()),
        sa.Column("review_count_90d", sa.Integer()),
        sa.Column("review_count_365d", sa.Integer()),
        sa.Column("avg_rating_90d", sa.Numeric(precision=3, scale=2)),
        sa.Column("negative_share_365d", sa.Numeric(precision=5, scale=4)),
        sa.Column("developer_reply_rate_365d", sa.Numeric(precision=5, scale=4)),
        sa.Column("developer_reply_median_latency_days", sa.Numeric(precision=8, scale=2)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["app_id"], ["apps.id"], name=op.f("fk_app_metrics_daily_app_id_apps"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("app_id", "snapshot_date", name=op.f("pk_app_metrics_daily")),
    )

    # --- scrape_state ---
    op.create_table(
        "scrape_state",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("job_key", sa.String(length=255), nullable=False),
        sa.Column("cursor", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("last_run_started_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_finished_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_status", sa.String(length=64)),
        sa.Column("items_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_upserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scrape_state")),
        sa.UniqueConstraint("job_key", name=op.f("uq_scrape_state_job_key")),
    )
    op.create_index(op.f("ix_scrape_state_job_key"), "scrape_state", ["job_key"], unique=False)

    # --- scrape_errors ---
    op.create_table(
        "scrape_errors",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("job_key", sa.String(length=255)),
        sa.Column("url", sa.Text()),
        sa.Column("app_handle", sa.String(length=255)),
        sa.Column("status_code", sa.Integer()),
        sa.Column("error_class", sa.String(length=255)),
        sa.Column("error_message", sa.Text()),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scrape_errors")),
    )
    op.create_index(op.f("ix_scrape_errors_job_key"), "scrape_errors", ["job_key"], unique=False)
    op.create_index(op.f("ix_scrape_errors_app_handle"), "scrape_errors", ["app_handle"], unique=False)
    op.create_index(op.f("ix_scrape_errors_occurred_at"), "scrape_errors", ["occurred_at"], unique=False)

    # --- complaint_clusters ---
    op.create_table(
        "complaint_clusters",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("category_handle", sa.String(length=255)),
        sa.Column("cluster_label", sa.String(length=512)),
        sa.Column("complaint_theme", sa.Text()),
        sa.Column("severity", sa.String(length=32)),
        sa.Column("frequency", sa.Integer()),
        sa.Column("fixable_by_software", sa.Boolean()),
        sa.Column("product_implication", sa.Text()),
        sa.Column("representative_review_ids", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("representative_app_handles", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("embedding_centroid", sa.JSON()),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_complaint_clusters")),
    )
    op.create_index(op.f("ix_complaint_clusters_category_handle"), "complaint_clusters", ["category_handle"], unique=False)

    # --- opportunity_scores ---
    op.create_table(
        "opportunity_scores",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("category_handle", sa.String(length=255), nullable=False),
        sa.Column("scored_on", sa.Date(), nullable=False),
        sa.Column("composite_score", sa.Numeric(precision=6, scale=4)),
        sa.Column("component_scores", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("rank_position", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opportunity_scores")),
        sa.UniqueConstraint("category_handle", "scored_on", name="uq_opportunity_scores_cat_date"),
    )
    op.create_index(op.f("ix_opportunity_scores_category_handle"), "opportunity_scores", ["category_handle"], unique=False)


def downgrade() -> None:
    op.drop_table("opportunity_scores")
    op.drop_table("complaint_clusters")
    op.drop_table("scrape_errors")
    op.drop_table("scrape_state")
    op.drop_table("app_metrics_daily")
    op.drop_table("reviews")
    op.drop_table("app_pricing_plans")
    op.drop_table("app_categories")
    op.drop_table("apps")
    op.drop_table("categories")
