"""Framework-neutral API security primitives for NEXORA.

The in-memory store is suitable only for a single process. Multi-worker deployments
must inject a shared atomic store (for example, a transactional database/Redis adapter).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import re
import threading
from typing import Deque, Protocol
from uuid import uuid4


class RateLimitBackendUnavailable(RuntimeError):
    """Raised when quota enforcement cannot be performed safely."""


@dataclass(frozen=True)
class RateLimitPolicy:
    requests: int
    window_seconds: float

    def __post_init__(self) -> None:
        if isinstance(self.requests, bool) or not isinstance(self.requests, int) or self.requests < 1:
            raise ValueError("requests must be a positive integer")
        if isinstance(self.window_seconds, bool) or not isinstance(self.window_seconds, (int, float)):
            raise ValueError("window_seconds must be a positive finite number")
        if not math.isfinite(self.window_seconds) or self.window_seconds <= 0:
            raise ValueError("window_seconds must be a positive finite number")


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int
    reset_after_seconds: int


class RateLimitStore(Protocol):
    """Atomic quota storage contract. Implementations must serialize consume()."""

    @property
    def is_shared(self) -> bool: ...

    def consume(self, tenant_id: str, now: float, policy: RateLimitPolicy) -> RateLimitDecision: ...


class InMemorySlidingWindowStore:
    """Bounded, thread-safe, single-process sliding-window store."""

    is_shared = False

    def __init__(self, *, max_tenants: int = 10_000) -> None:
        if isinstance(max_tenants, bool) or not isinstance(max_tenants, int) or max_tenants < 1:
            raise ValueError("max_tenants must be a positive integer")
        self._max_tenants = max_tenants
        self._events: dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def consume(self, tenant_id: str, now: float, policy: RateLimitPolicy) -> RateLimitDecision:
        if (isinstance(now, bool) or not isinstance(now, (int, float))
                or not math.isfinite(now)):
            raise ValueError("now must be a finite number")
        cutoff = now - policy.window_seconds
        with self._lock:
            # Prune expired entries globally so idle tenants do not grow memory forever.
            for key in tuple(self._events):
                queue = self._events[key]
                while queue and queue[0] <= cutoff:
                    queue.popleft()
                if not queue:
                    del self._events[key]

            queue = self._events.get(tenant_id)
            if queue is None:
                if len(self._events) >= self._max_tenants:
                    raise RateLimitBackendUnavailable("tenant quota store capacity reached")
                queue = deque()
                self._events[tenant_id] = queue

            while queue and queue[0] <= cutoff:
                queue.popleft()

            if len(queue) >= policy.requests:
                retry = max(1, math.ceil(queue[0] + policy.window_seconds - now))
                reset = max(1, math.ceil(queue[0] + policy.window_seconds - now))
                return RateLimitDecision(False, policy.requests, 0, retry, reset)

            queue.append(now)
            remaining = policy.requests - len(queue)
            reset = max(0, math.ceil(queue[0] + policy.window_seconds - now))
            return RateLimitDecision(True, policy.requests, remaining, 0, reset)


_TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_CORRELATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def validate_tenant_id(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not _TENANT_RE.fullmatch(tenant_id):
        raise ValueError("authenticated tenant identifier is missing or malformed")
    return tenant_id


class TenantRateLimiter:
    """Enforces per-tenant limits; fails closed on store errors."""

    def __init__(
        self,
        store: RateLimitStore,
        policy: RateLimitPolicy,
        *,
        require_shared_store: bool = False,
    ) -> None:
        if require_shared_store and not store.is_shared:
            raise ValueError("multi-instance mode requires a shared atomic rate-limit store")
        self._store = store
        self._policy = policy

    @property
    def is_shared(self) -> bool:
        return bool(self._store.is_shared)

    def check(self, tenant_id: str, *, now: float) -> RateLimitDecision:
        tenant = validate_tenant_id(tenant_id)
        try:
            return self._store.consume(tenant, now, self._policy)
        except (ValueError, RateLimitBackendUnavailable):
            raise
        except Exception as exc:
            # Never grant a request when quota state is unavailable or inconsistent.
            raise RateLimitBackendUnavailable("rate-limit backend unavailable") from exc


def rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset-After": str(decision.reset_after_seconds),
    }
    if not decision.allowed:
        headers["Retry-After"] = str(decision.retry_after_seconds)
    return headers


def validate_request_size(content_length: int | None, *, maximum_bytes: int) -> None:
    if isinstance(maximum_bytes, bool) or not isinstance(maximum_bytes, int) or maximum_bytes < 1:
        raise ValueError("maximum_bytes must be a positive integer")
    if content_length is None:
        return
    if isinstance(content_length, bool) or not isinstance(content_length, int) or content_length < 0:
        raise ValueError("Content-Length is malformed")
    if content_length > maximum_bytes:
        raise ValueError("request body exceeds configured size limit")


def validate_pagination(page: int, page_size: int, *, maximum_page_size: int = 100) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError("page must be a positive integer")
    if isinstance(maximum_page_size, bool) or not isinstance(maximum_page_size, int) or maximum_page_size < 1:
        raise ValueError("maximum_page_size must be a positive integer")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= maximum_page_size:
        raise ValueError("page_size is outside the permitted range")
    return page, page_size


def correlation_id(candidate: str | None = None) -> str:
    """Validate a caller ID or create a fresh opaque ID; never echo malformed input."""
    if candidate is None:
        return uuid4().hex
    if not isinstance(candidate, str) or not _CORRELATION_RE.fullmatch(candidate):
        raise ValueError("correlation identifier is malformed")
    return candidate
