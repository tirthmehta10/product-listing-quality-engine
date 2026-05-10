"""
Store product URL discovery — platform-agnostic.

Supported strategies per platform:
  Shopify       -> products.json (paginated)
  WooCommerce   -> /wp-sitemap-posts-product-*.xml, /shop/ + /page/N/
  Magento       -> sitemap_product_*.xml, /catalog/category/ pages
  BigCommerce   -> sitemap.xml, category pages
  PrestaShop    -> sitemap.xml (.html suffix products)
  OpenCart      -> ?route=product/product URLs in HTML
  Generic       -> sitemap.xml, context-aware HTML extraction, pagination
"""

import re
from urllib.parse import parse_qs, urlparse, urlunparse

import httpx

from app.integrations.crawler.http import CrawlerConfig, RateLimiter, make_client

FETCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _default_discovery_config() -> CrawlerConfig:
    return CrawlerConfig(
        user_agent=FETCH_HEADERS["User-Agent"],
        timeout_seconds=15.0,
        max_retries=1,
        retry_backoff_seconds=1.0,
        requests_per_second=0.0,
        respect_robots_txt=False,
    )

# ── URL patterns ──────────────────────────────────────────────────────────────

# Matches product-page paths across common platforms:
#   /products/name        Shopify
#   /product/name/        WooCommerce
#   /item/name            various
#   /listing/123/name     Etsy-style
#   /dp/ASIN              Amazon-style
#   /p/slug or /p/123     generic
#   /goods/name           AliExpress-style
#   /buy/name             various
#   /detail/name or /details/name
#   /catalog/product/...  Magento
PRODUCT_PATTERN = re.compile(
    r"/(?:product[s]?|item[s]?|listing[s]?|goods|dp|p|buy|detail[s]?|catalog/product)"
    r"/[^/?&#\s\"'<>]+",
    re.IGNORECASE,
)

# Magento / PrestaShop: slug ending in .html that is NOT a nav/info page
HTML_PRODUCT_PATTERN = re.compile(
    r"/[a-zA-Z0-9][a-zA-Z0-9_-]{3,}/[a-zA-Z0-9][a-zA-Z0-9_%-]{3,}\.html",
    re.IGNORECASE,
)

# OpenCart: ?route=product/product
QUERYPARAM_PRODUCT_RE = re.compile(
    r"[?&](?:product_id|pid|item_id|p_id)=\d+", re.IGNORECASE
)

# Collection / category listing pages
COLLECTION_PATTERN = re.compile(
    r"/(?:collection[s]?|categor(?:y|ies)|product-categor(?:y|ies)|"
    r"shop|catalog(?:/category)?|department[s]?|browse|c|section[s]?|"
    r"range[s]?|aisle[s]?)(?:/[a-zA-Z0-9_%-]*)?$",
    re.IGNORECASE,
)

# CSS-class fragments that indicate a product card container
PRODUCT_CARD_CLASS_RE = re.compile(
    r'class=["\'][^"\']*\b(?:product|item|listing|card|goods|tile|thumb)[^"\']*["\']',
    re.IGNORECASE,
)

# Price text nearby a link — used to boost confidence
PRICE_RE = re.compile(r"[\$\£\€\¥\₹]\s*\d+|[\d,]+\s*(?:USD|EUR|GBP|INR|AUD|CAD)", re.IGNORECASE)


# ── URL helpers ───────────────────────────────────────────────────────────────

def _normalize_url(url: str) -> str:
    p = urlparse(url)
    return urlunparse(("https", p.netloc.lower(), p.path.rstrip("/") or "/", "", "", ""))


def _resolve_href(href: str, origin: str) -> str | None:
    if href.startswith("http"):
        return href.split("?")[0].rstrip("/")
    if href.startswith("/"):
        return f"{origin}{href.split('?')[0].rstrip('/')}"
    return None


def _resolve_href_keep_query(href: str, origin: str) -> str | None:
    """Like _resolve_href but preserves the query string (needed for OpenCart-style URLs)."""
    if href.startswith("http"):
        return href.rstrip("/")
    if href.startswith("/"):
        return f"{origin}{href.rstrip('/')}"
    return None


