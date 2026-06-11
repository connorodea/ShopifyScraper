"""PRD generation tests — selection, evidence assembly, generator + writer.

All tests use synthetic DataFrames and a stub LLM; no API key or DB needed.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from apps.analysis.complaint_mining import (
    ClusterLabel,
    ClusterSummary,
    ComplaintCluster,
)
from apps.prdgen.evidence import (
    EvidencePack,
    assemble_evidence_pack,
)
from apps.prdgen.generator import (
    GeneratedPRD,
    _count_blockquote_citations,
    _has_build_kickoff,
    generate_prd,
    write_prd_to_disk,
)
from apps.prdgen.prompts import (
    GENERIC_SYSTEM_PROMPT,
    RETURNS_DISPOSITION_OVERLAY,
    render_system_prompt,
    render_user_message,
)
from apps.prdgen.selection import (
    OpportunitiesConfig,
    fixable_density,
    returns_slot_1_qualifies,
    select_opportunities,
)

RETURNS_HANDLE = "orders-and-shipping-returns-and-warranty-returns-and-exchanges"


def _cluster(
    category: str = RETURNS_HANDLE,
    *,
    size: int = 20,
    fixable: bool = True,
    quotes: list[str] | None = None,
    apps: list[str] | None = None,
    theme: str = "exchange logic breaks",
) -> ComplaintCluster:
    return ComplaintCluster(
        summary=ClusterSummary(
            cluster_id=hash((category, theme)) & 0xFFFF,
            category_handle=category,
            size=size,
            representative_review_indices=[],
            representative_app_handles=apps or ["loop-returns"],
            centroid=[0.0],
        ),
        label=ClusterLabel(
            complaint_theme=theme,
            severity="high",
            fixable_by_software=fixable,
            product_implication="ship deterministic exchange workflows",
        ),
        sample_quotes=quotes
        or [
            "The exchange flow drops items randomly.",
            "We had to refund customers manually for weeks.",
            "Support never replied to our tickets.",
        ],
    )


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def _scored_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "category_handle": [
                RETURNS_HANDLE,
                "marketing-and-conversion-popups",
                "orders-and-shipping-orders-order-tracking",
                "inventory",
            ],
            "composite_score": [0.78, 0.91, 0.85, 0.60],
            "rank_position": [3, 1, 2, 4],
            "pricing_ceiling_p90": [340.0, 50.0, 200.0, 100.0],
            "median_rating": [3.5, 4.5, 3.2, 4.0],
        }
    )


def test_fixable_density_with_no_labels_is_zero() -> None:
    raw_cluster = ComplaintCluster(
        summary=ClusterSummary(0, RETURNS_HANDLE, 10, [], [], [0.0]),
        label=None,
        sample_quotes=[],
    )
    assert fixable_density([raw_cluster]) == 0.0


def test_fixable_density_share_correct() -> None:
    clusters = [_cluster(fixable=True), _cluster(fixable=False), _cluster(fixable=True)]
    assert fixable_density(clusters) == pytest.approx(2 / 3)


def test_returns_slot_1_qualifies_when_thresholds_met() -> None:
    config = OpportunitiesConfig(
        fixable_complaint_density_min=0.5,
        pricing_ceiling_min=150,
    )
    clusters_by_cat = {
        RETURNS_HANDLE: [_cluster(fixable=True) for _ in range(4)] + [_cluster(fixable=False)]
    }
    out = returns_slot_1_qualifies(_scored_frame(), clusters_by_cat, config)
    assert out == RETURNS_HANDLE


def test_returns_slot_1_not_qualified_when_pricing_low() -> None:
    config = OpportunitiesConfig(
        fixable_complaint_density_min=0.5,
        pricing_ceiling_min=999,
    )
    clusters = {RETURNS_HANDLE: [_cluster(fixable=True) for _ in range(5)]}
    assert returns_slot_1_qualifies(_scored_frame(), clusters, config) is None


def test_returns_slot_1_not_qualified_when_fixable_low() -> None:
    config = OpportunitiesConfig(
        fixable_complaint_density_min=0.99,
        pricing_ceiling_min=100,
    )
    clusters = {RETURNS_HANDLE: [_cluster(fixable=False) for _ in range(5)]}
    assert returns_slot_1_qualifies(_scored_frame(), clusters, config) is None


def test_select_opportunities_uses_returns_slot_1_when_data_supports_it() -> None:
    config = OpportunitiesConfig(
        returns_slot_1=True,
        fixable_complaint_density_min=0.5,
        pricing_ceiling_min=150,
    )
    clusters = {RETURNS_HANDLE: [_cluster() for _ in range(5)]}
    selected = select_opportunities(_scored_frame(), clusters, n=3, config=config)
    assert selected[0].is_returns_disposition_slot is True
    assert selected[0].rank == 1
    assert selected[0].category_handle == RETURNS_HANDLE


def test_select_opportunities_falls_back_to_score_when_returns_disabled() -> None:
    config = OpportunitiesConfig(returns_slot_1=False)
    selected = select_opportunities(_scored_frame(), {}, n=3, config=config)
    assert selected[0].is_returns_disposition_slot is False
    # Best composite is the popups category (0.91)
    assert selected[0].category_handle == "marketing-and-conversion-popups"


def test_select_opportunities_honors_pin_order() -> None:
    config = OpportunitiesConfig(
        returns_slot_1=False,
        pin=["inventory", "orders-and-shipping-orders-order-tracking"],
    )
    selected = select_opportunities(_scored_frame(), {}, n=3, config=config)
    assert selected[0].category_handle == "inventory"
    assert selected[1].category_handle == "orders-and-shipping-orders-order-tracking"


def test_select_opportunities_honors_exclude() -> None:
    config = OpportunitiesConfig(
        returns_slot_1=False,
        exclude=["marketing-and-conversion-popups"],
    )
    selected = select_opportunities(_scored_frame(), {}, n=4, config=config)
    handles = [s.category_handle for s in selected]
    assert "marketing-and-conversion-popups" not in handles


# ---------------------------------------------------------------------------
# Evidence pack
# ---------------------------------------------------------------------------

def _evidence_inputs():
    categories = pd.DataFrame(
        {
            "app_handle": ["loop-returns", "aftership", "returngo"],
            "category_handle": [RETURNS_HANDLE] * 3,
        }
    )
    app_metrics = pd.DataFrame(
        {
            "app_handle": ["loop-returns", "aftership", "returngo"],
            "review_count_total": [427, 1269, 100],
            "review_count_365d": [100, 200, 50],
            "negative_share_365d": [0.10, 0.25, 0.40],
            "developer_reply_rate_365d": [0.95, 0.50, 0.10],
            "rating_trend_90d": [-0.05, 0.0, -0.5],
        }
    )
    apps_info = pd.DataFrame(
        {
            "app_handle": ["loop-returns", "aftership", "returngo"],
            "name": ["Loop", "AfterShip Returns", "ReturnGO"],
            "developer_name": ["Loop Inc", "AfterShip", "ReturnGO"],
            "avg_rating": [4.7, 4.7, 3.5],
            "review_count_total": [427, 1269, 100],
        }
    )
    pricing = pd.DataFrame(
        {
            "app_handle": ["loop-returns", "loop-returns", "aftership"],
            "name": ["Free", "Pro", "Free"],
            "price_monthly": [None, 155, None],
            "is_free_plan": [True, False, True],
            "plan_order": [0, 1, 0],
        }
    )
    reviews = pd.DataFrame(
        {
            "app_handle": ["loop-returns"] * 5 + ["aftership"] * 5,
            "rating": [1, 1, 2, 1, 1, 1, 2, 1, 2, 1],
            "review_date": pd.to_datetime(
                [
                    "2026-06-01", "2026-05-30", "2026-05-15", "2026-04-20", "2026-03-10",
                    "2026-06-02", "2026-05-25", "2026-05-01", "2026-04-15", "2026-04-01",
                ]
            ),
            "body_text": [
                "Loop is broken, exchanges fail every time.",
                "We had to refund manually for weeks.",
                "Their API throws 500s constantly.",
                "Support never replied to our tickets.",
                "The exchange flow drops items randomly.",
                "AfterShip API stopped working.",
                "Customer support is non-existent.",
                "Returns labels stopped generating.",
                "Pricing too high for what it does.",
                "We're going to switch off this app.",
            ],
            "merchant_country": ["US"] * 10,
        }
    )
    category_metrics_row = pd.Series(
        {
            "app_count": 3,
            "total_review_velocity_365d": 350.0,
            "saturation": 0.0086,
            "incumbent_strength_hhi_top3": 0.65,
            "median_rating": 4.3,
            "new_entrant_success_rate": 0.4,
            "pricing_ceiling_p90": 340.0,
        }
    )
    return (
        categories, app_metrics, apps_info, pricing, reviews, category_metrics_row,
    )


def test_assemble_evidence_pack_basic_shape() -> None:
    (cats, mets, info, prc, rvw, cat_row) = _evidence_inputs()
    pack = assemble_evidence_pack(
        rank=1,
        category_handle=RETURNS_HANDLE,
        is_returns_slot=True,
        category_metrics_row=cat_row,
        component_scores={"score_x": 0.5},
        categories=cats,
        app_metrics=mets,
        apps_info=info,
        pricing=prc,
        reviews=rvw,
        complaint_clusters=[_cluster(size=20), _cluster(size=10, theme="other theme")],
        newest_winners=pd.DataFrame(),
    )
    assert pack.category_handle == RETURNS_HANDLE
    assert pack.is_returns_disposition_slot is True
    assert len(pack.incumbents) == 3
    assert pack.incumbents[0].app_handle == "aftership"  # highest 365d velocity
    assert len(pack.complaint_clusters) == 2
    # Quotes from clusters + verbatim negatives
    assert pack.quote_count() >= 6


def test_assemble_evidence_pack_caps_quotes_per_app() -> None:
    (cats, mets, info, prc, rvw, cat_row) = _evidence_inputs()
    pack = assemble_evidence_pack(
        rank=1,
        category_handle=RETURNS_HANDLE,
        is_returns_slot=False,
        category_metrics_row=cat_row,
        component_scores={},
        categories=cats,
        app_metrics=mets,
        apps_info=info,
        pricing=prc,
        reviews=rvw,
        complaint_clusters=[],
        newest_winners=pd.DataFrame(),
    )
    per_app = {}
    for q in pack.verbatim_negative_reviews:
        per_app[q["app_handle"]] = per_app.get(q["app_handle"], 0) + 1
    # max_per_app default is 3 in _verbatim_negatives
    for handle, count in per_app.items():
        assert count <= 3, f"{handle} has {count} quotes"


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def test_render_system_prompt_default_excludes_returns_overlay() -> None:
    out = render_system_prompt(returns_overlay=False)
    assert RETURNS_DISPOSITION_OVERLAY not in out
    assert GENERIC_SYSTEM_PROMPT in out


def test_render_system_prompt_with_returns_includes_overlay() -> None:
    out = render_system_prompt(returns_overlay=True)
    assert RETURNS_DISPOSITION_OVERLAY in out
    assert "clean-room" in out.lower()
    assert "returnpro" in out.lower()


def test_render_user_message_contains_evidence_json() -> None:
    pack = EvidencePack(
        category_handle="cat",
        rank=1,
        is_returns_disposition_slot=False,
        category_metrics={"app_count": 5},
        incumbents=[],
        complaint_clusters=[],
        verbatim_negative_reviews=[],
        newest_winners=[],
        component_scores={},
    )
    msg = render_user_message(pack)
    assert "```json" in msg
    assert "category_handle" in msg


# ---------------------------------------------------------------------------
# Generator / writer
# ---------------------------------------------------------------------------

_FAKE_PRD_MD = """## 1. Opportunity summary (TAM proxy, evidence-based: category review velocity, incumbent MRR proxies)

