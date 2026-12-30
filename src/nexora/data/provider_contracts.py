"""Provider-neutral pagination, retry and outage contracts.

Provider adapters translate vendor responses into these types. This module does
not perform network I/O or decide whether a provider's data licence is valid.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time
from typing import Callable, Generic, TypeVar


T = TypeVar("T")


class ProviderContractError(ValueError):
    """A provider response violates the normalized NEXORA contract."""


class ProviderRequestError(RuntimeError):
    """A provider request failed with an adapter-classified retry policy."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        retry_after_seconds: float | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        if type(retryable) is not bool:
            raise TypeError("retryable must be a strict boolean")
        if status_code is not None and (
            isinstance(status_code, bool) or not isinstance(status_code, int)
            or not 100 <= status_code <= 599
        ):
            raise ValueError("status_code must be a valid HTTP status")
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        self.status_code = status_code


class ProviderCircuitOpen(RuntimeError):
    """Provider is unavailable while its circuit breaker is open."""


@dataclass(frozen=True, slots=True)
class ProviderPage(Generic[T]):
    records: tuple[T, ...]
    schema_version: str
    request_id: str
    next_cursor: str | None = None
    partial: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.records, tuple):
            raise TypeError("records must be an immutable tuple")
        if not isinstance(self.schema_version, str) or not self.schema_version.strip():
            raise ValueError("schema_version is required")
        if not isinstance(self.request_id, str) or not self.request_id.strip():
            raise ValueError("request_id is required")
        if self.next_cursor is not None and (
            not isinstance(self.next_cursor, str) or not self.next_cursor.strip()
        ):
            raise ValueError("next_cursor must be None or a non-empty string")
        if type(self.partial) is not bool:
            raise TypeError("partial must be a strict boolean")
        if self.partial and self.next_cursor is None:
            raise ValueError("partial page must provide a continuation cursor")


@dataclass(frozen=True, slots=True)
class ProviderContractPolicy:
    supported_schema_versions: frozenset[str]
    max_pages: int = 100
    max_retries: int = 2
    max_retry_after_seconds: float = 30.0
    retry_backoff_base_seconds: float = 0.25
    retry_backoff_max_seconds: float = 5.0
    failure_threshold: int = 3
    recovery_timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not isinstance(self.supported_schema_versions, frozenset) or not self.supported_schema_versions:
            raise ValueError("supported_schema_versions must be a non-empty frozenset")
        if any(not isinstance(item, str) or not item.strip() for item in self.supported_schema_versions):
            raise ValueError("schema versions must be non-empty strings")
        for name, value in (
            ("max_pages", self.max_pages),
            ("failure_threshold", self.failure_threshold),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if isinstance(self.max_retries, bool) or not isinstance(self.max_retries, int) or self.max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        for name, value in (
            ("max_retry_after_seconds", self.max_retry_after_seconds),
            ("retry_backoff_base_seconds", self.retry_backoff_base_seconds),
            ("retry_backoff_max_seconds", self.retry_backoff_max_seconds),
            ("recovery_timeout_seconds", self.recovery_timeout_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be finite and positive")
            if not math.isfinite(float(value)) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")


class ProviderContractRunner(Generic[T]):
    """Validate page sequences and apply bounded retry/circuit-breaker policy.

    The adapter owns HTTP status parsing and must classify 429/503 and other
    transient failures as ProviderRequestError(retryable=True). Non-transient
    failures must be marked retryable=False. Identity must return a stable,
    non-empty key for each record.
    """

    def __init__(
        self,
        policy: ProviderContractPolicy,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not isinstance(policy, ProviderContractPolicy):
            raise TypeError("policy must be ProviderContractPolicy")
        self.policy = policy
        self._monotonic = monotonic
        self._sleep = sleep
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    def _enter(self) -> None:
        now = self._monotonic()
        with self._lock:
            if self._opened_at is None:
                return
            if now - self._opened_at < self.policy.recovery_timeout_seconds:
                raise ProviderCircuitOpen("provider circuit is open")
            if self._probe_in_flight:
                raise ProviderCircuitOpen("provider recovery probe is already in progress")
            self._probe_in_flight = True

    def _success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    def _failure(self) -> None:
        now = self._monotonic()
        with self._lock:
            self._failures += 1
            self._probe_in_flight = False
            if self._failures >= self.policy.failure_threshold:
                # A failed half-open probe restarts the full recovery interval.
                self._opened_at = now

    def _fetch_page(self, fetch_page: Callable[[str | None], ProviderPage[T]],
                    cursor: str | None) -> ProviderPage[T]:
        retries = 0
        while True:
            try:
                return fetch_page(cursor)
            except ProviderRequestError as exc:
                if not exc.retryable or retries >= self.policy.max_retries:
                    raise
                delay = exc.retry_after_seconds
                if delay is None:
                    delay = min(
                        self.policy.retry_backoff_base_seconds * (2 ** retries),
                        self.policy.retry_backoff_max_seconds,
                    )
                if (isinstance(delay, bool) or not isinstance(delay, (int, float))
                        or not math.isfinite(float(delay)) or delay < 0):
                    raise ProviderContractError("Retry-After must be finite and non-negative") from exc
                if delay > self.policy.max_retry_after_seconds:
                    raise ProviderContractError("Retry-After exceeds configured policy") from exc
                retries += 1
                if delay:
                    self._sleep(float(delay))

    def fetch_all(
        self,
        fetch_page: Callable[[str | None], ProviderPage[T]],
        *,
        identity: Callable[[T], str],
    ) -> tuple[T, ...]:
        if not callable(fetch_page) or not callable(identity):
            raise TypeError("fetch_page and identity must be callable")
        self._enter()
        try:
            records: list[T] = []
            seen_ids: set[str] = set()
            seen_cursors: set[str] = set()
            seen_request_ids: set[str] = set()
            cursor: str | None = None
            for _page_number in range(self.policy.max_pages):
                if cursor is not None:
                    if cursor in seen_cursors:
                        raise ProviderContractError("provider repeated a pagination cursor")
                    seen_cursors.add(cursor)
                page = self._fetch_page(fetch_page, cursor)
                if not isinstance(page, ProviderPage):
                    raise ProviderContractError("provider must return ProviderPage")
                if page.schema_version not in self.policy.supported_schema_versions:
                    raise ProviderContractError("provider schema version is unsupported")
                if page.request_id in seen_request_ids:
                    raise ProviderContractError("provider repeated a request id")
                seen_request_ids.add(page.request_id)
                if not page.records and page.next_cursor is not None:
                    raise ProviderContractError("empty page cannot advertise a continuation cursor")
                for record in page.records:
                    key = identity(record)
                    if not isinstance(key, str) or not key.strip():
                        raise ProviderContractError("record identity must be a non-empty string")
                    if key in seen_ids:
                        raise ProviderContractError("provider returned a duplicate record")
                    seen_ids.add(key)
                    records.append(record)
                if page.next_cursor is None:
                    self._success()
                    return tuple(records)
                if page.next_cursor in seen_cursors or page.next_cursor == cursor:
                    raise ProviderContractError("provider repeated a pagination cursor")
                cursor = page.next_cursor
            raise ProviderContractError("provider exceeded the configured page limit")
        except Exception:
            self._failure()
            raise