def _dedupe(urls: list[str], seen: set[str]) -> list[str]:
    result = []
    for url in urls:
        norm = _normalize_url(url)
        if norm not in seen:
            seen.add(norm)
            result.append(url)
    return result


# ── Platform detection ────────────────────────────────────────────────────────

def _detect_platform(html: str) -> str:
    """Return a platform hint from page HTML."""
    lower = html[:8000]
    if re.search(r"Shopify\.shop|cdn\.shopify\.com|myshopify\.com", lower):
        return "shopify"
    if re.search(r'content=["\']WooCommerce|woocommerce|wc-product', lower, re.IGNORECASE):
        return "woocommerce"
    if re.search(r'Magento|mage/|Mage\.Cookies|var BLANK_URL', lower, re.IGNORECASE):
        return "magento"
    if re.search(r'BigCommerce|data-cart-itemid|stencil', lower, re.IGNORECASE):
        return "bigcommerce"
    if re.search(r'PrestaShop|id_product|prestashop', lower, re.IGNORECASE):
        return "prestashop"
    if re.search(r'OpenCart|route=product/product', lower, re.IGNORECASE):
        return "opencart"
    if re.search(r'Wix\.com|wixstatic\.com', lower, re.IGNORECASE):
        return "wix"
    return "generic"


# ── Main entry point ──────────────────────────────────────────────────────────

async def find_product_urls(
    store_url: str,
    max_products: int = 20,
    config: CrawlerConfig | None = None,
    limiter: RateLimiter | None = None,
) -> list[str]:
    """
    Discover product page URLs from a store root.

    Tries in order:
      1. Shopify products.json (paginated)
      2. Platform-specific sitemaps (WooCommerce wp-sitemap, Magento, etc.)
      3. Standard sitemap.xml + sub-sitemaps
      4. HTML discovery: platform-aware catalog pages + pagination
    """
    parsed = urlparse(store_url)
    origin = f"https://{parsed.netloc.lower()}"
    seen: set[str] = set()

    cfg = config or _default_discovery_config()
    async with make_client(cfg) as client:

        # ── 1. Shopify products.json ──────────────────────────────────────────
        try:
            urls = await _fetch_shopify_products(client, origin, max_products)
            if urls:
                return _dedupe(urls, seen)[:max_products]
        except Exception:
            pass

        # Fetch homepage to detect platform and collect initial HTML
        homepage_html = ""
        try:
            resp = await client.get(store_url)
            if resp.status_code == 200:
                homepage_html = resp.text
        except Exception:
            pass

        platform = _detect_platform(homepage_html) if homepage_html else "generic"

        # ── 2. Platform-specific sitemaps ────────────────────────────────────
        sitemap_candidates = _platform_sitemap_candidates(origin, platform)
        for sitemap_url in sitemap_candidates:
            try:
                resp = await client.get(sitemap_url)
                if resp.status_code == 200:
                    urls = _extract_product_urls_from_sitemap(resp.text, origin, platform)
                    if urls:
                        return _dedupe(urls, seen)[:max_products]
            except Exception:
                pass

        # ── 3. Standard sitemap.xml ───────────────────────────────────────────
        try:
            resp = await client.get(f"{origin}/sitemap.xml")
            if resp.status_code == 200:
                urls = _extract_product_urls_from_sitemap(resp.text, origin, platform)
                sub_sitemaps = re.findall(
                    r"<loc>(https?://[^<]+(?:product|sitemap|post)[^<]*\.xml[^<]*)</loc>",
                    resp.text, re.IGNORECASE,
                )
                for sub_url in sub_sitemaps[:8]:
                    try:
                        sub = await client.get(sub_url)
                        urls.extend(_extract_product_urls_from_sitemap(sub.text, origin, platform))
                        if len(urls) >= max_products:
                            break
                    except Exception:
                        pass
                if urls:
                    return _dedupe(urls, seen)[:max_products]
        except Exception:
            pass

        # ── 4. HTML discovery ─────────────────────────────────────────────────
        try:
            urls = await _discover_via_html(
                client, store_url, origin, max_products, seen, platform, homepage_html
            )
            if urls:
                return urls[:max_products]
        except Exception:
            pass

    return []


