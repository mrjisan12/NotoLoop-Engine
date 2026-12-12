from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from typing import Any

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.schemas.response import ApiResponse


class TTLCache:
    """Thread-safe in-memory TTL cache with prefix-based invalidation."""

    def __init__(self, max_entries: int = 1000) -> None:
        self._max_entries = max_entries
        self._lock = threading.RLock()
        self._entries: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at <= now:
                self._entries.pop(key, None)
                return None
            return value

    def set(self, key: str, value: Any, ttl_seconds: int) -> Any:
        if ttl_seconds <= 0:
            return value
        expires_at = time.monotonic() + ttl_seconds
        with self._lock:
            if len(self._entries) >= self._max_entries and key not in self._entries:
                self._evict_expired_or_oldest(time.monotonic())
            self._entries[key] = (expires_at, value)
        return value

    def invalidate_prefix(self, *prefixes: str) -> int:
        if not prefixes:
            return 0
        removed = 0
        with self._lock:
            keys_to_delete = [
                k for k in self._entries if any(k.startswith(prefix) for prefix in prefixes)
            ]
            for k in keys_to_delete:
                self._entries.pop(k, None)
                removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def _evict_expired_or_oldest(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._entries.items() if exp <= now]
        for k in expired:
            self._entries.pop(k, None)
        if len(self._entries) >= self._max_entries and self._entries:
            oldest_key = next(iter(self._entries))
            self._entries.pop(oldest_key, None)


response_cache = TTLCache(max_entries=2000)


def build_cache_key(prefix: str, **params: Any) -> str:
    """Build a deterministic cache key from a prefix and query parameters."""
    if not params:
        return prefix
    normalized = "&".join(f"{k}={params[k]}" for k in sorted(params))
    return f"{prefix}?{normalized}"


def compute_etag(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f'"{digest}"'


async def cached_json_response(
    request: Request,
    cache_key: str,
    message: str,
    loader: Callable[[], Any],
    *,
    ttl_seconds: int = 60,
    max_age: int = 60,
    stale_while_revalidate: int = 120,
) -> Response:
    """Serve an ApiResponse payload from TTL cache with ETag/304 & Cache-Control."""
    cached = response_cache.get(cache_key)
    if cached is None:
        raw_data = await loader()
        envelope = ApiResponse[Any](success=True, message=message, status_code=200, data=raw_data)
        encoded = jsonable_encoder(envelope)
        etag = compute_etag(encoded)
        cached = (encoded, etag)
        response_cache.set(cache_key, cached, ttl_seconds=ttl_seconds)
    else:
        encoded, etag = cached

    cache_control = f"public, max-age={max_age}, stale-while-revalidate={stale_while_revalidate}"
    headers = {
        "ETag": etag,
        "Cache-Control": cache_control,
    }

    if_none_match = request.headers.get("if-none-match")
    if if_none_match and (
        if_none_match.strip() == etag
        or if_none_match.strip() == "*"
        or etag in {tag.strip() for tag in if_none_match.split(",")}
    ):
        return Response(status_code=304, headers=headers)

    return JSONResponse(content=encoded, headers=headers)
