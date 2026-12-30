from __future__ import annotations

import pytest

from nexora.data.provider_contracts import (
    ProviderCircuitOpen,
    ProviderContractError,
    ProviderContractPolicy,
    ProviderContractRunner,
    ProviderPage,
    ProviderRequestError,
)


def policy(**overrides):
    values = dict(
        supported_schema_versions=frozenset({"v1"}),
        max_pages=5,
        max_retries=2,
        max_retry_after_seconds=5,
        failure_threshold=2,
        recovery_timeout_seconds=10,
    )
    values.update(overrides)
    return ProviderContractPolicy(**values)


def runner(**overrides):
    return ProviderContractRunner(policy(**overrides))


def page(records, request_id, next_cursor=None, *, schema_version="v1", partial=False):
    return ProviderPage(
        tuple(records), schema_version, request_id,
        next_cursor=next_cursor, partial=partial,
    )


def test_provider_contract_walks_all_pages_and_accepts_explicit_partial_page():
    responses = {
        None: page(({"id": "a"},), "request-1", "cursor-2", partial=True),
        "cursor-2": page(({"id": "b"},), "request-2"),
    }
    calls = []
    result = runner().fetch_all(
        lambda cursor: calls.append(cursor) or responses[cursor],
        identity=lambda item: item["id"],
    )
    assert [item["id"] for item in result] == ["a", "b"]
    assert calls == [None, "cursor-2"]


def test_provider_contract_rejects_repeated_cursor_and_duplicate_records():
    repeated = runner()
    calls = [0]

    def repeated_cursor(_cursor):
        calls[0] += 1
        return page(({"id": str(calls[0])},), f"request-{calls[0]}", "same")

    with pytest.raises(ProviderContractError, match="pagination cursor"):
        repeated.fetch_all(repeated_cursor, identity=lambda item: item["id"])

    duplicate = runner()
    responses = {
        None: page(({"id": "same"},), "request-1", "next"),
        "next": page(({"id": "same"},), "request-2"),
    }
    with pytest.raises(ProviderContractError, match="duplicate record"):
        duplicate.fetch_all(lambda cursor: responses[cursor], identity=lambda item: item["id"])


@pytest.mark.parametrize(
    "bad_page",
    [
        page(({"id": "a"},), "request-1", schema_version="v2"),
        page(({"id": "a"},), "request-1"),
    ],
)
def test_provider_contract_rejects_schema_drift_and_duplicate_request_ids(bad_page):
    calls = iter((page(({"id": "a"},), "request-1", "next"), bad_page))
    with pytest.raises(ProviderContractError):
        runner().fetch_all(lambda _cursor: next(calls), identity=lambda item: item["id"])


def test_provider_contract_rejects_empty_continuation_and_page_limit():
    with pytest.raises(ProviderContractError, match="empty page"):
        runner().fetch_all(
            lambda _cursor: page((), "request-1", "next"),
            identity=lambda item: item["id"],
        )

    pages = {
        None: page(({"id": "a"},), "request-1", "c1"),
        "c1": page(({"id": "b"},), "request-2", "c2"),
    }
    with pytest.raises(ProviderContractError, match="page limit"):
        runner(max_pages=2).fetch_all(lambda cursor: pages[cursor], identity=lambda item: item["id"])


def test_provider_contract_retries_transient_rate_limit_and_honors_retry_after():
    delays = []
    attempts = 0

    def fetch(_cursor):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ProviderRequestError("rate limited", retryable=True, retry_after_seconds=2)
        return page(({"id": "a"},), "request-1")

    contract = ProviderContractRunner(policy(), sleep=delays.append)
    result = contract.fetch_all(fetch, identity=lambda item: item["id"])
    assert result == ({"id": "a"},)
    assert attempts == 2
    assert delays == [2.0]


def test_provider_contract_does_not_retry_nontransient_or_excessive_retry_after():
    attempts = 0

    def permanent(_cursor):
        nonlocal attempts
        attempts += 1
        raise ProviderRequestError("bad request", retryable=False)

    with pytest.raises(ProviderRequestError):
        runner().fetch_all(permanent, identity=lambda item: item["id"])
    assert attempts == 1

    def excessive(_cursor):
        raise ProviderRequestError("rate limited", retryable=True, retry_after_seconds=6)

    with pytest.raises(ProviderContractError, match="Retry-After exceeds"):
        runner().fetch_all(excessive, identity=lambda item: item["id"])