# ── Shopify ───────────────────────────────────────────────────────────────────

async def _fetch_shopify_products(
    client: httpx.AsyncClient, origin: str, max_products: int
) -> list[str]:
    urls: list[str] = []
    per_page = min(250, max_products)
    page = 1
    while len(urls) < max_products:
        resp = await client.get(f"{origin}/products.json?limit={per_page}&page={page}")
        if resp.status_code != 200:
            break
        products = resp.json().get("products", [])
        if not products:
            break
        for p in products:
            if p.get("handle"):
                urls.append(f"{origin}/products/{p['handle']}")
            if len(urls) >= max_products:
                return urls
        if len(products) < per_page:
            break
        page += 1
    return urls


# ── Platform sitemap candidates ───────────────────────────────────────────────

def _platform_sitemap_candidates(origin: str, platform: str) -> list[str]:
    """Return platform-specific sitemap URLs to try before the generic sitemap."""
    if platform == "woocommerce":
        # WordPress generates numbered sitemaps per post type
        return [
            f"{origin}/wp-sitemap-posts-product-1.xml",
            f"{origin}/wp-sitemap-posts-product-2.xml",
            f"{origin}/product-sitemap.xml",
        ]
    if platform == "magento":
        return [
            f"{origin}/sitemap_product_1.xml",
            f"{origin}/sitemap.xml",
        ]
    if platform == "bigcommerce":
        return [f"{origin}/xmlsitemap.php"]
    if platform == "prestashop":
        return [f"{origin}/index.php?fc=module&module=gsitemap&controller=sitemap"]
    return []


# ── HTML discovery ────────────────────────────────────────────────────────────

async def _discover_via_html(
    client: httpx.AsyncClient,
    store_url: str,
    origin: str,
    max_products: int,
    seen: set[str],
    platform: str,
    homepage_html: str,
) -> list[str]:
    product_urls: list[str] = []
    col_visited: set[str] = set()

    html = homepage_html
    if not html:
        try:
            resp = await client.get(store_url)
            if resp.status_code != 200:
                return []
            html = resp.text
        except Exception:
            return []

    # Products directly on entry page
    for u in _extract_product_urls_from_html(html, origin, platform):
        norm = _normalize_url(u)
        if norm not in seen:
            seen.add(norm)
            product_urls.append(u)

    if len(product_urls) >= max_products:
        return product_urls[:max_products]

    # Collect catalog / listing pages to crawl
    collection_urls = _extract_collection_urls(html, origin, platform)

    # Platform-specific + universal fallback catalog pages
    fallbacks = _catalog_fallbacks(origin, platform)
    for f in fallbacks:
        if f not in collection_urls:
            collection_urls.append(f)

    for col_url in collection_urls[:10]:
        norm_col = _normalize_url(col_url)
        if norm_col in col_visited:
            continue
        col_visited.add(norm_col)

        current = col_url
        page_num = 0

        while len(product_urls) < max_products and page_num < 10:
            page_num += 1
            try:
                resp = await client.get(current)
                if resp.status_code != 200:
                    break
                page_html = resp.text
            except Exception:
                break

            added = 0
            for u in _extract_product_urls_from_html(page_html, origin, platform):
                norm = _normalize_url(u)
                if norm not in seen:
                    seen.add(norm)
                    product_urls.append(u)
                    added += 1

            if len(product_urls) >= max_products:
                break

            next_url = _find_next_page_url(page_html, current, origin)
            if not next_url or added == 0:
                break
            norm_next = _normalize_url(next_url)
            if norm_next in col_visited:
                break
            col_visited.add(norm_next)
            current = next_url

        if len(product_urls) >= max_products:
            break

    return product_urls[:max_products]


