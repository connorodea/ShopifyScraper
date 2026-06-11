# ShopifyScraper — Shopify App Store intel pipeline

> Codename **AppScope**. Three-phase pipeline that scrapes every Shopify App
> Store listing, scores market opportunities from the dataset, and
> auto-generates PRDs for the top buildable openings.

Three-phase pipeline driven by `shopify-app-intel-spec.json`:

1. **Scrape** every Shopify App Store listing + its full review history.
2. **Score** market opportunities (saturation, incumbent weakness, complaint clusters).
3. **Generate PRDs** for the top opportunities so we can build competing apps.

Primary thesis under test: returns / post-purchase / disposition.

## Stack

| Layer | Tech |
| --- | --- |
| API | FastAPI (uvicorn) |
| Workers | Celery |
| Broker | Redis |
| DB | PostgreSQL 16 + SQLAlchemy 2.x (async) + Alembic |
| Scraping | httpx (HTTP/2), selectolax, playwright (fallback) |
| Analysis | pandas, scikit-learn, sentence-transformers, HDBSCAN |
| LLM | Anthropic SDK (claude-sonnet-4) |

## Layout

```
apps/
  api/        FastAPI — status, query, exports
  scraper/    Celery tasks + scraping logic
  analysis/   Scoring, clustering, opportunity ranking
  prdgen/     PRD generation from opportunity clusters
db/
  base.py     SQLAlchemy declarative base
  models.py   All ORM models (phase-1 + phase-2)
  migrations/ Alembic
data/
  raw/        Cached raw HTML (gitignored)
  exports/    CSV/parquet exports + generated PRDs
docker-compose.yml
Makefile
```

## Quick start

```bash
make env             # writes .env from .env.example
make install         # creates .venv, installs deps
make install-cli     # symlinks `shopscraper` into /opt/homebrew/bin (one-time)
make up              # starts postgres + redis
make migrate         # applies initial schema
make test            # full test suite
```

## `shopscraper` system-wide CLI

After `make install-cli`, the whole pipeline is reachable from anywhere:

```bash
shopscraper scrape discover                       # sitemap → apps + categories
shopscraper scrape scrape-listing loop-returns    # one listing
shopscraper scrape scrape-catalog --limit 100     # tier-4 metadata
shopscraper scrape scrape-reviews loop-returns    # 1-star → 2-star → all
shopscraper scrape scrape-tier-1 --limit 10       # tier-1 reviews

shopscraper analyze metrics                       # app + category metrics
shopscraper analyze returns-deepdive              # thesis gate
shopscraper analyze run                           # full phase-2
shopscraper analyze score                         # rerank after scoring.yaml edit

shopscraper prds list-opportunities               # dry-run preview
shopscraper prds generate                         # top-5 PRDs to disk
```

The wrapper at `scripts/shopscraper` activates the project venv, so deps stay
isolated. Set `SHOPSCRAPER_HOME=...` to point it at a non-default repo location.

Run the FastAPI dev server:

```bash
make api
curl localhost:8000/healthz
curl localhost:8000/readyz   # checks DB connectivity
```

Or run the whole stack in docker:

```bash
make up-app
make logs
```

## Pipeline commands (wired in later steps)

| Command | Step |
| --- | --- |
| `make scrape-catalog` | step 2-3: discover + scrape all listing metadata |
| `make scrape-reviews` | step 3: tier-1 reviews first, then tiers 2-3 |
| `make analyze` | step 4-5: metrics, complaint clusters, exports |
| `make prds` | step 6: generate top-N PRDs (human review gate) |

## Execution order (from spec)

1. Scaffold repo, docker-compose, Alembic, models, Makefile. **← this step**
2. Build `discover_apps` + listing parser with fixture tests. Run tier-4 metadata crawl.
3. Build review scraper with resume/dedupe. Run tier-1 first.
4. Build phase-2 metrics + complaint mining. Produce `returns_deepdive.csv` early.
5. Build opportunity scoring + exports.
6. Build PRD generator. Generate top 5 PRDs. **Stop for human review.**
7. Do not begin building any app until a PRD is approved.

## Global rules

- Polite scraping: 1 request / 2-4s with jitter per worker, max 2 concurrent workers.
- Only public, unauthenticated pages.
- Every scrape run is resumable (cursor state in `scrape_state`).
- Raw HTML cached to `data/raw/` keyed by URL hash + date.
- All selectors live in `selectors.py` so DOM changes are a one-file fix.
- Idempotent upserts (`ON CONFLICT DO UPDATE` on natural keys).
- Structured JSON logging.
