import threading

import pytest

from nexora.api_security import (
    InMemorySlidingWindowStore,
    RateLimitBackendUnavailable,
    RateLimitPolicy,
    TenantRateLimiter,
    correlation_id,
    rate_limit_headers,
    validate_pagination,
    validate_request_size,
)


def test_tenant_limits_are_isolated():
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(2, 60))
    assert limiter.check("tenant-a", now=1).allowed
    assert limiter.check("tenant-a", now=2).allowed
    assert not limiter.check("tenant-a", now=3).allowed
    assert limiter.check("tenant-b", now=3).allowed


def test_sliding_window_expires_old_requests():
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(1, 10))
    assert limiter.check("tenant-a", now=1).allowed
    assert not limiter.check("tenant-a", now=5).allowed
    assert limiter.check("tenant-a", now=11).allowed


def test_limit_decision_has_retry_after_and_safe_headers():
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(1, 10))
    limiter.check("tenant-a", now=1)
    denied = limiter.check("tenant-a", now=2)
    assert denied.retry_after_seconds == 9
    assert rate_limit_headers(denied)["Retry-After"] == "9"
    assert rate_limit_headers(denied)["X-RateLimit-Remaining"] == "0"


@pytest.mark.parametrize("tenant", ["", " tenant", "tenant ", "../x", None, 7, "x" * 129])
def test_invalid_tenant_ids_are_rejected(tenant):
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(1, 1))
    with pytest.raises(ValueError):
        limiter.check(tenant, now=1)


def test_multi_instance_mode_rejects_process_local_store():
    with pytest.raises(ValueError, match="shared atomic"):
        TenantRateLimiter(
            InMemorySlidingWindowStore(), RateLimitPolicy(1, 1), require_shared_store=True
        )


def test_store_capacity_fails_closed():
    store = InMemorySlidingWindowStore(max_tenants=1)
    limiter = TenantRateLimiter(store, RateLimitPolicy(1, 60))
    assert limiter.check("tenant-a", now=1).allowed
    with pytest.raises(RateLimitBackendUnavailable):
        limiter.check("tenant-b", now=1)


@pytest.mark.parametrize("invalid_now", [float("nan"), float("inf"), True, "1", None])
def test_invalid_clock_is_rejected(invalid_now):
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(1, 1))
    with pytest.raises(ValueError, match="finite number"):
        limiter.check("tenant-a", now=invalid_now)


@pytest.mark.parametrize("kwargs", [
    {"requests": 0}, {"requests": True}, {"window_seconds": 0},
    {"window_seconds": float("inf")}, {"window_seconds": True},
])
def test_invalid_rate_policies_are_rejected(kwargs):
    values = {"requests": 10, "window_seconds": 60}
    values.update(kwargs)
    with pytest.raises(ValueError):
        RateLimitPolicy(**values)


@pytest.mark.parametrize("content_length", [-1, True, "10"])
def test_malformed_content_length_is_rejected(content_length):
    with pytest.raises(ValueError):
        validate_request_size(content_length, maximum_bytes=1024)


def test_oversized_request_is_rejected():
    with pytest.raises(ValueError, match="size limit"):
        validate_request_size(1025, maximum_bytes=1024)


def test_missing_content_length_is_allowed_for_streaming_layer_to_bound():
    validate_request_size(None, maximum_bytes=1024)


@pytest.mark.parametrize("page,page_size", [(0, 10), (1, 0), (1, 101), (True, 1), (1, True)])
def test_invalid_pagination_is_rejected(page, page_size):
    with pytest.raises(ValueError):
        validate_pagination(page, page_size)


def test_valid_pagination_is_preserved():
    assert validate_pagination(2, 50, maximum_page_size=100) == (2, 50)


def test_correlation_id_generated_and_validated():
    generated = correlation_id()
    assert len(generated) == 32
    assert correlation_id("trace-123") == "trace-123"


@pytest.mark.parametrize("candidate", ["bad id", "x" * 65, "../secret"])
def test_invalid_correlation_id_is_not_echoed(candidate):
    with pytest.raises(ValueError):
        correlation_id(candidate)



def test_concurrent_requests_cannot_exceed_tenant_limit():
    limiter = TenantRateLimiter(InMemorySlidingWindowStore(), RateLimitPolicy(3, 60))
    barrier = threading.Barrier(12)
    outcomes = []
    lock = threading.Lock()

    def request(index):
        barrier.wait()
        allowed = limiter.check("tenant-concurrent", now=10).allowed
        with lock:
            outcomes.append(allowed)

    threads = [threading.Thread(target=request, args=(i,)) for i in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert all(not thread.is_alive() for thread in threads)
    assert sum(outcomes) == 3


def test_backend_exception_fails_closed():
    class BrokenStore:
        is_shared = True

        def consume(self, tenant_id, now, policy):
            raise OSError("storage unavailable")

    limiter = TenantRateLimiter(BrokenStore(), RateLimitPolicy(1, 60))
    with pytest.raises(RateLimitBackendUnavailable):
        limiter.check("tenant-a", now=1)