def _catalog_fallbacks(origin: str, platform: str) -> list[str]:
    """Known catalog page paths per platform to try when homepage has no product links."""
    common = [
        f"{origin}/shop",
        f"{origin}/store",
        f"{origin}/products",
        f"{origin}/collections/all",  # Shopify
        f"{origin}/catalog",
    ]
    if platform == "woocommerce":
        return [f"{origin}/shop", f"{origin}/product-category/uncategorized"] + common
    if platform == "magento":
        return [f"{origin}/catalog/category/view"] + common
    if platform == "bigcommerce":
        return [f"{origin}/all", f"{origin}/shop"] + common
    if platform == "prestashop":
        return [f"{origin}/en/", f"{origin}/fr/"] + common
    if platform == "opencart":
        return [f"{origin}/index.php?route=product/category"] + common
    if platform == "wix":
        return [f"{origin}/shop", f"{origin}/store/products"] + common
    return common


# ── Pagination ────────────────────────────────────────────────────────────────

def _find_next_page_url(html: str, current_url: str, origin: str) -> str | None:
    # 1. rel="next" canonical signal
    m = re.search(
        r'<(?:link|a)[^>]+rel=["\']next["\'][^>]*href=["\']([^"\']+)["\']',
        html, re.IGNORECASE,
    )
    if not m:
        m = re.search(
            r'href=["\']([^"\']+)["\'][^>]*rel=["\']next["\']',
            html, re.IGNORECASE,
        )
    if m:
        return _resolve_href(m.group(1), origin)

    parsed = urlparse(current_url)
    qs = parse_qs(parsed.query, keep_blank_values=True)

    # 2. ?page=N — increment
    if "page" in qs:
        cur_n = int(qs["page"][0])
        new_qs = {k: v[0] for k, v in qs.items()}
        new_qs["page"] = str(cur_n + 1)
        return urlunparse(parsed._replace(query="&".join(f"{k}={v}" for k, v in new_qs.items())))

    # 3. Highest ?page= link in HTML → use current+1
    page_hits = [int(m.group(1)) for m in re.finditer(r"[?&]page=(\d+)", html, re.IGNORECASE)]
    if page_hits:
        cur_n = int(parse_qs(parsed.query).get("page", ["1"])[0])
        if max(page_hits) > cur_n:
            base = current_url.split("?")[0]
            sep = "&" if "?" in current_url else "?"
            return f"{base}?page={cur_n + 1}"

    # 4. WooCommerce /page/N/ path
    m = re.search(r'href=["\']([^"\']+/page/(\d+)/[^"\']*)["\']', html, re.IGNORECASE)
    if m:
        next_n = int(m.group(2))
        wp_cur = re.search(r"/page/(\d+)/", current_url)
        cur_n = int(wp_cur.group(1)) if wp_cur else 1
        if next_n == cur_n + 1:
            return _resolve_href(m.group(1), origin)

    # 5. ?paged=N (some WordPress themes)
    if "paged" in qs:
        cur_n = int(qs["paged"][0])
        new_qs = {k: v[0] for k, v in qs.items()}
        new_qs["paged"] = str(cur_n + 1)
        return urlunparse(parsed._replace(query="&".join(f"{k}={v}" for k, v in new_qs.items())))

    # 6. PrestaShop p=N
    if "p" in qs and qs["p"][0].isdigit():
        cur_n = int(qs["p"][0])
        new_qs = {k: v[0] for k, v in qs.items()}
        new_qs["p"] = str(cur_n + 1)
        return urlunparse(parsed._replace(query="&".join(f"{k}={v}" for k, v in new_qs.items())))

    return None


# ── Sitemap extraction ────────────────────────────────────────────────────────

def _extract_product_urls_from_sitemap(xml: str, origin: str, platform: str = "generic") -> list[str]:
    all_locs = re.findall(r"<loc>(https?://[^<]+)</loc>", xml)
    seen: set[str] = set()
    result = []
    for url in all_locs:
        clean = url.split("?")[0].rstrip("/")
        if _is_product_url(clean, platform) and clean not in seen:
            seen.add(clean)
            result.append(url)
    return result


# ── HTML link extraction ──────────────────────────────────────────────────────

