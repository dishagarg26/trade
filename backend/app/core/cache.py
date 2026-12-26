"""Caching & atomic counter abstraction: Redis when configured, safe in-memory fallback otherwise."""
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
        self._counters: dict[str, tuple[float, int]] = {}
        self._redis = None
        self._last_error: str = ""
        self._hits = 0
        self._misses = 0
        self.mode = "memory"
        self._connect_redis()

    def _connect_redis(self) -> None:
        if not settings.REDIS_URL:
            self._redis = None
            self.mode = "memory"
            return
        try:
            import redis  # type: ignore

            client = redis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=2.0,
                health_check_interval=30,
            )
            client.ping()
            self._redis = client
            self.mode = "redis"
            self._last_error = ""
        except Exception as exc:
            self._redis = None
            self.mode = "memory"
            self._last_error = str(exc)[:200]

    def get(self, key: str) -> Optional[Any]:
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                if raw is not None:
                    self._hits += 1
                    return json.loads(raw)
                self._misses += 1
                return None
            except Exception as exc:
                self._last_error = str(exc)[:200]
        with self._lock:
            entry = self._memory.get(key)
            if not entry:
                self._misses += 1
                return None
            expires_at, raw = entry
            if time.monotonic() > expires_at:
                self._memory.pop(key, None)
                self._misses += 1
                return None
            self._hits += 1
            return json.loads(raw)

    def set(self, key: str, value: Any, ttl_seconds: int = 60) -> None:
        raw = json.dumps(value, default=str)
        if self._redis is not None:
            try:
                self._redis.setex(key, max(1, int(ttl_seconds)), raw)
                return
            except Exception as exc:
                self._last_error = str(exc)[:200]
        with self._lock:
            self._memory[key] = (time.monotonic() + max(1, int(ttl_seconds)), raw)

    def delete(self, key: str) -> None:
        if self._redis is not None:
            try:
                self._redis.delete(key)
            except Exception:
                pass
        with self._lock:
            self._memory.pop(key, None)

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

    def incr_with_ttl(self, key: str, ttl_seconds: int) -> int:
        """Atomic counter with TTL — powers distributed rate limiting & provider quotas."""
        if self._redis is not None:
            try:
                pipe = self._redis.pipeline()
                pipe.incr(key)
                pipe.expire(key, max(1, int(ttl_seconds)), nx=True)
                res = pipe.execute()
                return int(res[0])
            except Exception as exc:
                self._last_error = str(exc)[:200]
        now = time.monotonic()
        with self._lock:
            existing = self._counters.get(key)
            if not existing or now > existing[0]:
                self._counters[key] = (now + max(1, int(ttl_seconds)), 1)
                return 1
            exp, cnt = existing
            cnt += 1
            self._counters[key] = (exp, cnt)
            return cnt

    def push_job(self, queue_name: str, job_id: str) -> bool:
        if self._redis is not None:
            try:
                self._redis.lpush(queue_name, job_id)
                return True
            except Exception as exc:
                self._last_error = str(exc)[:200]
        return False

    def pop_job(self, queue_name: str) -> Optional[str]:
        if self._redis is not None:
            try:
                return self._redis.rpop(queue_name)
            except Exception as exc:
                self._last_error = str(exc)[:200]
        return None

    def status(self) -> dict[str, Any]:
        latency_ms: Optional[float] = None
        connected = False
        if self._redis is not None:
            try:
                t0 = time.perf_counter()
                self._redis.ping()
                latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                connected = True
            except Exception as exc:
                self._last_error = str(exc)[:200]
        return {
            "mode": self.mode,
            "redis_configured": bool(settings.REDIS_URL),
            "redis_connected": connected,
            "latency_ms": latency_ms,
            "hits": self._hits,
            "misses": self._misses,
            "last_error": self._last_error or None,
        }


cache = CacheBackend()
