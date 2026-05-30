"""Simple in-memory TTL cache.

Good enough for a single-process deployment (Railway, Render, Fly).
Swap to Redis when you need multi-process or persistence.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

_DEFAULT_TTL = 86_400  # 24 hours
_MAX_ENTRIES = 50_000  # prevent unbounded memory growth


class TTLCache:
    """Thread-safe async TTL cache with automatic eviction."""

    def __init__(self, default_ttl: int = _DEFAULT_TTL, max_entries: int = _MAX_ENTRIES):
        self._store: dict[str, tuple[float, Any]] = {}
        self._ttl = default_ttl
        self._max = max_entries
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return value

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        async with self._lock:
            # Evict oldest entries if at capacity
            if len(self._store) >= self._max:
                self._evict_expired()
            if len(self._store) >= self._max:
                # Still full after eviction — drop oldest 10%
                to_drop = max(1, self._max // 10)
                keys = list(self._store.keys())[:to_drop]
                for k in keys:
                    del self._store[k]

            expires_at = time.monotonic() + (ttl if ttl is not None else self._ttl)
            self._store[key] = (expires_at, value)

    def _evict_expired(self) -> None:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._store.items() if now > exp]
        for k in expired:
            del self._store[k]

    @property
    def size(self) -> int:
        return len(self._store)


# Module-level singleton
cache = TTLCache()
