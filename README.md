# Catalog Quality Agent

Audit ecommerce product listings, score them on a 100-point scale, and get explainable, actionable fixes. V2 is built around a public store crawler: merchants can paste a store URL, get a product-by-product fix plan, and avoid sharing Shopify or model-provider API keys.

## What It Does

- **Scores** any product 0–100 across 5 quality dimensions with a letter grade (A–F)
- **Explains** every deduction with evidence — what failed and why
- **Crawls** public ecommerce stores and discovers product pages without store access
- **Analyzes** any live product URL and scores it in seconds
- **Builds** a prioritized Catalog Fix Plan with worst products, top issues, and quick wins
- **Integrates** with Shopify via the Admin GraphQL bulk API when direct catalog sync is needed
- **Suggests** safe AI-generated fixes for SEO title, meta description, tags, alt text, and category
- **Rewrites** product titles, descriptions, and SEO fields with streaming AI
- **Exports** scores and suggestions to CSV, XLSX, or JSON for team review

## Score Dimensions

| Dimension | Weight | What It Covers |
|---|---|---|
| Integrity & Compliance | 30 | Title, price, variants, inventory, duplicate SKUs |
| Attribute Completeness | 25 | Vendor, category, SKU coverage |
| Decision Support Content | 20 | Description quality, specs, title length |
| Visual Quality | 15 | Image count, alt text coverage |
| Discoverability Readiness | 10 | Tags, SEO title, SEO description |

Grades: **A** (90–100) · **B** (75–89) · **C** (60–74) · **D** (45–59) · **F** (below 45)

## Requirements

- Python 3.10 or higher
- A Shopify custom app with `read_products` and `read_inventory` scopes (for Shopify integration)
- An OpenAI API key for backend-owned v2 public audits and AI suggestions
- An Anthropic API key is optional as a fallback and for the current streaming rewrite panel

## Quick Start

**1. Clone and create a virtual environment**

```powershell
git clone https://github.com/your-username/product-listing-quality-engine.git
cd product-listing-quality-engine
python -m venv venv
.\venv\Scripts\activate
```

**2. Install dependencies**

```powershell
pip install -r requirements.txt
```

**3. Configure environment**

```powershell
Copy-Item .env.example .env
```

Open `.env` and set `OPENAI_API_KEY`. Users of the app should not provide their own model-provider keys. Shopify fields are only needed for the optional Shopify bulk integration.

**4. Start the server**

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

**5. Open the dashboard**

```
http://127.0.0.1:8010
```

## API Documentation

Interactive docs are disabled by default for the market-facing app. Enable them only for local development:

```powershell
$env:ENABLE_API_DOCS="true"
```

- **Swagger UI:** `http://127.0.0.1:8010/docs`
- **ReDoc:** `http://127.0.0.1:8010/redoc`

## API Endpoints

**Scoring**
- `GET /health` — health check
- `POST /score-product` — score a single product
- `POST /score-products` — bulk score with optional CSV/JSON export

**Shopify Integration**
- `POST /shopify/products/bulk/start` — kick off a Shopify bulk operation
- `GET /shopify/products/bulk/status?operation_id=...` — poll operation status
- `POST /shopify/products/bulk/import` — download, normalize, and score a completed operation
- `POST /shopify/products/bulk/run` — start + wait + score in one request (recommended for smaller stores)

**Dashboard, Public Audit & AI**
- `GET /` — web dashboard with demo products
- `POST /api/analyze-url` — extract and score a product from any live URL
- `POST /api/crawl-store` — crawl a store and score all products
- `POST /api/audit/finalize` — create a prioritized Catalog Fix Plan and CSV/XLSX exports
- `POST /api/rewrite/{product_id}` — streaming AI product rewrite
- `POST /suggestions/review-export` — export AI suggestions for human review

**Exports**
- `GET /exports` — list all export files
- `GET /exports/{filename}` — download an export

## Deploy

The recommended beta deployment is Render using the included `Dockerfile` and `render.yaml`.

1. Push this repo to GitHub.
2. In Render, create a new Blueprint from the repo.
3. When Render asks for secrets, add `OPENAI_API_KEY`.
4. Keep `ENABLE_API_DOCS=false` for the public app.
5. After deploy, open the generated `onrender.com` URL and test `/health`.

The Blueprint attaches a small persistent disk at `/app/data` so exports, audit logs, and the local cache survive deploys. For heavier production use, move product cache/audit runs from SQLite to Postgres and run crawls in a background worker.

