"""Per-IP inbound rate limiting via slowapi.

Protects backend-owned AI budget from abuse. Limits are per-process in-memory
(reset on restart). Good enough for beta on a single-instance Render service.
For multi-instance, swap to a Redis backend.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=[])
