import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()


class Settings(BaseModel):
    app_name: str = "Product Listing Quality Engine"
    app_env: str = "local"
    database_url: str = "postgresql://postgres:postgres@localhost:5432/product_quality"
    shopify_shop_domain: str = ""
    shopify_admin_access_token: str = ""
    shopify_api_version: str = "2026-01"
    openai_api_key: str = ""
    openai_model: str = "gpt-5"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-4-7"
    export_dir: Path = Path("data/exports")
    audit_log_path: Path = Path("data/normalized/scoring_events.jsonl")


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_name=os.getenv("APP_NAME", "Product Listing Quality Engine"),
        app_env=os.getenv("APP_ENV", "local"),
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql://postgres:postgres@localhost:5432/product_quality",
        ),
        shopify_shop_domain=os.getenv("SHOPIFY_SHOP_DOMAIN", ""),
        shopify_admin_access_token=os.getenv("SHOPIFY_ADMIN_ACCESS_TOKEN", ""),
        shopify_api_version=os.getenv("SHOPIFY_API_VERSION", "2026-01"),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-opus-4-7"),
        export_dir=Path(os.getenv("EXPORT_DIR", "data/exports")),
        audit_log_path=Path(os.getenv("AUDIT_LOG_PATH", "data/normalized/scoring_events.jsonl")),
    )
