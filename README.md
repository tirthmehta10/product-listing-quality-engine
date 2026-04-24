# Product Listing Quality Engine

Audit ecommerce product listings, score them on a 100-point scale, and get explainable, actionable fixes. Built for Shopify stores with a deterministic rule engine — no LLM black boxes in the scoring path.

## What It Does

- **Scores** any product 0–100 across 5 quality dimensions with a letter grade (A–F)
- **Explains** every deduction with evidence — what failed and why
- **Integrates** with Shopify via the Admin GraphQL bulk API to score your entire catalog
- **Analyzes** any live product URL and scores it in seconds
- **Suggests** safe AI-generated fixes for SEO title, meta description, tags, alt text, and category
- **Rewrites** product titles, descriptions, and SEO fields with streaming AI
- **Exports** scores and suggestions to CSV or JSON for team review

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
- An Anthropic API key (for URL analysis and AI rewrite)
- An OpenAI API key — optional, enables AI-generated suggestions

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

Open `.env` and fill in your credentials. At minimum set `ANTHROPIC_API_KEY`. Shopify fields are only needed for the Shopify bulk integration.

**4. Train the ML priority model (first run only)**

```powershell
python -m app.ml.train_model
```

This trains a lightweight model that predicts which products will have the biggest score improvement after fixes. Takes under 10 seconds.

**5. Start the server**

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

**6. Open the dashboard**

```
http://127.0.0.1:8010
```

## API Documentation

Interactive docs with try-it-out for every endpoint:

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

**Dashboard & AI**
- `GET /` — web dashboard with demo products
- `POST /api/analyze-url` — extract and score a product from any live URL
- `POST /api/crawl-store` — crawl a store and score all products
- `POST /api/rewrite/{product_id}` — streaming AI product rewrite
- `POST /suggestions/review-export` — export AI suggestions for human review

**Exports**
- `GET /exports` — list all export files
- `GET /exports/{filename}` — download an export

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
  scoring/      # 27-rule deterministic scoring engine
  rules/        # YAML rule definitions
  integrations/ # Shopify GraphQL client and store crawler
  ai/           # Suggestion generator and product rewriter
  ml/           # Priority scoring model
  services/     # Exporters and audit log
  utils/        # Text utilities
data/
  raw/          # Downloaded Shopify JSONL files
  normalized/   # Normalized product JSON
  exports/      # CSV/JSON score exports
models/         # Trained ML model (priority_model.pkl)
```

## Environment Variables

Copy `.env.example` to `.env`. Never commit `.env` — it is excluded by `.gitignore`.

| Variable | Required | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | Yes (for URL analysis and rewrite) | Anthropic API key |
| `ANTHROPIC_MODEL` | No | Defaults to `claude-haiku-4-5-20251001` |
| `SHOPIFY_SHOP_DOMAIN` | Yes (for Shopify integration) | e.g. `your-store.myshopify.com` |
| `SHOPIFY_ADMIN_ACCESS_TOKEN` | Yes (for Shopify integration) | Admin API token from a custom app |
| `SHOPIFY_API_VERSION` | No | Defaults to `2026-01` |
| `OPENAI_API_KEY` | No | Enables AI-generated suggestions |
| `OPENAI_MODEL` | No | Defaults to `gpt-4o` |
| `EXPORT_DIR` | No | Defaults to `data/exports` |
| `AUDIT_LOG_PATH` | No | Defaults to `data/normalized/scoring_events.jsonl` |
