"""
Shared HTTP helpers for the public Store Audit crawler.

- Politeness: configurable rate limit (requests-per-second) and retries with backoff.
- Safety: optional robots.txt enforcement, per-domain cache, identifying User-Agent.
- Resilience: retries on transient errors (5xx, 429, timeouts) and surfaces structured
  failures so callers can show "scored 187/200 — here's why 13 failed."
"""

import asyncio
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import Settings


@dataclass
class CrawlerConfig:
    user_agent: str
    timeout_seconds: float
    max_retries: int
    retry_backoff_seconds: float
    requests_per_second: float
    respect_robots_txt: bool

    @classmethod
    def from_settings(cls, settings: Settings) -> "CrawlerConfig":
        return cls(
            user_agent=settings.crawler_user_agent,
            timeout_seconds=settings.crawler_request_timeout_seconds,
            max_retries=settings.crawler_max_retries,
            retry_backoff_seconds=settings.crawler_retry_backoff_seconds,
            requests_per_second=settings.crawler_requests_per_second,
            respect_robots_txt=settings.crawler_respect_robots_txt,
        )


class CrawlerError(Exception):
    """Raised for crawler errors that should be surfaced to the user with a friendly message."""


class RateLimiter:
    """Simple async rate limiter — no more than `rps` requests/sec."""

    def __init__(self, rps: float) -> None:
        self.min_interval = 1.0 / rps if rps > 0 else 0.0
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        if self.min_interval <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            wait = self._last + self.min_interval - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()


_robots_cache: dict[str, RobotFileParser | None] = {}


async def _load_robots(client: httpx.AsyncClient, origin: str) -> RobotFileParser | None:
    if origin in _robots_cache:
        return _robots_cache[origin]
    parser = RobotFileParser()
    try:
        resp = await client.get(f"{origin}/robots.txt")
        if resp.status_code == 200:
            parser.parse(resp.text.splitlines())
        else:
            parser = None
    except Exception:
        parser = None
    _robots_cache[origin] = parser
    return parser


async def check_robots_allowed(
    client: httpx.AsyncClient,
    url: str,
    user_agent: str,
) -> bool:
    """Return True if the URL is allowed for our UA (or if no robots.txt is reachable)."""
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    parser = await _load_robots(client, origin)
    if parser is None:
        return True
    try:
        return parser.can_fetch(user_agent, url)
    except Exception:
        return True


def make_client(config: CrawlerConfig) -> httpx.AsyncClient:
    headers = {
        "User-Agent": config.user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    return httpx.AsyncClient(
        headers=headers,
        follow_redirects=True,
        timeout=config.timeout_seconds,
    )


async def fetch_with_retry(
    client: httpx.AsyncClient,
    url: str,
    config: CrawlerConfig,
    *,
    limiter: Optional[RateLimiter] = None,
) -> httpx.Response:
    """
    GET `url` with retry + backoff. Raises CrawlerError on permanent failure.
    Retries on: timeouts, network errors, 429, and 5xx.
    """
    if config.respect_robots_txt:
        allowed = await check_robots_allowed(client, url, config.user_agent)
        if not allowed:
            raise CrawlerError(f"robots.txt disallows fetching {url}")

    last_exc: Exception | None = None
    for attempt in range(config.max_retries + 1):
        if limiter is not None:
            await limiter.acquire()
        try:
            resp = await client.get(url)
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                last_exc = httpx.HTTPStatusError(
                    f"{resp.status_code} on {url}", request=resp.request, response=resp
                )
            else:
                return resp
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
            last_exc = exc
        if attempt < config.max_retries:
            await asyncio.sleep(config.retry_backoff_seconds * (2 ** attempt))

    raise CrawlerError(f"Could not fetch {url} after {config.max_retries + 1} attempts: {last_exc}")
