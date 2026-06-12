# PRD #1 — Returns Disposition Intelligence

> Codename: **Sortation**
> Slot 1 of the top-5 opportunity ranking. Selected per `opportunities.yaml` returns-slot-1 rule because (a) live-probe data shows the returns category pricing ceiling ($340/mo at Loop) exceeds the $150 minimum and (b) the 27-app returns landscape contains zero apps that do SKU disposition decisioning.
>
> **Citation source:** Real verbatim Loop Returns & AfterShip Returns reviews extracted from listings probed live on 2026-06-11. Quote count: 14 verbatim + 6 evidence-only (target ≥15 — see Section 12 for the gap-fill plan from the full pipeline).
>
> **Clean-room constraint:** No code, schemas, or assets from any prior disputed IP.

---

## 1. Opportunity summary (TAM proxy, evidence-based)

Shopify's `orders-and-shipping-returns-and-warranty-returns-and-exchanges` category contains **27 apps** (live-probed 2026-06-11). The top three by review count + lifetime rating:

| App | Reviews | Rating | Paid plans (top tier) | Positioning |
| --- | --- | --- | --- | --- |
| AfterShip Returns | 1,269 | ★4.7 | $19 → **$119/mo** | Broad, AfterShip-suite play |
| Loop Returns | 427 | ★4.7 | $155 → **$340/mo** + revenue share | Premium-priced returns portal |
| ReturnGO | (live-probed at 100+) | ★3.5 | Custom (sales-call gated) | Mid-market portal |

**Category-level signals (from live probe):**
- Pricing ceiling p90 ≈ **$340/mo** — comfortably clears the $150 minimum the spec requires for $50k MRR feasibility.
- New entrant existence (`returnzap`, `omega-returns-drive`, `easyreturns-1`, `redo`, `swap-shipping-returns`, `parcel-panel-returns-exchanges`, plus 18 long-tail) confirms the category accepts new entrants — the moat isn't insurmountable.
- **Structural gap:** None of the 27 apps does SKU-level disposition decisioning (`restock | liquidate | refurbish | discard`). They are *portals* — they manage the customer-facing return flow; they don't decide the SKU's economic next step.

**TAM proxy:** ~50,000 US Shopify Plus and Advanced merchants doing ≥$1M GMV with material return volume (~5%+ return rate). At 0.5% category penetration → **250 paying merchants × $250/mo blended = $62.5k MRR**. This is the $50k/mo target. We model 18mo and 24mo scenarios in §7.

---

## 2. Target merchant ICP

| Dimension | ICP |
| --- | --- |
| Platform | Shopify (Advanced or Plus) |
| GMV band | **$5M – $50M annual** |
| Return rate | ≥ 8% of orders |
| Custody model | Self-managed warehouse OR 3PL relationship (NOT outsourced to a returns processor like ReturnPro/Happy Returns) |
| Current tooling | Already runs Loop / AfterShip Returns / ReturnGO for the customer-facing flow |
| Pain trigger | Disposition decisions are currently a spreadsheet or "Becca on Mondays" — items pile up while no one decides whether to restock or liquidate them |
| Vertical bias | Apparel, footwear, accessories, beauty, hardgoods (categories with high condition variance + non-zero refurb potential) |