Vercel is not the recommended host for this version. It can run Python functions, but this app is a stateful FastAPI service with public crawling, streaming responses, generated exports, and data files. A container web service is a cleaner fit.

## Score a Product via API

`POST /score-product`

```json
{
  "id": "gid://shopify/Product/1",
  "title": "Cotton T-Shirt",
  "description": "Soft 100% organic cotton crew neck t-shirt. Weight: 180g. Sizes S–XXL.",
  "vendor": "Acme",
  "product_type": "Apparel",
  "category": "Shirts",
  "tags": ["cotton", "shirt", "organic"],
  "seo_title": "Organic Cotton Crew Neck T-Shirt | Acme",
  "seo_description": "Shop Acme soft organic cotton t-shirt. Sizes S-XXL. Free shipping over $50.",
  "images": [
    {
      "url": "https://example.com/tshirt.jpg",
      "alt_text": "Acme organic cotton crew neck t-shirt in white"
    }
  ],
  "variants": [
    {
      "id": "gid://shopify/ProductVariant/1",
      "sku": "TSHIRT-WHT-M",
      "price": 24.99,
      "inventory_quantity": 12,
      "option_values": ["White", "M"]
    }
  ],
  "structured_data": {
    "@type": "Product"
  }
}
```

## Shopify Bulk Scoring

Score your entire Shopify catalog in one command. Fill in `SHOPIFY_SHOP_DOMAIN` and `SHOPIFY_ADMIN_ACCESS_TOKEN` in `.env` first.

Start, wait, normalize, score, and export in one request:

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8010/shopify/products/bulk/run `
  -ContentType "application/json" `
  -Body '{"poll_seconds":10,"max_wait_seconds":600,"export_format":"csv","include_scores":true}'
```

Or run each step manually:

```powershell
# Step 1: start bulk operation
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8010/shopify/products/bulk/start

# Step 2: poll until COMPLETED
Invoke-RestMethod -Uri "http://127.0.0.1:8010/shopify/products/bulk/status?operation_id=gid://shopify/BulkOperation/YOUR_ID"

# Step 3: import, normalize, score, and export
Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8010/shopify/products/bulk/import `
  -ContentType "application/json" `
  -Body '{"operation_id":"gid://shopify/BulkOperation/YOUR_ID","export_format":"csv","include_scores":true}'
```

Raw JSONL is saved to `data/raw/`, normalized products to `data/normalized/`, score exports to `data/exports/`.

## Project Structure

```
app/
  api/          # FastAPI routes and dashboard
  core/         # Config and logging
  models/       # Pydantic schemas
  scoring/      # 27-rule deterministic scoring engine + priority formula
  rules/        # YAML rule definitions
  integrations/ # Shopify GraphQL client and store crawler
  ai/           # Suggestion generator and product rewriter
  services/     # Exporters, audit log, SQLite product cache
  utils/        # Text utilities
data/
  raw/          # Downloaded Shopify JSONL files
  normalized/   # Normalized product JSON
  exports/      # CSV/XLSX/JSON score exports
  cache.db      # SQLite cache (auto-created, git-ignored)
```

## Environment Variables

Copy `.env.example` to `.env`. Never commit `.env` — it is excluded by `.gitignore`.

| Variable | Required | Description |
|---|---|---|
| `ENABLE_API_DOCS` | No | Defaults to `false`; set `true` locally to expose `/docs`, `/redoc`, and `/openapi.json` |
| `AI_PROVIDER` | No | Defaults to `openai`; falls back to Anthropic if configured |
| `OPENAI_API_KEY` | Yes (for v2 audits and suggestions) | Backend-owned OpenAI API key |
| `OPENAI_MODEL` | No | Defaults to `gpt-5-mini` |
| `ANTHROPIC_API_KEY` | No | Optional fallback and current streaming rewrite key |
| `ANTHROPIC_MODEL` | No | Defaults to `claude-haiku-4-5-20251001` |
| `SHOPIFY_SHOP_DOMAIN` | Yes (for Shopify integration) | e.g. `your-store.myshopify.com` |
| `SHOPIFY_ADMIN_ACCESS_TOKEN` | Yes (for Shopify integration) | Admin API token from a custom app |
| `SHOPIFY_API_VERSION` | No | Defaults to `2026-01` |
| `EXPORT_DIR` | No | Defaults to `data/exports` |
| `AUDIT_LOG_PATH` | No | Defaults to `data/normalized/scoring_events.jsonl` |