def test_provider_contract_enforces_retry_budget():
    attempts = 0

    def unavailable(_cursor):
        nonlocal attempts
        attempts += 1
        raise ProviderRequestError("unavailable", retryable=True)

    with pytest.raises(ProviderRequestError):
        runner(max_retries=2).fetch_all(unavailable, identity=lambda item: item["id"])
    assert attempts == 3


def test_provider_contract_circuit_breaker_opens_and_recovers_after_probe():
    clock = [0.0]
    contract = ProviderContractRunner(
        policy(failure_threshold=1, recovery_timeout_seconds=10),
        monotonic=lambda: clock[0],
        sleep=lambda _delay: None,
    )

    def down(_cursor):
        raise ProviderRequestError("provider unavailable", retryable=False)

    with pytest.raises(ProviderRequestError):
        contract.fetch_all(down, identity=lambda item: item["id"])
    with pytest.raises(ProviderCircuitOpen):
        contract.fetch_all(lambda _cursor: page(({"id": "a"},), "r1"), identity=lambda item: item["id"])

    clock[0] = 10.0
    result = contract.fetch_all(
        lambda _cursor: page(({"id": "recovered"},), "r2"),
        identity=lambda item: item["id"],
    )
    assert result == ({"id": "recovered"},)
    assert contract.fetch_all(
        lambda _cursor: page(({"id": "healthy"},), "r3"),
        identity=lambda item: item["id"],
    ) == ({"id": "healthy"},)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_pages": 0},
        {"max_retries": -1},
        {"failure_threshold": 0},
        {"max_retry_after_seconds": float("inf")},
    ],
)
def test_provider_contract_policy_rejects_invalid_limits(kwargs):
    with pytest.raises(ValueError):
        policy(**kwargs)



def test_provider_contract_failed_recovery_probe_restarts_cooldown():
    clock = [0.0]
    contract = ProviderContractRunner(
        policy(failure_threshold=1, recovery_timeout_seconds=10),
        monotonic=lambda: clock[0],
        sleep=lambda _delay: None,
    )

    def down(_cursor):
        raise ProviderRequestError("provider unavailable", retryable=False)

    with pytest.raises(ProviderRequestError):
        contract.fetch_all(down, identity=lambda item: item["id"])
    clock[0] = 10.0
    with pytest.raises(ProviderRequestError):
        contract.fetch_all(down, identity=lambda item: item["id"])
    clock[0] = 19.0
    with pytest.raises(ProviderCircuitOpen):
        contract.fetch_all(
            lambda _cursor: page(({"id": "early"},), "early"),
            identity=lambda item: item["id"],
        )
    clock[0] = 20.0
    assert contract.fetch_all(
        lambda _cursor: page(({"id": "healthy"},), "healthy"),
        identity=lambda item: item["id"],
    ) == ({"id": "healthy"},)


@pytest.mark.parametrize("retry_after", [-1, float("nan"), float("inf"), True])
def test_provider_contract_rejects_invalid_retry_after(retry_after):
    def invalid(_cursor):
        raise ProviderRequestError(
            "rate limited", retryable=True, retry_after_seconds=retry_after,
        )

    with pytest.raises(ProviderContractError, match="Retry-After must be finite"):
        runner().fetch_all(invalid, identity=lambda item: item["id"])



def test_provider_contract_uses_capped_exponential_backoff_without_retry_after():
    delays = []
    attempts = [0]

    def intermittent(_cursor):
        attempts[0] += 1
        if attempts[0] < 4:
            raise ProviderRequestError("temporary outage", retryable=True)
        return page(({"id": "recovered"},), "recovered")

    contract = ProviderContractRunner(
        policy(max_retries=3, retry_backoff_base_seconds=0.25, retry_backoff_max_seconds=0.4),
        sleep=delays.append,
    )
    result = contract.fetch_all(intermittent, identity=lambda item: item["id"])
    assert result == ({"id": "recovered"},)
    assert delays == [0.25, 0.4, 0.4]