def _extract_product_urls_from_html(html: str, origin: str, platform: str = "generic") -> list[str]:
    """
    Multi-pass extraction:
      Pass 1: Standard PRODUCT_PATTERN on href values.
      Pass 2: Links inside product-card HTML containers (class heuristic).
      Pass 3: Query-param product URLs (OpenCart etc.).
      Pass 4: .html suffix URLs with product-like structure.
    """
    seen: set[str] = set()
    result: list[str] = []

    def _add(full: str) -> None:
        if full and full not in seen:
            seen.add(full)
            result.append(full)

    # Pass 1 — standard path pattern
    for href in re.findall(r'href=["\']([^"\'#][^"\']*)["\']', html):
        if PRODUCT_PATTERN.search(href):
            full = _resolve_href(href, origin)
            _add(full) if full else None

    # Pass 2 — links inside product-card containers
    # Grab blocks of HTML around class="...product..." and extract hrefs inside
    for block in PRODUCT_CARD_CLASS_RE.finditer(html):
        # Extract up to 400 chars after the class attribute match
        chunk = html[block.start(): block.start() + 400]
        for href in re.findall(r'href=["\']([^"\'#?][^"\']*)["\']', chunk):
            full = _resolve_href(href, origin)
            if full and _looks_like_product_url(full, html):
                _add(full)

    # Pass 3 — query-param product URLs (OpenCart: ?route=product/product&product_id=X)
    for href in re.findall(r'href=["\']([^"\']*(?:product_id|pid|item_id)=\d+[^"\']*)["\']', html, re.IGNORECASE):
        full = _resolve_href_keep_query(href, origin)
        _add(full) if full else None

    # Pass 4 — Magento/PrestaShop .html slug URLs
    if platform in ("magento", "prestashop", "generic"):
        for href in re.findall(r'href=["\']([^"\'#?][^"\']*\.html)["\']', html):
            if HTML_PRODUCT_PATTERN.search(href):
                full = _resolve_href(href, origin)
                _add(full) if full else None

    return result


def _extract_collection_urls(html: str, origin: str, platform: str = "generic") -> list[str]:
    hrefs = re.findall(r'href=["\']([^"\'#?][^"\']*)["\']', html)
    seen: set[str] = set()
    result: list[str] = []

    # Platform-specific category path patterns
    extra_patterns: list[re.Pattern] = []
    if platform == "woocommerce":
        extra_patterns.append(re.compile(r"/product-categor(?:y|ies)/", re.IGNORECASE))
    if platform == "magento":
        extra_patterns.append(re.compile(r"/catalog/category/", re.IGNORECASE))

    for href in hrefs:
        is_col = COLLECTION_PATTERN.search(href) or any(p.search(href) for p in extra_patterns)
        if not is_col:
            continue
        full = _resolve_href(href, origin)
        if full and full not in seen:
            seen.add(full)
            result.append(full)
    return result


# ── Heuristics ────────────────────────────────────────────────────────────────

def _is_product_url(url: str, platform: str) -> bool:
    """True if the URL looks like an individual product page."""
    if PRODUCT_PATTERN.search(url):
        return True
    # Magento/PrestaShop .html with two path segments
    if platform in ("magento", "prestashop", "generic") and HTML_PRODUCT_PATTERN.search(url):
        return True
    # OpenCart query-param style
    if QUERYPARAM_PRODUCT_RE.search(url):
        return True
    return False


def _looks_like_product_url(url: str, page_html: str) -> bool:
    """
    Extra heuristic for Pass 2: accept a URL if it appears on a page
    that has price text, suggesting the link target is a product.
    We don't do a full fetch here — just use the presence of price
    text on the listing page as a confidence booster.
    """
    if _is_product_url(url, "generic"):
        return True
    # Only follow same-origin links that aren't obvious nav/footer pages
    skip_fragments = {
        "/cart", "/checkout", "/account", "/login", "/register",
        "/contact", "/about", "/blog", "/news", "/faq", "/help",
        "/privacy", "/terms", "/sitemap", "/search",
    }
    path = urlparse(url).path.lower()
    if any(path.startswith(s) for s in skip_fragments):
        return False
    # Accept if current page has prices (we're on a listing page)
    return bool(PRICE_RE.search(page_html[:5000]))
