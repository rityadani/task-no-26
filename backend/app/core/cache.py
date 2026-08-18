from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from typing import Any, Callable, Generic, Optional, TypeVar

from app.core.config import settings
from app.core.logging_setup import logger
from app.core.metrics import CACHE_HITS_TOTAL, CACHE_MISSES_TOTAL, CACHE_SIZE_ITEMS

V = TypeVar("V")


class TTLCache(Generic[V]):
    def __init__(self, max_size: Optional[int] = None, default_ttl: Optional[int] = None):
        self._max = max_size or settings.cache.max_size
        self._default_ttl = default_ttl or settings.cache.ttl_seconds
        self._store: "OrderedDict[str, tuple[float, V]]" = OrderedDict()
        self._lock = asyncio.Lock()
        CACHE_SIZE_ITEMS.set_function(lambda: len(self._store))

    async def get(self, key: str) -> Optional[V]:
        async with self._lock:
            entry = self._store.get(key)
            if not entry:
                CACHE_MISSES_TOTAL.inc()
                return None
            exp, value = entry
            if exp < time.monotonic():
                self._store.pop(key, None)
                CACHE_MISSES_TOTAL.inc()
                return None
            self._store.move_to_end(key)
            CACHE_HITS_TOTAL.inc()
            return value

    async def set(self, key: str, value: V, ttl_seconds: Optional[int] = None) -> None:
        ttl = ttl_seconds or self._default_ttl
        async with self._lock:
            self._store[key] = (time.monotonic() + ttl, value)
            self._store.move_to_end(key)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._store.pop(key, None)

    async def clear(self) -> None:
        async with self._lock:
            self._store.clear()


response_cache: TTLCache[Any] = TTLCache()
decision_cache: TTLCache[Any] = TTLCache(max_size=5000, default_ttl=120)
rule_cache: TTLCache[Any] = TTLCache(max_size=1000, default_ttl=1800)


async def cached(cache: TTLCache, key: str, factory: Callable[[], Any], ttl: Optional[int] = None) -> Any:
    existing = await cache.get(key)
    if existing is not None:
        return existing
    value = factory()
    if asyncio.iscoroutine(value):
        value = await value
    await cache.set(key, value, ttl)
    return value
