"""PRD generation prompts.

Two flavors:
  - generic PRD prompt for any opportunity
  - returns-disposition prompt for the slot-1 special case
    (downstream-of-Loop/AfterShip/ReturnGO positioning + ReturnPro 2026
    differentiation + clean-room constraint)

Both prompts produce a markdown PRD with the 12 sections from the spec and
a final "Claude Code build kickoff prompt" footer.
"""

from __future__ import annotations

import json
from typing import Final

from apps.prdgen.evidence import EvidencePack

# Common section schema baked into the generic prompt so output structure is
# stable across opportunities.
SECTIONS: Final[list[str]] = [
    "1. Opportunity summary (TAM proxy, evidence-based: category review velocity, incumbent MRR proxies)",
    "2. Target merchant ICP (store size, GMV band, vertical, current tooling)",
    "3. Incumbent teardown (per competitor: pricing, strengths, top complaint clusters with verbatim quotes, attack vector)",
    "4. Positioning + wedge (what we do NOT build; integration-partner vs head-on decision)",
    "5. v1 feature spec derived from complaint clusters (each feature cites the cluster + frequency that justifies it)",
    "6. Pricing strategy (tiers vs category median, free plan decision, Built for Shopify badge plan)",
    "7. MRR model to $50k/mo (merchants needed per tier, review-velocity-based install assumptions, 12/18/24mo scenarios)",
    "8. Distribution plan (App Store SEO keywords from listing-title analysis, review acquisition loop, partner integrations, content/SEO)",
    "9. Build plan (FastAPI/Celery/Redis/Postgres + Shopify app: Remix template or custom Next.js embedded app, GraphQL Admin API scopes needed, webhooks, Built for Shopify requirements checklist)",
    "10. Milestones: 2-week MVP scope -> beta with 10 merchants -> App Store listing -> first 50 reviews plan",
    "11. Risks (Shopify platform absorption risk, incumbent response, API deprecations)",
    "12. Kill criteria (what data within 60 days of launch means we stop)",
]


GENERIC_SYSTEM_PROMPT: Final[str] = """You are a senior PM + technical founder
drafting a Product Requirements Document for a new Shopify App Store app.

You will be given an evidence pack (category metrics, top incumbents,
clustered complaints, verbatim 1-2 star reviews, newest winners). The PRD
you produce must be grounded in this evidence — every product decision
should cite specific data from the pack.

Required output format: markdown document with exactly the 12 sections
listed below, in this order. Each section gets an H2 (##) heading using the
section title verbatim.

Sections:
{sections_block}

Hard requirements:
- Cite at least 15 verbatim quotes from the evidence pack across the
  document. Format each citation as a markdown blockquote with
  `> "..." — @app_handle, X stars, YYYY-MM-DD` on the line below.
- Section 7 (MRR model) must include explicit assumptions: install-to-review
  ratio, free-to-paid conversion rate, blended ARPU, churn, and three
  scenarios (12mo / 18mo / 24mo to $50k/mo).
- Section 12 (Kill criteria) must be falsifiable — give concrete numeric
  thresholds tied to a 60-day post-launch window.
- The document MUST end with an H2 "## Build kickoff prompt for Claude Code"
  containing a self-contained prompt the user can paste into a fresh Claude
  Code session to start scaffolding the app. Include repo name suggestion,
  stack, and the first 3 implementation tasks derived from the v1 feature
  spec.

Style:
- Crisp founder voice. No filler. No marketing copy.
- Numbered or bulleted lists where structure helps; prose where nuance does.
- Reference incumbents by their handle (e.g. "loop-returns") for unambiguous
  references.

Do NOT produce any prose before the first ##. Do NOT wrap the document in
code fences.""".format(
    sections_block="\n".join(f"  {s}" for s in SECTIONS)
)


RETURNS_DISPOSITION_OVERLAY: Final[str] = """SPECIAL CONSTRAINTS FOR THIS PRD
(SLOT 1: RETURNS DISPOSITION INTELLIGENCE)

The PRD you generate is the returns disposition intelligence app. Position
it as follows — these are HARD constraints, not suggestions:

1. The app is NOT a competing returns portal. Loop, AfterShip Returns,
   ReturnGO, etc. are PARTNERS. The wedge sits DOWNSTREAM of them via
   webhooks: "you handle merchant + customer; we decide what happens to
   the returned SKU."

2. Disposition decision layer: for each returned SKU, score and recommend
   one of {restock, liquidate, refurbish, discard} based on:
   - SKU economics (price, margin, current inventory, sell-through)
   - Condition grade reported by the merchant or grader
   - Channel availability (own store vs liquidation marketplaces)
   - Carrying-cost vs liquidation-recovery math

3. Note ReturnPro's January 2026 entry into this space. Differentiate as:
   - SOFTWARE-ONLY (we do not operate warehouses)
   - BYO-WAREHOUSE (merchant or 3PL handles physical custody)
   - Integration partner to ReturnPro AND the returns-portal incumbents,
     not a head-on competitor

4. Clean-room constraint: any prior disputed IP, code, schema, or assets
   from the user's previous companies (QuickLotz, QuickBidz) MUST NOT
   appear or be referenced in this PRD. The implementation must be a
   fresh design.

5. The "v1 feature spec" section must lead with the disposition decision
   engine (rules + model). Other features support it; the recommendation
   engine is the wedge.

Carry these constraints through every section."""


def render_system_prompt(returns_overlay: bool) -> str:
    if returns_overlay:
        return GENERIC_SYSTEM_PROMPT + "\n\n" + RETURNS_DISPOSITION_OVERLAY
    return GENERIC_SYSTEM_PROMPT


def render_user_message(pack: EvidencePack) -> str:
    """Serialize the evidence pack into a single user message body."""
    payload = pack.as_dict()
    rendered = json.dumps(payload, indent=2, default=str)
    header = (
        f"Generate the PRD for opportunity rank #{pack.rank} — "
        f"category `{pack.category_handle}`.\n\n"
        f"Evidence pack follows (JSON):\n\n```json\n"
    )
    return header + rendered + "\n```"
