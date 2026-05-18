---
title: Catalize
emoji: 🛒
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Audit any ecommerce product listing in 30 seconds — 0–100 score, exact issues, AI-powered rewrites.
---

<h1 align="center">Catalize</h1>

<p align="center">
  <b>Paste any product URL → get a 0–100 quality score, the exact issues hurting conversion, and AI-powered GEO/AIO rewrites — in under 30 seconds.</b>
</p>

<p align="center">
  <a href="https://huggingface.co/spaces/tirthmehta10/catalize"><img alt="Hugging Face Space" src="https://img.shields.io/badge/🤗%20Live%20Demo-Hugging%20Face%20Space-FFD21F?style=for-the-badge"></a>
  <a href="#quick-start"><img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white"></a>
  <a href="#deploy-your-own-copy-free"><img alt="Deploy" src="https://img.shields.io/badge/Deploy-Free-22c55e?style=for-the-badge"></a>
  <a href="https://github.com/tirthmehta10/product-listing-quality-engine/blob/main/LICENSE"><img alt="License" src="https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge"></a>
</p>

<p align="center">
  <i>Built for ecommerce founders, growth teams, and SEO consultants who need to know — within seconds — whether a product page is actually ready to sell.</i>
</p>

---

## Why this exists

Most online stores lose money to listings that look fine but are quietly broken:

- A missing alt-text that tanks image SEO
- A 12-word description that won't get cited by ChatGPT or Perplexity
- A missing structured-data field that makes the product invisible to Google Shopping
- A blank SEO title that costs 30% of organic clicks

A team-of-one founder shouldn't need a $20k SEO audit to find these. **Catalize** runs the same checks an enterprise team would, against any live product URL, in seconds — and explains every deduction.

---

## What it does

- 🔍 **Crawls** any public ecommerce store — Shopify, WooCommerce, Magento, BigCommerce — no API key required
- 📊 **Scores** every product 0–100 across **5 quality dimensions** with a letter grade (A–F)
- 🧠 **Explains** every deduction with evidence — what failed, what the rule was, why it matters
- 🛠 **Builds** a prioritized Catalog Fix Plan — worst products, top issues, quick wins
- ✨ **Rewrites** product titles, descriptions, SEO fields, and alt text with streaming AI (GEO/AIO-aware)
- 📤 **Exports** scores and suggestions to CSV / XLSX / JSON for handoff to copywriters or VAs
- 🔌 **Integrates** with Shopify's Admin GraphQL bulk API for stores that want direct catalog sync

### Score dimensions

| Dimension | Weight | What it covers |
|---|---|---|
| Integrity & Compliance | 30 | Title, price, variants, inventory, duplicate SKUs |
| Attribute Completeness | 25 | Vendor, category, SKU coverage |
| Decision Support Content | 20 | Description quality, specs, title length |
| Visual Quality | 15 | Image count, alt text coverage |
| Discoverability Readiness | 10 | Tags, SEO title, SEO description |

Grades: **A** (90–100) · **B** (75–89) · **C** (60–74) · **D** (45–59) · **F** (below 45)

---

## Try the live demo

