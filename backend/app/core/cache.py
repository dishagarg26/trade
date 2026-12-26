"""Caching abstraction: Redis when available, safe in-memory TTL fallback otherwise."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Optional

from app.core.config import get_settings

settings = get_settings()


class CacheBackend:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._memory: dict[str, tuple[float, str]] = {}
        self._redis = None
        self.mode = "memory"
        if settings.REDIS_URL:
            try:
                import redis  # type: ignore

                client = redis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1.5)
                client.ping()
                self._redis = client
                self.mode = "redis"
            except Exception:
                self._redis = None
                self.mode = "memory"

    def get(self, key: str) -> Optional[Any]:
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                pass
        with self._lock:
            entry = self._memory.get(key)
            if not entry:
                return None
            expires_at, raw = entry
            if time.monotonic() > expires_at:
                self._memory.pop(key, None)
                return None
            return json.loads(raw)

    def set(self, key: str, value: Any, ttl_seconds: int = 60) -> None:
        raw = json.dumps(value, default=str)
        if self._redis is not None:
            try:
                self._redis.setex(key, ttl_seconds, raw)
                return
            except Exception:
                pass
        with self._lock:
            self._memory[key] = (time.monotonic() + ttl_seconds, raw)

    def delete_prefix(self, prefix: str) -> None:
        if self._redis is not None:
            try:
                keys = list(self._redis.scan_iter(match=f"{prefix}*"))
                if keys:
                    self._redis.delete(*keys)
            except Exception:
                pass
        with self._lock:
            to_del = [k for k in self._memory if k.startswith(prefix)]
            for k in to_del:
                self._memory.pop(k, None)


cache = CacheBackend()
