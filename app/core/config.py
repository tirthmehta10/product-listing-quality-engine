import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Settings(BaseModel):
    app_name: str = "Catalize"
    app_env: str = "local"
    enable_api_docs: bool = False
    database_url: str = "postgresql://postgres:postgres@localhost:5432/product_quality"
    shopify_shop_domain: str = ""
    shopify_admin_access_token: str = ""
    shopify_api_version: str = "2026-01"
    ai_provider: str = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-4-5-20251001"
    anthropic_rewrite_model: str = "claude-sonnet-4-6"
    ai_daily_budget_usd: float = 1.0
    export_dir: Path = Path("data/exports")
    audit_log_path: Path = Path("data/normalized/scoring_events.jsonl")

    crawler_user_agent: str = "CatalizeBot/0.3 (+tirthmehta1099@gmail.com)"
    crawler_request_timeout_seconds: float = 20.0
    crawler_max_retries: int = 2
    crawler_retry_backoff_seconds: float = 1.5
    crawler_requests_per_second: float = 2.0
    crawler_respect_robots_txt: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_name=os.getenv("APP_NAME", "Catalize"),
        app_env=os.getenv("APP_ENV", "local"),
        enable_api_docs=_env_bool("ENABLE_API_DOCS", False),
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql://postgres:postgres@localhost:5432/product_quality",
        ),
        shopify_shop_domain=os.getenv("SHOPIFY_SHOP_DOMAIN", ""),
        shopify_admin_access_token=os.getenv("SHOPIFY_ADMIN_ACCESS_TOKEN", ""),
        shopify_api_version=os.getenv("SHOPIFY_API_VERSION", "2026-01"),
        ai_provider=os.getenv("AI_PROVIDER", "openai").strip().lower(),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5-mini"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
        anthropic_rewrite_model=os.getenv("ANTHROPIC_REWRITE_MODEL", "claude-sonnet-4-6"),
        ai_daily_budget_usd=_env_float("AI_DAILY_BUDGET_USD", 1.0),
        export_dir=Path(os.getenv("EXPORT_DIR", "data/exports")),
        audit_log_path=Path(os.getenv("AUDIT_LOG_PATH", "data/normalized/scoring_events.jsonl")),
        crawler_user_agent=os.getenv("CRAWLER_USER_AGENT", "CatalizeBot/0.3 (+tirthmehta1099@gmail.com)"),
        crawler_request_timeout_seconds=_env_float("CRAWLER_REQUEST_TIMEOUT_SECONDS", 20.0),
        crawler_max_retries=_env_int("CRAWLER_MAX_RETRIES", 2),
        crawler_retry_backoff_seconds=_env_float("CRAWLER_RETRY_BACKOFF_SECONDS", 1.5),
        crawler_requests_per_second=_env_float("CRAWLER_REQUESTS_PER_SECOND", 2.0),
        crawler_respect_robots_txt=_env_bool("CRAWLER_RESPECT_ROBOTS_TXT", True),
    )
