#!/usr/bin/env bash
# Run the ShopifyScraper pipeline end-to-end.
#
# What this does:
#   1. Starts Colima (the Docker VM) if it isn't already running
#   2. Starts Postgres + Redis via docker-compose
#   3. Applies the Alembic migration to create the schema
#   4. Runs sitemap discovery (~30s — pulls all 21,603 EN app handles
#      + 161 categories)
#   5. Runs a FOCUSED tier-1 metadata crawl on the 27 returns apps that
#      were verified live (the apps you'll actually want PRD evidence
#      from for the returns thesis) — ~5 min at 2-4s per request
#   6. Scrapes reviews for the top 5 returns incumbents (capped at 3
#      pages per phase — 1-star, 2-star, all — so this finishes in
#      ~10 minutes rather than hours)
#   7. Runs phase-2 analysis with --no-label (skips Claude API; clusters
#      are inspected but not LLM-labeled. Add ANTHROPIC_API_KEY + drop
#      --no-label for full labeling.)
#   8. Renders the returns-deepdive thesis-gate CSV
#
# Total runtime: ~20-30 minutes from a cold start. The full 21k-app
# tier-4 crawl is intentionally NOT triggered here — that's a 12-24h
# operation; kick it off separately on the VPS overnight.
#
# Usage from the project root:
#   bash scripts/run_pipeline.sh
#
# Or system-wide:
#   shopscraper-pipeline       (after `ln -s` this script to /opt/homebrew/bin)

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_ROOT}"

# Pretty-printing helpers (no external deps)
RESET=$'\033[0m'
BOLD=$'\033[1m'
DIM=$'\033[2m'
TEAL=$'\033[38;5;79m'
GREEN=$'\033[32m'
YELLOW=$'\033[33m'

step() {
  echo
  echo "${BOLD}${TEAL}━━ $1${RESET}"
}

ok() {
  echo "${GREEN}✔${RESET} $1"
}

warn() {
  echo "${YELLOW}!${RESET} $1"
}

# ---------------------------------------------------------------------------
# 1. Colima
# ---------------------------------------------------------------------------

step "1/8  Boot Docker (Colima)"
if ! command -v colima >/dev/null 2>&1; then
  warn "colima not installed. Install with: brew install colima"
  exit 1
fi

if colima status >/dev/null 2>&1; then
  ok "Colima already running"
else
  echo "${DIM}Starting Colima (this takes ~30s the first time)...${RESET}"
  colima start
  ok "Colima started"
fi

# ---------------------------------------------------------------------------
# 2. Postgres + Redis
# ---------------------------------------------------------------------------

step "2/8  Start Postgres + Redis"
if [[ ! -f .env ]]; then
  echo "${DIM}Writing .env from .env.example${RESET}"
  cp .env.example .env
fi

docker compose up -d postgres redis
echo "${DIM}Waiting for postgres health check...${RESET}"
for _ in {1..30}; do
  if docker compose exec -T postgres pg_isready -U appscope -d appscope >/dev/null 2>&1; then
    ok "Postgres ready"
    break
  fi
  sleep 1
done

# ---------------------------------------------------------------------------
# 3. Migrations
# ---------------------------------------------------------------------------

step "3/8  Apply database migrations"
.venv/bin/alembic upgrade head
ok "Schema at head"

# ---------------------------------------------------------------------------
# 4. Sitemap discovery
# ---------------------------------------------------------------------------

step "4/8  Discover apps (sitemap → 21,603 handles + 161 categories)"
.venv/bin/shopscraper scrape discover
ok "Discovery complete"

# ---------------------------------------------------------------------------
# 5. Listings for 10 returns incumbents
# ---------------------------------------------------------------------------

step "5/8  Scrape listings for 10 returns incumbents (~5 min at 2-4s/req)"
.venv/bin/shopscraper scrape scrape-catalog \
  --sample loop-returns \
  --sample returns-center-by-aftership \
  --sample returngo \
  --sample swap-shipping-returns \
  --sample return-prime \
  --sample redo \
  --sample returnzap \
  --sample easyreturns-1 \
  --sample omega-returns-drive \
  --sample parcel-panel-returns-exchanges
ok "Returns incumbents scraped"

# ---------------------------------------------------------------------------
# 6. Reviews for the top 5 (focused — 3 pages per phase)
# ---------------------------------------------------------------------------

step "6/8  Scrape reviews for top 5 returns apps (capped at 3 pages/phase)"
for HANDLE in loop-returns returns-center-by-aftership returngo swap-shipping-returns return-prime; do
  echo "${DIM}-> $HANDLE${RESET}"
  .venv/bin/shopscraper scrape scrape-reviews "$HANDLE" --max-pages 3 || warn "reviews scrape failed for $HANDLE (continuing)"
done
ok "Reviews scraped"

# ---------------------------------------------------------------------------
# 7. Phase-2 analysis
# ---------------------------------------------------------------------------

step "7/8  Run phase-2 analysis (metrics + complaint clustering, no LLM)"
.venv/bin/shopscraper analyze returns-deepdive --no-label
ok "Analysis complete"

# ---------------------------------------------------------------------------
# 8. Surface the artifacts
# ---------------------------------------------------------------------------

step "8/8  Results"
echo "Exports:"
ls -lh data/exports/*.csv 2>/dev/null | awk '{print "  " $9 " (" $5 ")"}'
ls -lh data/exports/*.parquet 2>/dev/null | awk '{print "  " $9 " (" $5 ")"}'

echo
echo "${BOLD}${TEAL}━━ Next steps${RESET}"
echo "  Inspect: open data/exports/returns_deepdive.csv"
echo "  For the full 21k-app crawl (12-24h, run on VPS):"
echo "    ${DIM}shopscraper scrape scrape-catalog${RESET}"
echo "    ${DIM}shopscraper scrape scrape-tier-1${RESET}"
echo "  For PRD generation (requires ANTHROPIC_API_KEY):"
echo "    ${DIM}shopscraper prds generate${RESET}"
echo
ok "Pipeline complete"