👉 **[catalize on Hugging Face Spaces](https://huggingface.co/spaces/tirthmehta10/catalize)**

Paste a single product URL for an instant audit, or paste a store homepage to auto-discover and batch-score a sample of products.

---

## Quick start (local)

```bash
git clone https://github.com/tirthmehta10/product-listing-quality-engine.git
cd product-listing-quality-engine
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # then edit .env
uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Open <http://127.0.0.1:8010> and try the dashboard. Set `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` in `.env` to unlock AI rewrites and suggestions — the deterministic scorer works without any key.

---

## Deploy your own copy (free)

This repo is set up to deploy **as a free Docker Space on Hugging Face** — no credit card, no idle-spindown surprises, embeddable in a LinkedIn post.

1. Create a new Space at <https://huggingface.co/new-space> — choose **Docker** as the SDK.
2. Push this repo's contents to the Space's git remote:
   ```bash
   git remote add space https://huggingface.co/spaces/<your-username>/catalize
   git push space main
   ```
3. In the Space's **Settings → Variables and secrets**, add:
   - `OPENAI_API_KEY` (or `ANTHROPIC_API_KEY`) — for AI rewrites and suggestions
   - `AI_DAILY_BUDGET_USD=1` — keep your wallet safe
4. Wait for the build to finish. Your live URL is `https://huggingface.co/spaces/<your-username>/catalize`.

The Dockerfile listens on port `7860` (HF default). The same image runs on Render, Fly.io, or Cloud Run if you outgrow Spaces.

---

## API endpoints

**Public audit & dashboard**
- `GET /` — web dashboard with demo products
- `GET /health` — health check
- `POST /api/analyze-url` — extract and score a product from any live URL
- `POST /api/crawl-store` — crawl a store and score discovered products
- `POST /api/audit/finalize` — build a prioritized Catalog Fix Plan + CSV/XLSX exports
- `POST /api/rewrite/{product_id}` — streaming AI rewrite

**Scoring**
- `POST /score-product` — score a single product (JSON in, score out)
- `POST /score-products` — bulk score with optional CSV/JSON export

**Shopify integration (optional)**
- `POST /shopify/products/bulk/start` — kick off a Shopify bulk operation
- `GET /shopify/products/bulk/status` — poll operation status
- `POST /shopify/products/bulk/import` — download, normalize, score
- `POST /shopify/products/bulk/run` — start + wait + score in one request

**Exports**
- `GET /exports` — list export files for your session
- `GET /exports/{filename}` — download an export

To browse the full OpenAPI docs locally, set `ENABLE_API_DOCS=true` in `.env`.

---

## Project structure

```
app/
  api/           # FastAPI routes and the public dashboard
  core/          # Config, logging, rate limiting
  models/        # Pydantic schemas
  scoring/       # 27-rule deterministic scoring engine + priority formula
  rules/         # YAML rule definitions (universal + per-category)
  integrations/  # Shopify GraphQL client and public store crawler
  ai/            # AI suggestion generator + streaming rewriter
  services/      # Exporters, audit log, SQLite product cache, fix plan
data/            # Raw, normalized, and exported product data (gitignored)
tests/           # Unit tests
```

## Environment variables

Copy `.env.example` to `.env` and fill what you need. **Never commit `.env`** — it's excluded by `.gitignore`.

| Variable | Required | Description |
|---|---|---|
| `ENABLE_API_DOCS` | No | Defaults to `false`; set `true` locally to expose `/docs` and `/redoc` |
| `AI_PROVIDER` | No | `anthropic` (default) or `openai`; the other is used as fallback |
| `OPENAI_API_KEY` | One AI key recommended | Backend-owned OpenAI key for suggestions and AI rewrites |
| `ANTHROPIC_API_KEY` | One AI key recommended | Backend-owned Anthropic key (primary in the demo) |
| `AI_DAILY_BUDGET_USD` | No | Hard daily ceiling on AI spend. Defaults to `1.0`. Past the cap, AI endpoints return 429 until UTC midnight |
| `SHOPIFY_SHOP_DOMAIN` | For Shopify | e.g. `your-store.myshopify.com` |
| `SHOPIFY_ADMIN_ACCESS_TOKEN` | For Shopify | Admin API token from a custom app (`read_products`, `read_inventory`) |
| `SHOPIFY_API_VERSION` | No | Defaults to `2026-01` |
| `EXPORT_DIR` | No | Defaults to `data/exports` |

## Tests

```bash
python -m pytest -q
```

## Roadmap

- [ ] Stripe/Lemon Squeezy paywall for "team" multi-store audits
- [ ] Slack bot — `/audit <store-url>` posts a fix plan back to the channel
- [ ] Webhook on Shopify product update → auto re-score
- [ ] Per-niche rule packs (apparel, beauty, electronics, home) — already started in `app/rules/category/`

## License

MIT — see [LICENSE](LICENSE).

---

<p align="center">
  <sub>Built by <a href="https://github.com/tirthmehta10">@tirthmehta10</a> · Issues and PRs welcome.</sub>
</p>