Category yields ~$x/mo MRR.

> "The exchange flow drops items randomly."
> — @loop-returns, 1 star, 2026-06-01

> "We had to refund customers manually for weeks."
> — @loop-returns, 1 star, 2026-05-30

> "Their API throws 500s constantly."
> — @loop-returns, 2 stars, 2026-05-15

(more sections elided in test)

## Build kickoff prompt for Claude Code

Repo: shopify-returns-disposition
"""


def test_generate_prd_calls_llm_and_counts_citations() -> None:
    pack = EvidencePack(
        category_handle="cat",
        rank=1,
        is_returns_disposition_slot=True,
        category_metrics={},
        incumbents=[],
        complaint_clusters=[],
        verbatim_negative_reviews=[],
        newest_winners=[],
        component_scores={},
    )
    captured: dict = {}

    def fake_llm(system: str, user: str, model: str) -> str:
        captured["system"] = system
        captured["user"] = user
        captured["model"] = model
        return _FAKE_PRD_MD

    prd = generate_prd(pack, slug="returns-disposition", llm=fake_llm)
    assert isinstance(prd, GeneratedPRD)
    assert prd.quote_count == 3
    assert prd.has_build_kickoff is True
    # System prompt picked up the returns overlay because pack flag was set
    assert "RETURNS DISPOSITION INTELLIGENCE" in captured["system"]


def test_write_prd_to_disk_creates_rank_padded_folder(tmp_path: Path) -> None:
    pack = EvidencePack(
        category_handle="cat",
        rank=3,
        is_returns_disposition_slot=False,
        category_metrics={},
        incumbents=[],
        complaint_clusters=[],
        verbatim_negative_reviews=[],
        newest_winners=[],
        component_scores={},
    )
    prd = generate_prd(pack, slug="cat", llm=lambda s, u, m: _FAKE_PRD_MD)
    path = write_prd_to_disk(prd, root=tmp_path)
    assert path == tmp_path / "03_cat" / "PRD.md"
    assert path.read_text(encoding="utf-8").startswith("## 1.")


def test_count_blockquote_citations_finds_quoted_attribution() -> None:
    md = (
        '> "First."\n'
        '> — @foo, 1 star, 2026-06-01\n'
        '\n'
        '> "Second."\n'
        '> — @bar, 2 stars, 2026-05-30\n'
    )
    assert _count_blockquote_citations(md) == 2


def test_count_blockquote_citations_ignores_plain_quotes() -> None:
    md = (
        '> "Quote without attribution"\n'
        '\n'
        "Some prose with @handle but no blockquote.\n"
    )
    assert _count_blockquote_citations(md) == 0


def test_has_build_kickoff_detects_h2() -> None:
    assert _has_build_kickoff("# top\n\n## Build kickoff prompt for Claude Code\n\nrepo: x")
    assert not _has_build_kickoff("# top\n\n### Build kickoff prompt for Claude Code")


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_select_opportunities_empty_input() -> None:
    out = select_opportunities(pd.DataFrame(), {}, n=5, config=OpportunitiesConfig())
    assert out == []


def test_assemble_evidence_pack_no_clusters_no_reviews() -> None:
    cats = pd.DataFrame({"app_handle": ["a"], "category_handle": ["cat"]})
    pack = assemble_evidence_pack(
        rank=1,
        category_handle="cat",
        is_returns_slot=False,
        category_metrics_row=pd.Series({"app_count": 1}),
        component_scores={},
        categories=cats,
        app_metrics=pd.DataFrame(columns=["app_handle", "review_count_365d"]),
        apps_info=pd.DataFrame(
            columns=["app_handle", "name", "developer_name", "avg_rating", "review_count_total"]
        ),
        pricing=pd.DataFrame(columns=["app_handle", "price_monthly"]),
        reviews=pd.DataFrame(),
        complaint_clusters=[],
        newest_winners=pd.DataFrame(),
    )
    assert pack.quote_count() == 0
    # Empty inputs don't crash — pack is well-formed
    assert pack.category_handle == "cat"
