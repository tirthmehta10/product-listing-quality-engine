from fastapi import FastAPI
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.routes import router
from app.api.dashboard import router as dashboard_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.rate_limit import limiter

configure_logging()
settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.3.0",
    description="Deterministic product listing quality scoring API with AI-powered GEO/AIO rewrites for ecommerce.",
    docs_url="/docs" if settings.enable_api_docs else None,
    redoc_url="/redoc" if settings.enable_api_docs else None,
    openapi_url="/openapi.json" if settings.enable_api_docs else None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.include_router(dashboard_router)
app.include_router(router)
