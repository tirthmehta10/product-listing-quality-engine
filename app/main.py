from fastapi import FastAPI

from app.api.routes import router
from app.api.dashboard import router as dashboard_router
from app.core.config import get_settings
from app.core.logging import configure_logging

configure_logging()
settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="Deterministic product listing quality scoring API with AI-powered rewrite and suggestion intelligence.",
    docs_url="/docs" if settings.enable_api_docs else None,
    redoc_url="/redoc" if settings.enable_api_docs else None,
    openapi_url="/openapi.json" if settings.enable_api_docs else None,
)

app.include_router(dashboard_router)
app.include_router(router)