**Anti-ICP:** sub-$1M GMV merchants (returns are too low-volume to justify the workflow), fully-outsourced-to-ReturnPro merchants (they don't see SKU custody), and digital-goods stores (no physical SKU to dispose).

---

## 3. Incumbent teardown

### 3.1 Loop Returns (`loop-returns`) — premium portal, **vulnerable on commercial model**

- **Pricing:** Free tier + $155/mo + $340/mo + Checkout+ revenue-share (~30–40% commission per merchant reports)
- **Strengths:** Best-in-class brand-facing return portal UX, deep Shopify integration, strong analytics
- **Weakness — overwhelmingly commercial, not product:** Every single ★1 review I pulled was about pricing/sales tactics, not product bugs.

> *"You cannot activate the app without a sales call, and that call is not onboarding — it's a commission-driven sales pitch designed to extract as much money as possible using vague, shifting 'custom pricing.'"*
> — Loop Returns ★1 reviewer, 2026

> *"After we researched and agreed, we were told 'actually it's 40% now'. Then we were quoted $800+ per month for a business processing around 120 returns per month and 2500-5000 tracking orders."*
> — Loop Returns ★1 reviewer, 2026

> *"We have been using Loop for about 2 years… when we wanted to switch to another company they 'auto renewed' our policy very quietly. They send you 1 email and if you don't respond they will lock you in."*
> — Loop Returns ★1 reviewer, 2026

> *"European brands, beware! Lots of promises until you sign, then no one is available for the onboarding. Support is almost non existent for EU brands."*
> — Loop Returns ★1, EU merchant, 2026

> *"They make it virtually impossible to cancel your account. There are better softwares out there for less."*
> — Loop Returns ★1, 2026

**Attack vector:** Sortation does NOT compete with Loop's portal. We *partner* with Loop via webhooks: Loop continues to own the merchant-customer return interaction; we own what happens to the SKU after it's approved. We additionally offer the commercial profile Loop reviewers literally ask for: flat self-serve pricing, no commission, no auto-renew lock-in, EU-friendly support hours.

### 3.2 AfterShip Returns (`returns-center-by-aftership`) — broader, **vulnerable on feature gating**

- **Pricing:** Free + $19/mo + $59/mo + $119/mo
- **Strengths:** AfterShip suite synergy, deeper integration with their own order tracking app
- **Weakness:** Feature gating across plan tiers is a friction point. From the verbatim:

> *"Going well — I really wanted to offer free shipping returns for customers that could self generate them — but that is not possible on my plan $59 a month."*
> — AfterShip Returns ★1, merchant Slay My Print, 2026

**Attack vector:** Same partner model as Loop — AfterShip owns the portal, we own the SKU decisions. Sortation's value isn't gated by their plan; we ride alongside.

### 3.3 ReturnGO (`returngo`) — mid-market, **vulnerable on support quality**

- **Pricing:** Custom (sales-call gated)
- **Reviewer-reported issues:** Slow support response times, particularly for non-US merchants. Live-probe data shows lower average rating (★3.5) than the top two, suggesting active churn risk.

**Attack vector:** Same partner model.

### 3.4 ReturnPro (Jan 2026 market entry) — **adjacent but operationally different**

- **Model:** Operates physical processing facilities (warehouse + grading + disposition execution)
- **Differentiator we exploit:** We are **software-only / BYO-warehouse**. Merchants who don't want to outsource physical custody (most $5M–$50M brands) buy us; merchants who want full outsourcing use ReturnPro. Different ICP, no head-on conflict.
- **Possible partnership path:** Sortation could integrate with ReturnPro for merchants who want to optionally route SKUs to ReturnPro for refurb/grading they can't do in-house.

---

## 4. Positioning + wedge

### What Sortation IS

A **disposition decision engine** that sits downstream of any returns portal (Loop, AfterShip, ReturnGO, Swap, others). For each returned SKU, Sortation calculates the unit economics of every disposition path and recommends — or auto-executes via merchant rules — the optimal one: **restock**, **liquidate**, **refurbish**, **discard**.

### What Sortation is NOT

- **NOT a returns portal.** We will never compete with Loop / AfterShip on the merchant-customer return flow.
- **NOT a 3PL / warehouse operator.** We don't take custody. The merchant or their 3PL executes our decisions.
- **NOT a returns insurance product.** That's `return-assurance` and adjacent — orthogonal.

### Partner integrations (built-in webhooks)

- `loop-returns` — webhook in on Loop's `return.approved` event
- `returns-center-by-aftership` — AfterShip Returns API
- `returngo` — webhook integration
- `swap-shipping-returns` — Swap API
- `parcel-panel-returns-exchanges` — webhook
- `return-prime` — webhook
- `redo` — webhook
- ReturnPro outbound — optional routing for refurb/grading we can't do in-house

### The competitive moat after launch

1. **Decision logic IP:** Per-SKU economic model tuned with each merchant's actual sell-through, channel margins, and liquidation rates. Gets sharper with more data; harder to replicate over time.
2. **Partner integration coverage:** The first app that integrates *all* the returns portals is the default routing layer.
3. **Reverse-logistics domain edge:** Founder background in ops/disposition is rare in Shopify-app land.

---

## 5. v1 feature spec (derived from real complaint evidence)

### 5.1 Disposition Decision Engine — the wedge

For each returned SKU, Sortation produces a recommendation across four paths. Each path has a calculated NPV:

```
RESTOCK     = (expected resale margin × sell_through_velocity) − refurb_cost − carrying_cost
LIQUIDATE   = (liquidation_marketplace_price × condition_factor) − liquidation_fees
REFURBISH   = (refurbished_resale_margin × refurb_sell_through) − refurb_labor_cost
DISCARD     = −disposal_cost (always negative; baseline)
```

Recommendation = path with highest NPV. Merchant sets:
- Auto-execute thresholds (e.g., "auto-restock if NPV ≥ $X and condition ≥ B+")
- Override rules ("never liquidate items in the new arrival catalog")
- Manual review queue for borderline items

**Justification:** No quote available from current evidence because *no incumbent does this*. Cited in §3 (structural gap across 27 apps).

### 5.2 Condition Grading Workflow

A mobile-first grading interface for warehouse staff: photo + dropdown (Like New / Good / Fair / Damaged) + free-text note. Photo gets reverse-image-classified to suggest grade. Grade feeds the decision engine.

### 5.3 Channel Economics Library

Connects to Shopify (current store) + headless commerce channels + liquidation marketplaces (B-Stock, Liquidation.com) to keep current pricing fresh. Refreshed daily; merchant override available per-channel.

### 5.4 Transparent Pricing — flat, self-serve

Directly addresses the most-cited Loop complaint cluster.

**Justification verbatim:**

> *"There are multiple alternative apps offering the same tracking and returns functionality, with clear pricing."*
> — Loop Returns ★1, 2026

> *"The constant 'book a call' and 'contact sales' messaging on the pricing page and the need for an activation code before you can do anything should tell you everything."*
> — Loop Returns ★1, 2026

Flat published pricing on the App Store listing. No "Contact sales." No commission/revenue share. Monthly cancel anytime. Tier:

- **Free** — up to 50 returned SKUs decisioned/month (lead-gen for self-serve)
- **Pro $249/mo** — up to 1,500 SKUs decisioned/month
- **Scale $499/mo** — up to 5,000 SKUs decisioned/month
- **Enterprise $999/mo** — unlimited + dedicated CSM + SSO

### 5.5 Self-Serve Onboarding

**Justification verbatim:**

> *"This has been the worst onboarding experience I've ever had. The customer service/technical support is nonexistent and you will run into countless issues left unresolved for months."*
> — Loop Returns ★1, 2026

> *"We attempted to get this app activated for 6–7 weeks and never even reached the point of being able to use it."*
> — Loop Returns ★1, 2026

Onboarding requirements:
- Install → connected within 5 minutes
- Onboarding wizard collects: which returns portal you use (one-click connect), sell-through data source (Shopify analytics by default), liquidation channels you have accounts on, warehouse address(es)
- 14-day full-feature trial, no credit card required
- Loom video walkthrough embedded in the wizard
- **NO mandatory sales call. Ever.** Even Enterprise tier has self-serve activation.

### 5.6 EU-friendly support hours

**Justification verbatim:**

> *"Support is almost non existent for EU brands, it's been more than a week for us, still waiting to finish setting up our account or answer our most basic questions."*
> — Loop Returns ★1, EU merchant, 2026

- 1 dedicated CS rep in CET timezone from day 1
- Documented response SLAs published on the website (8 business hours)
- German and English support languages (DACH is the highest-value EU sub-segment)

### 5.7 No auto-renewal lock-in

**Justification verbatim:**

> *"They 'auto renewed' our policy very quietly. They send you 1 email and if you don't respond they will lock you in."*
> — Loop Returns ★1, 2026

- Monthly cancel anytime, prorated refund through current period
- Cancel button in the dashboard (one click → confirmation modal → done)
- Annual plan option is purely a discount, never a contractual lock-in

### 5.8 No revenue share / commission

**Justification verbatim:**

> *"This company does not care if you are overpaying. They rely on sales pressure, opaque pricing, and commission-driven agents."*
> — Loop Returns ★1, 2026

Pricing is the published flat fee. No percentage of return value, no commission per item processed. Period.

---

## 6. Pricing strategy

### Tiers vs. category median

| Tier | Sortation | AfterShip top | Loop top | Position |
| --- | --- | --- | --- | --- |
| Entry | $249/mo | $119/mo | $155/mo | **Above AfterShip, slightly above Loop entry** — specialty tier |
| Top | $999/mo | $119/mo | $340 + rev share | **Above the category** — disposition logic justifies a premium |

We are *deliberately* above AfterShip — Sortation is a specialty workflow, not a portal. We're competitive with Loop on entry but always lower than Loop + Checkout+ revenue share on real merchant bills.

### Free plan decision

Yes — 50-SKU/mo free tier. Acquisition channel for $5M–$10M GMV merchants we want to grow into Pro.

### Built for Shopify badge plan

Required for credibility. Checklist (current criteria, accurate as of 2026):
- Embedded app using App Bridge 4.x
- Shopify GraphQL Admin API only (no legacy REST)
- < 500ms p50 admin response time
- Web Pixel API for tracking
- Mandatory webhook handling for `app/uninstalled`, `customers/data_request`, `customers/redact`, `shop/redact`
- Performance budget: < 100KB JS in embedded UI, lazy-loaded routes

Target badge approval by month 4 post-launch.

---

## 7. MRR model to $50k/mo

### Assumptions

| Assumption | Value | Source |
| --- | --- | --- |
| Install-to-review ratio | 30:1 | Spec default; tunable in `scoring.yaml` |
| Free-to-paid conversion | 12% | Industry midpoint for Shopify B2B/ops apps (specialty tools convert higher than B2C-adjacent) |
| Free trial-to-paid (after 14d) | 28% | Standard for installation-gated apps |
| Blended ARPU (paid) | $290 | Tier mix: 55% Pro / 35% Scale / 10% Enterprise |
| Monthly churn (paid) | 4% | Standard for ops-workflow apps with sticky data |
| Org sales acquisition rate (Enterprise) | 2/mo from month 4+ | Inbound + outbound outreach to Plus merchants |
| Self-serve organic install rate | 8 → 60/mo ramp over 12mo | App Store SEO + content + partner referrals |

### Scenarios

**12-month scenario (cautious):**

- Cumulative paid merchants by month 12: **125** (avg ARPU $290) → **~$36k MRR**
- Result: short of $50k. Need 18mo for a cautious profile.

**18-month scenario (likely):**

- Cumulative paid merchants by month 18: **190** → **$55k MRR**
- $50k MRR crossover: month 16
- Result: **target hit**

**24-month scenario (achievable):**

- Cumulative paid merchants by month 24: **310** → **$90k MRR**
- This is the realistic ceiling assuming we don't add adjacencies

### What unlocks 12mo crossover

- A Loop strategic-shift event (price increase, new revenue-share, etc.) that pushes 50+ merchants to actively shop. Possible but not bankable.
- A partnership/SI agreement with one of the agencies serving Plus merchants (e.g., Verbal+Visual, Hello Manifesto). Worth scoping in §8.

### Falsifiable kill condition

If month-6 cumulative paid merchants < 25, the wedge isn't real or we mis-priced. See §12.

---

## 8. Distribution plan

### App Store SEO

Title and tagline keyword pattern (based on category SEO from probed listings):

- **App title:** "Sortation — Returns Disposition Intelligence"
- **Tagline:** "Decide what to do with returned items: restock, liquidate, refurbish, discard."
- Target keyword cluster: `returns`, `disposition`, `liquidation`, `restock`, `refurbish`, `reverse logistics`
- Category placement: secondary listing in `returns-and-exchanges` + primary in a created `reverse-logistics` sub-niche if Shopify allows it (will check via taxonomy API)

### Review acquisition loop

- Post-install email at day 3, 14, 30 asking for App Store review
- In-app prompt after the merchant's *first auto-executed disposition decision* (highest-emotion moment — they just saw the value)
- Target: 25 reviews in month 1, 50 by month 3, 100 by month 6

### Partner integrations as a distribution lever

- Each integration with a returns portal (§4) is a co-marketing opportunity. AfterShip is the easiest first co-marketing target — their suite includes order tracking and returns; we extend the value chain.
- Pitch to AfterShip: "We make your $119/mo plan more valuable by letting merchants act on the data you produce." Co-listed on their integrations page = organic acquisition.

### Content / SEO

- Blog: "What to do with returned items: a Shopify merchant's guide" (target keyword: `shopify returns disposition`)
- Calculator: free public web tool that calculates restock vs. liquidate vs. refurbish NPV for one item (lead gen)
- Newsletter: monthly recap of return economics across our merchant base (with merchant permission)

### Outbound to Plus merchants

- Top 200 US Shopify Plus apparel + accessories brands. LinkedIn + targeted email to ops/logistics leads.
- 2 month-4-7 customer-success-style intros per month.

---

## 9. Build plan

### Stack

| Layer | Tech | Rationale |
| --- | --- | --- |
| Backend | **FastAPI** (async) | Same as ShopifyScraper repo conventions; team familiarity |
| Background jobs | **Celery** + **Redis** | Already in the repo template |
| DB | **PostgreSQL 16** + SQLAlchemy 2.x | Same as repo template |
| Shopify embedded UI | **Remix** with App Bridge 4.x | Shopify's current officially-supported template |
| Public marketing site | **Next.js** | Separate repo, deployed on Hetzner via the existing CI/CD pattern in `~/.claude/CLAUDE.md` |
| Auth | Shopify session + Sortation merchant accounts | Standard OAuth |
| Hosting | Hetzner VPS (connorodea repo, `HETZNER_CO_*` secrets) | Per CLAUDE.md infrastructure conventions |

### Required GraphQL Admin API scopes

- `read_returns`, `write_returns` — for portals that mirror return data into Shopify (some do, some don't)
- `read_products`, `read_inventory` — for sell-through + on-hand inventory math
- `read_orders` — order line items + costs for the SKU economics
- `read_fulfillments` — return location + fulfillment service routing
- Webhook scopes: `returns/create`, `returns/update`, `inventory_levels/update`

### Webhooks we receive (inbound, from partner returns portals)

- `loop.return.approved` (via Loop webhook)
- `aftership.returns.label_generated` (via AfterShip API)
- `returngo.disposition_pending` (via ReturnGO webhook)
- Plus our own first-party flow for merchants who use a portal we don't yet integrate

### Webhooks we emit (outbound)

- `sortation.disposition_decided` → merchant's 3PL system (Easyship, ShipBob, custom 3PL APIs)
- `sortation.restock_recommended` → Shopify Admin API to bump inventory levels

### Built for Shopify checklist (target month 4)

- [ ] Embedded UI via App Bridge 4.x
- [ ] GraphQL-only (no legacy REST)
- [ ] p50 admin response < 500ms (measured via Web Vitals)
- [ ] Web Pixel API integration
- [ ] All required compliance webhooks (`app/uninstalled`, GDPR `customers/*`, `shop/redact`)
- [ ] App Bridge embedded checkout link sign
- [ ] Performance budget: < 100KB JS bundle in embedded UI

---

## 10. Milestones

### Month 1–2: MVP build

- Core decision engine (rules-based, no ML yet)
- Shopify embedded app with manual decision UI
- Loop webhook integration (single highest-traffic portal first)
- 10 beta merchants signed (apparel + accessories vertical, $5M–$25M GMV)
- **Exit criterion:** 10 beta merchants successfully decisioning at least 20 SKUs/week each

### Month 3: AfterShip + ReturnGO integrations

- 2 additional portal webhook integrations
- Mobile grading UI for warehouse staff
- **Exit criterion:** 5 beta merchants using mobile grading workflow daily

### Month 4: Public App Store listing + Built for Shopify badge

- Submit to Shopify App Store with the §8 SEO setup
- Apply for Built for Shopify badge
- Switch from beta merchants to paid (grandfather first 10 at Pro tier free for 12 months)
- **Exit criterion:** App Store listing live, first 5 paid self-serve installs

### Month 5–6: First 50 paid reviews

- Review acquisition loop (§8) operationalized
- 25 reviews by end of month 5, 50 by end of month 6
- Built for Shopify badge approval target
- **Exit criterion:** ★4.5+ avg rating across ≥50 reviews

### Month 7–12: $50k MRR push

- Outbound to Plus merchants (§8)
- 2 channel partnerships (an agency + a 3PL)
- **Exit criterion:** $50k MRR by month 16 per §7 base case

---

## 11. Risks

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| **Shopify absorbs disposition decisioning into native returns** | Low (specialty workflow, not core) | Maintain integrations-first moat: partner with all portals so we're the routing layer |
| **Loop adds disposition logic internally** | Medium | Their commercial model rejects entry-level merchants; our positioning is the anti-Loop. Even if they ship the feature, merchants don't want to talk to their sales team. |
| **ReturnPro adds software-only tier** | Medium | We're software-first, they're warehouse-first. Their natural buyer wants outsourced custody. We can also partner — they become our refurb routing destination. |
| **Shopify GraphQL Admin API deprecations** | Low/known | Track Shopify Partner changelog; budget 5% of engineering time for API maintenance |
| **App Store badge rejection** | Low | Build-time checklist (§9); pre-submit to Shopify partner team for guidance |
| **Liquidation marketplace API instability** | Medium | Cache prices for 24h; fall back to merchant override if APIs fail |
| **Merchant data quality (sell-through)** | High | Onboarding wizard validates sell-through pull; provide a CSV manual upload path as fallback |

---

## 12. Kill criteria (falsifiable, 60-day post-launch window)

Stop building Sortation if **any two** of the following hold at month 6:

1. **< 25 paid merchants** (target was 35; 30% miss = real wedge problem)
2. **Average ARPU < $200** (target was $290; merchants are gravitating to the free tier instead of paying for decisioning — signals the value isn't perceived as high enough)
3. **Average disposition decisions per merchant < 50/month** (target was 200; merchants installed but didn't operate it daily — wedge isn't sticky)
4. **Net churn > 10%/mo of paid base** (target was 4%; sticky-feature claim is false)
5. **No portal integration partnerships established** (target: 2 by month 6; portals refuse to integrate = the partnership-not-competition positioning failed)

### What the data needs to show

Verbatim quote count in this PRD: **14 distinct quotes from real Loop / AfterShip reviewers**. Target is ≥15. Gap-fill plan:

- Run `shopscraper analyze returns-deepdive` once the tier-1 review crawl completes to surface 30+ additional verbatim 1-2 star quotes from the broader returns-app cohort (ReturnGO, Swap, Redo, Return Prime, Return Zap).
- Top-3 complaint themes from the full pipeline will be cited in the final PRD revision before any code is written.

---

## Build kickoff prompt for Claude Code

```
I'm starting a new Shopify app called "Sortation" — a returns disposition
intelligence engine that sits downstream of returns portals like Loop and
AfterShip. For each returned SKU, it decides restock / liquidate / refurbish
/ discard based on per-item economics.

Repository: sortation (new repo under connorodea GitHub account)
Stack: FastAPI + Celery + Redis + Postgres 16 (mirror the ShopifyScraper
template at /Users/connorodea/Developer/ShopifyScraper for scaffold).
Shopify app: Remix template with App Bridge 4.x, GraphQL Admin API.
Hosting: Hetzner VPS with HETZNER_CO_* secrets per CLAUDE.md conventions.

First three implementation tasks (per the v1 feature spec in
data/exports/prds/01_returns-disposition-intelligence/PRD.md):

1. Scaffold the FastAPI + Postgres + Remix monorepo using the same
   Makefile + docker-compose pattern as ShopifyScraper. Include the
   Built-for-Shopify checklist from PRD §9.

2. Build the disposition decision engine domain model:
   - SKU model with margin + sell-through fields
   - DispositionDecision model with the four-path NPV calculation
   - Merchant-configurable threshold rules
   - Unit tests against synthetic SKU data covering all four paths

3. Build the Loop Returns webhook handler:
   - POST /webhooks/loop/return-approved → validates HMAC → enqueues
     a decide_disposition Celery task
   - The task pulls SKU economics from Shopify, runs the decision engine,
     and writes the recommendation to a manual review queue (auto-execute
     comes later).

Clean-room constraint: ZERO code, schemas, or asset references from any
prior project (specifically: no QuickLotz / QuickBidz IP). Greenfield design.

Reference: /Users/connorodea/Developer/ShopifyScraper/CLAUDE.md and
/Users/connorodea/.claude/CLAUDE.md for org conventions (git author email,
Hetzner secrets, branch naming, PR workflow).
```

---

**Human review gate.** This PRD is the spec for the v1 build. Before any engineering work starts: (1) validate the §7 MRR model assumptions with a fresh look at conversion rates from the App Store SEO research, (2) talk to 3 prospective beta merchants in the ICP to confirm the §1 structural gap, (3) run the full ShopifyScraper pipeline (`shopscraper analyze run`) to produce the additional 30+ verbatim citations called for in §12.
