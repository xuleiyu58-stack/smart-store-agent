"""Redis client for short-term dialogue memory, 60s rate limiting, and QA caching.

Falls back automatically to a thread-safe in-memory TTL store when Redis is unavailable.
Key conventions (strictly aligned with PLAN.md):
  - store:mem:{thread_id}          (JSON list, max 10 turns / 20 msgs, TTL 7200s)
  - store:rl:{client_id}           (Integer counter, TTL 60s, default max 15 reqs)
  - store:cache:qa:{sha256_16}     (JSON payload, TTL 1800s)
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from typing import Any

import redis

logger = logging.getLogger(__name__)

MEMORY_TTL_SECONDS = 7200
MEMORY_MAX_TURNS = 10
QA_CACHE_TTL_SECONDS = 1800
_QA_PUNCT_RE = re.compile(r"[\s？?！!。.,，、；;：:\"'“”‘’（）()\[\]【】]+")


def normalize_question_for_cache(question: str) -> str:
    return _QA_PUNCT_RE.sub("", question.strip().lower())


def qa_cache_hash(question: str) -> str:
    norm = normalize_question_for_cache(question)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


class _InMemoryTTLStore:
    """Thread-safe fallback store mirroring the exact Redis operations we need."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[Any, float]] = {}

    def _purge_if_expired(self, key: str, now: float) -> None:
        item = self._data.get(key)
        if item is not None and item[1] <= now:
            del self._data[key]

    def get(self, key: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            self._purge_if_expired(key, now)
            item = self._data.get(key)
            return None if item is None else str(item[0])

    def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        expires_at = time.monotonic() + ttl_seconds
        with self._lock:
            self._data[key] = (value, expires_at)

    def incr_with_ttl(self, key: str, ttl_seconds: int) -> tuple[int, int]:
        now = time.monotonic()
        with self._lock:
            self._purge_if_expired(key, now)
            item = self._data.get(key)
            if item is None:
                count = 1
                expires_at = now + ttl_seconds
            else:
                count = int(item[0]) + 1
                expires_at = item[1]
            self._data[key] = (count, expires_at)
            remaining = max(1, int(round(expires_at - now)))
            return count, remaining

    def delete_prefix(self, prefix: str) -> int:
        with self._lock:
            keys = [k for k in self._data if k.startswith(prefix)]
            for k in keys:
                del self._data[k]
            return len(keys)


class RedisCacheService:
    """Unified cache/memory/rate-limit service backed by Redis 7 or in-memory fallback."""

    def __init__(
        self,
        redis_url: str,
        *,
        rate_limit_max: int = 15,
        rate_limit_window: int = 60,
        enable_redis: bool = True,
    ) -> None:
        self.redis_url = redis_url
        self.rate_limit_max = rate_limit_max
        self.rate_limit_window = rate_limit_window
        self._memory_fallback = _InMemoryTTLStore()
        self._client: redis.Redis | None = None
        self.connected = False

        if enable_redis and redis_url:
            try:
                client = redis.Redis.from_url(
                    redis_url,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
                client.ping()
                self._client = client
                self.connected = True
                logger.info("Connected to Redis at %s", redis_url)
            except Exception as exc:
                logger.warning("Redis unavailable (%s); falling back to in-memory TTL store.", exc)
                self._client = None
                self.connected = False

    def ping(self) -> bool:
        if self._client is None:
            self.connected = False
            return False
        try:
            self._client.ping()
            self.connected = True
            return True
        except Exception:
            self.connected = False
            return False

    # --- 1. Short-term dialogue memory: store:mem:{thread_id} ---
    def _mem_key(self, thread_id: str) -> str:
        return f"store:mem:{thread_id}"

    def get_memory(self, thread_id: str) -> list[dict[str, str]]:
        key = self._mem_key(thread_id)
        raw: str | None = None
        if self._client is not None:
            try:
                raw = self._client.get(key)
            except Exception:
                self.connected = False
                raw = self._memory_fallback.get(key)
        else:
            raw = self._memory_fallback.get(key)

        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    def append_memory(self, thread_id: str, user_message: str, assistant_message: str) -> None:
        history = self.get_memory(thread_id)
        history.append({"role": "user", "content": user_message})
        history.append({"role": "assistant", "content": assistant_message})
        # Keep most recent 10 turns (20 messages)
        trimmed = history[-(MEMORY_MAX_TURNS * 2) :]
        payload = json.dumps(trimmed, ensure_ascii=False)
        key = self._mem_key(thread_id)

        if self._client is not None:
            try:
                self._client.setex(key, MEMORY_TTL_SECONDS, payload)
                return
            except Exception:
                self.connected = False
        self._memory_fallback.setex(key, MEMORY_TTL_SECONDS, payload)

    # --- 2. Rate limiting: store:rl:{client_id} ---
    def _rl_key(self, client_id: str) -> str:
        return f"store:rl:{client_id}"

    def check_rate_limit(self, client_id: str) -> tuple[bool, int, int]:
        """Increment counter and check whether request is within window limit.

        Returns (allowed, current_count, retry_after_seconds).
        """
        key = self._rl_key(client_id)
        if self._client is not None:
            try:
                count = int(self._client.incr(key))
                if count == 1:
                    self._client.expire(key, self.rate_limit_window)
                ttl = int(self._client.ttl(key))
                if ttl < 0:
                    self._client.expire(key, self.rate_limit_window)
                    ttl = self.rate_limit_window
                return (count <= self.rate_limit_max, count, max(1, ttl))
            except Exception:
                self.connected = False

        count, ttl = self._memory_fallback.incr_with_ttl(key, self.rate_limit_window)
        return (count <= self.rate_limit_max, count, ttl)

    # --- 3. Hot QA Cache: store:cache:qa:{sha256_16} ---
    def _qa_key(self, question: str) -> str:
        return f"store:cache:qa:{qa_cache_hash(question)}"

    def get_qa_cache(self, question: str) -> dict[str, Any] | None:
        key = self._qa_key(question)
        raw: str | None = None
        if self._client is not None:
            try:
                raw = self._client.get(key)
            except Exception:
                self.connected = False
                raw = self._memory_fallback.get(key)
        else:
            raw = self._memory_fallback.get(key)

        if not raw:
            return None
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None

    def set_qa_cache(self, question: str, payload: dict[str, Any]) -> None:
        key = self._qa_key(question)
        raw = json.dumps(payload, ensure_ascii=False)
        if self._client is not None:
            try:
                self._client.setex(key, QA_CACHE_TTL_SECONDS, raw)
                return
            except Exception:
                self.connected = False
        self._memory_fallback.setex(key, QA_CACHE_TTL_SECONDS, raw)

    def invalidate_qa_cache(self) -> int:
        """Clear all cached policy QA entries when policies are updated or added."""
        prefix = "store:cache:qa:"
        deleted = self._memory_fallback.delete_prefix(prefix)
        if self._client is not None:
            try:
                keys = list(self._client.scan_iter(match=f"{prefix}*"))
                if keys:
                    deleted += int(self._client.delete(*keys))
            except Exception:
                self.connected = False
        return deleted

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
            self.connected = False
