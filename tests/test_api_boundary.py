from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from nexora.api import NexoraAPI
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)


class Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        if token != "valid-token":
            raise ValueError("invalid")
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=900, not_before=900, expires_at=1200,
            token_id="jti-1", mfa_authenticated_at=990,
        )


class Memberships:
    def __init__(self, scopes=frozenset({"portfolio:read", "market:read"})):
        self.scopes = scopes

    def get_membership(self, *, subject, tenant_id):
        if subject != "user-1" or tenant_id != "tenant-a":
            return None
        return TenantMembership(
            subject, tenant_id, frozenset({"analyst"}),
            self.scopes, True,
        )


def api(market_store=None, portfolio_store=None, *, membership_lifecycle_store=None, membership_scopes=frozenset({"market:read", "portfolio:read"}), rate_limiter=None, maximum_request_bytes=1_048_576, require_shared_rate_limit_store=False):
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(membership_scopes),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    return NexoraAPI(
        boundary, clock=lambda: 1000,
        market_observation_store=market_store,
        portfolio_store=portfolio_store,
        membership_lifecycle_store=membership_lifecycle_store,
        rate_limiter=rate_limiter,
        maximum_request_bytes=maximum_request_bytes,
        require_shared_rate_limit_store=require_shared_rate_limit_store,
    )


def request(app, path, *, method="GET", token=None, tenant=None, query=None, headers=None, content_length=None, body=None):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path}
    if query is not None:
        environ["QUERY_STRING"] = query
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if tenant is not None:
        environ["HTTP_X_TENANT_ID"] = tenant
    if headers:
        environ.update(headers)
    if body is not None:
        raw_body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        environ["wsgi.input"] = io.BytesIO(raw_body)
        environ["CONTENT_LENGTH"] = str(len(raw_body))
        environ["CONTENT_TYPE"] = "application/json"
    elif method == "POST":
        environ["wsgi.input"] = io.BytesIO(b"")
        environ["CONTENT_LENGTH"] = "0"
    if content_length is not None:
        environ["CONTENT_LENGTH"] = content_length
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    captured["body"] = json.loads(body)
    return captured


def test_health_is_public_but_never_enables_live_execution():
    result = request(api(), "/health")
    assert result["status"] == "200 OK"
    assert result["body"]["live_execution"] is False
    assert result["headers"]["Cache-Control"] == "no-store"
    assert result["headers"]["X-Frame-Options"] == "DENY"
    assert result["headers"]["X-Content-Type-Options"] == "nosniff"
    assert result["headers"]["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    assert result["headers"]["Cross-Origin-Resource-Policy"] == "same-origin"


def test_session_uses_server_side_tenant_membership_and_scopes():
    result = request(api(), "/v1/session", token="valid-token", tenant="tenant-a")
    assert result["status"] == "200 OK"
    assert result["body"]["roles"] == ["analyst"]
    assert result["body"]["scopes"] == ["market:read", "portfolio:read"]


def test_session_rejects_missing_token_and_cross_tenant_access():
    assert request(api(), "/v1/session", tenant="tenant-a")["status"] == "401 Unauthorized"
    assert request(api(), "/v1/session", token="valid-token", tenant="tenant-b")["status"] == "401 Unauthorized"


def test_session_rejects_invalid_token_and_does_not_disclose_auth_details():
    result = request(api(), "/v1/session", token="bad-token", tenant="tenant-a")
    assert result["status"] == "401 Unauthorized"
    assert result["body"] == {"error": "authentication_failed"}


def test_sensitive_routes_are_not_exposed_and_methods_are_restricted():
    assert request(api(), "/v1/portfolio")["status"] == "404 Not Found"
    assert request(api(), "/v1/session", method="POST", token="valid-token", tenant="tenant-a")["status"] == "405 Method Not Allowed"


class FakeMarketStore:
    def __init__(self, *, error=None):
        self.error = error
        self.calls = []

    def list_page(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        now = datetime(2026, 12, 7, tzinfo=timezone.utc)
        observation = SimpleNamespace(
            observed_at=now,
            observation_id=uuid4(),
            instrument_id=kwargs["instrument_id"],
            interval_code=kwargs["interval_code"],
            source_id="licensed-provider",
            fetched_at=now,
            open=Decimal("1.1000000000"),
            high=Decimal("1.2000000000"),
            low=Decimal("1.0000000000"),
            close=Decimal("1.1500000000"),
            volume=Decimal("100.0000000000"),
            quality_status="accepted",
        )
        return SimpleNamespace(
            observations=(observation,),
            next_cursor=None,
            has_more=False,
        )


def market_query():
    return (
        "instrument_id=12345678-1234-5678-1234-567812345678"
        "&interval_code=1h&start_at=2026-12-01T00%3A00%3A00Z"
        "&end_at=2026-12-08T00%3A00%3A00Z&page_size=100"
    )


def test_market_data_endpoint_returns_decimal_strings_and_display_purpose():
    store = FakeMarketStore()
    result = request(
        api(store), "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a", query=market_query(),
    )
    assert result["status"] == "200 OK"
    row = result["body"]["observations"][0]
    assert row["close"] == "1.1500000000"
    assert row["volume"] == "100.0000000000"
    assert result["body"]["purpose"] == "display"
    assert result["body"]["has_more"] is False
    assert result["headers"]["Cache-Control"] == "no-store"
    assert store.calls[0]["tenant_id"] == "tenant-a"
    assert store.calls[0]["bearer_token"] == "valid-token"
    assert store.calls[0]["purpose"].value == "display"
    assert store.calls[0]["page_size"] == 100


def test_market_data_endpoint_requires_authentication_and_configured_store():
    assert request(
        api(FakeMarketStore()), "/v1/market-data/observations",
        tenant="tenant-a", query=market_query(),
    )["status"] == "401 Unauthorized"
    assert request(
        api(), "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a", query=market_query(),
    )["status"] == "404 Not Found"


@pytest.mark.parametrize(
    "query",
    [
        "instrument_id=bad&interval_code=1h&start_at=2026-12-01T00:00:00Z&end_at=2026-12-08T00:00:00Z",
        "instrument_id=12345678-1234-5678-1234-567812345678&interval_code=1h&start_at=2026-12-01T00:00:00&end_at=2026-12-08T00:00:00Z",
        market_query() + "&page_size=10",
        market_query() + "&unknown=value",
        market_query() + "&cursor_observed_at=2026-12-03T00:00:00Z",
        market_query() + "&" + "&".join(f"extra{i}=1" for i in range(20)),
    ],
)
def test_market_data_endpoint_rejects_malformed_or_ambiguous_queries(query):
    result = request(
        api(FakeMarketStore()), "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a", query=query,
    )
    assert result["status"] == "400 Bad Request"
    assert result["body"] == {"error": "invalid_request"}


def test_market_data_endpoint_maps_authorization_and_backend_errors_safely():
    denied = request(
        api(FakeMarketStore(error=PermissionError("private detail"))),
        "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a", query=market_query(),
    )
    assert denied["status"] == "403 Forbidden"
    assert denied["body"] == {"error": "access_denied"}

    unavailable = request(
        api(FakeMarketStore(error=RuntimeError("database secret"))),
        "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a", query=market_query(),
    )
    assert unavailable["status"] == "503 Service Unavailable"
    assert unavailable["body"] == {"error": "market_data_unavailable"}


class FakePortfolioStore:
    def __init__(self, *, error=None):
        self.error = error
        self.calls = []

    def list_page(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        now = datetime(2026, 12, 7, tzinfo=timezone.utc)
        portfolio = SimpleNamespace(
            portfolio_id=uuid4(),
            name="Institutional EUR Portfolio",
            base_currency="EUR",
            version=3,
            created_at=now - timedelta(days=30),
            updated_at=now,
        )
        return SimpleNamespace(
            portfolios=(portfolio,),
            next_cursor=None,
            has_more=False,
        )


def test_portfolio_endpoint_returns_tenant_scoped_read_only_page():
    store = FakePortfolioStore()
    result = request(
        api(portfolio_store=store), "/v1/portfolios",
        token="valid-token", tenant="tenant-a", query="page_size=25",
    )
    assert result["status"] == "200 OK"
    portfolio = result["body"]["portfolios"][0]
    assert portfolio["name"] == "Institutional EUR Portfolio"
    assert portfolio["base_currency"] == "EUR"
    assert portfolio["version"] == 3
    assert result["body"]["has_more"] is False
    assert store.calls[0]["tenant_id"] == "tenant-a"
    assert store.calls[0]["bearer_token"] == "valid-token"
    assert store.calls[0]["page_size"] == 25
    assert result["headers"]["Cache-Control"] == "no-store"


def test_portfolio_endpoint_rejects_bad_cursor_and_handles_permissions():
    malformed = request(
        api(portfolio_store=FakePortfolioStore()), "/v1/portfolios",
        token="valid-token", tenant="tenant-a",
        query="cursor_updated_at=2026-12-01T00%3A00%3A00Z",
    )
    assert malformed["status"] == "400 Bad Request"

    denied = request(
        api(portfolio_store=FakePortfolioStore(error=PermissionError("private"))),
        "/v1/portfolios", token="valid-token", tenant="tenant-a",
    )
    assert denied["status"] == "403 Forbidden"
    assert denied["body"] == {"error": "access_denied"}


def test_portfolio_endpoint_is_absent_without_store_configuration():
    result = request(
        api(), "/v1/portfolios", token="valid-token", tenant="tenant-a",
    )
    assert result["status"] == "404 Not Found"



def test_api_rate_limit_returns_429_and_safe_retry_headers():
    from nexora.api_security import InMemorySlidingWindowStore, RateLimitPolicy, TenantRateLimiter

    limiter = TenantRateLimiter(
        InMemorySlidingWindowStore(), RateLimitPolicy(requests=1, window_seconds=60)
    )
    app = api(rate_limiter=limiter)
    first = request(app, "/v1/session", token="valid-token", tenant="tenant-a")
    second = request(app, "/v1/session", token="valid-token", tenant="tenant-a")
    assert first["status"] == "200 OK"
    assert first["headers"]["X-RateLimit-Limit"] == "1"
    assert first["headers"]["X-RateLimit-Remaining"] == "0"
    assert second["status"] == "429 Too Many Requests"
    assert second["body"] == {"error": "rate_limit_exceeded"}
    assert second["headers"]["Retry-After"] == "60"
    assert second["headers"]["X-RateLimit-Remaining"] == "0"


def test_api_fails_closed_when_shared_rate_limit_backend_is_unavailable():
    from nexora.api_security import RateLimitPolicy, TenantRateLimiter

    class BrokenSharedStore:
        is_shared = True

        def consume(self, tenant_id, now, policy):
            raise OSError("database unavailable")

    limiter = TenantRateLimiter(BrokenSharedStore(), RateLimitPolicy(10, 60))
    result = request(
        api(rate_limiter=limiter), "/v1/session",
        token="valid-token", tenant="tenant-a",
    )
    assert result["status"] == "503 Service Unavailable"
    assert result["body"] == {"error": "rate_limit_unavailable"}


def test_api_requires_shared_store_when_multi_worker_mode_is_enabled():
    with pytest.raises(ValueError, match="shared atomic"):
        from nexora.api_security import InMemorySlidingWindowStore, RateLimitPolicy, TenantRateLimiter
        api(rate_limiter=TenantRateLimiter(
            InMemorySlidingWindowStore(), RateLimitPolicy(10, 60)
        ), require_shared_rate_limit_store=True)


def test_api_enforces_request_size_and_content_length_syntax():
    app = api(maximum_request_bytes=64)
    oversized = request(app, "/health", content_length="65")
    malformed = request(app, "/health", content_length="1x")
    excessive_digits = request(app, "/health", content_length="9" * 5000)
    assert oversized["status"] == "413 Payload Too Large"
    assert oversized["body"] == {"error": "request_too_large"}
    assert malformed["status"] == "400 Bad Request"
    assert malformed["body"] == {"error": "invalid_content_length"}
    assert excessive_digits["status"] == "413 Payload Too Large"
    assert excessive_digits["body"] == {"error": "request_too_large"}


def test_api_propagates_valid_correlation_id_and_replaces_invalid_value():
    valid = request(
        api(), "/health", headers={"HTTP_X_CORRELATION_ID": "trace-2026-01"}
    )
    invalid = request(
        api(), "/health", headers={"HTTP_X_CORRELATION_ID": "untrusted value"}
    )
    assert valid["headers"]["X-Correlation-ID"] == "trace-2026-01"
    assert invalid["headers"]["X-Correlation-ID"] != "untrusted value"
    assert len(invalid["headers"]["X-Correlation-ID"]) == 32


def test_api_rejects_transfer_encoding_without_trusting_streamed_length():
    result = request(
        api(), "/health", headers={"HTTP_TRANSFER_ENCODING": "chunked"}
    )
    assert result["status"] == "400 Bad Request"
    assert result["body"] == {"error": "unsupported_transfer_encoding"}


def test_api_rejects_market_data_page_size_above_hard_limit():
    result = request(
        api(FakeMarketStore()), "/v1/market-data/observations",
        token="valid-token", tenant="tenant-a",
        query=market_query().replace("page_size=100", "page_size=101"),
    )
    assert result["status"] == "400 Bad Request"


def test_wsgi_streaming_body_reader_enforces_byte_cap():
    from io import BytesIO

    from nexora.api.app import RequestBodyTooLarge, _BoundedInput

    bounded = _BoundedInput(BytesIO(b"12345"), maximum_bytes=4)
    with pytest.raises(RequestBodyTooLarge):
        bounded.read()


def test_api_rejects_all_unconsumed_request_bodies_and_unknown_length_streams():
    body = request(api(), "/health", content_length="1")
    unknown = request(
        api(), "/health", headers={"wsgi.input_terminated": True}
    )
    assert body["status"] == "400 Bad Request"
    assert body["body"] == {"error": "request_body_not_supported"}
    assert unknown["status"] == "411 Length Required"
    assert unknown["body"] == {"error": "content_length_required"}


class NeverRevoked:
    def register_session_and_check(
        self, *, issuer: str, token_id: str, subject: str,
        tenant_id: str, expires_at: int,
    ) -> bool:
        return False


class FakeMembershipLifecycleStore:
    def __init__(self, *, replayed=False):
        self.calls = []
        self.replayed = replayed

    def create_invitation(self, principal, **kwargs):
        self.calls.append(("create", principal, kwargs))
        return SimpleNamespace(
            invitation_id=uuid4(),
            invitation_token=None if self.replayed else "a" * 43,
            replayed=self.replayed,
            tenant_id=kwargs.get("tenant_id", "tenant-a"),
            target_subject=kwargs["target_subject"], role_code=kwargs["role_code"],
            expires_at=kwargs["expires_at"],
        )

    def approve_invitation(self, principal, **kwargs):
        self.calls.append(("approve", principal, kwargs))
        return True

    def accept_invitation(self, bearer_token, **kwargs):
        self.calls.append(("accept", bearer_token, kwargs))
        return SimpleNamespace(
            tenant_id=kwargs["tenant_id"], subject="user-1", role_code="analyst"
        )

    def suspend_member(self, principal, **kwargs):
        self.calls.append(("suspend", principal, kwargs))
        return kwargs["expected_version"] + 1

    def offboard_member(self, principal, **kwargs):
        self.calls.append(("offboard", principal, kwargs))
        return kwargs["expected_version"] + 1

    def cancel_invitation(self, principal, **kwargs):
        self.calls.append(("cancel_invitation", principal, kwargs))
        return True

    def request_role_change(self, principal, **kwargs):
        self.calls.append(("request_role_change", principal, kwargs))
        return uuid4()

    def approve_governance_request(self, principal, **kwargs):
        self.calls.append(("approve_governance_request", principal, kwargs))
        return 7

    def submit_recovery_case(self, bearer_token, **kwargs):
        self.calls.append(("submit_recovery_case", bearer_token, kwargs))
        return uuid4()

    def review_recovery_case(self, principal, **kwargs):
        self.calls.append(("review_recovery_case", principal, kwargs))
        return True


def test_membership_invitation_route_returns_single_use_token_and_correlation():
    store = FakeMembershipLifecycleStore()
    result = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a",
        headers={"HTTP_IDEMPOTENCY_KEY": "idempotency-key-0001"},
        body={
            "target_subject": "user-2", "role_code": "analyst",
            "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
        },
    )
    assert result["status"] == "201 Created"
    assert result["body"]["target_subject"] == "user-2"
    assert result["body"]["role_code"] == "analyst"
    assert result["body"]["invitation_token"] == "a" * 43
    assert result["body"]["replayed"] is False
    assert store.calls[0][0] == "create"
    assert store.calls[0][2]["idempotency_key"] == "idempotency-key-0001"
    assert store.calls[0][2]["correlation_id"]


def test_membership_approval_suspend_and_offboard_routes_are_explicit():
    store = FakeMembershipLifecycleStore()
    invitation_id = uuid4()
    approved = request(
        api(membership_lifecycle_store=store),
        f"/v1/identity/invitations/{invitation_id}/approve",
        method="POST", token="valid-token", tenant="tenant-a",
    )
    assert approved["status"] == "200 OK"
    assert approved["body"] == {"approved": True}

    suspended = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/members/suspend", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"target_subject": "user-2", "expected_version": 4},
    )
    assert suspended["status"] == "200 OK"
    assert suspended["body"] == {"subject": "user-2", "status": "suspended", "version": 5}

    offboarded = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/members/offboard", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"target_subject": "user-2", "expected_version": 5},
    )
    assert offboarded["status"] == "200 OK"
    assert offboarded["body"]["status"] == "disabled"
    assert [call[0] for call in store.calls] == ["approve", "suspend", "offboard"]


def test_invitation_acceptance_uses_pre_membership_verifier_boundary():
    store = FakeMembershipLifecycleStore()
    result = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/invitations/accept", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"invitation_token": "x" * 43},
    )
    assert result["status"] == "200 OK"
    assert result["body"] == {
        "accepted": True, "tenant_id": "tenant-a",
        "subject": "user-1", "role_code": "analyst",
    }
    assert store.calls[0][0] == "accept"


@pytest.mark.parametrize("body", [
    b'{"target_subject":"a","target_subject":"b","role_code":"viewer","expires_at":"2026-12-24T12:00:00Z","reason_code":"business_need"}',
    {"target_subject": "a", "role_code": "unknown", "expires_at": "2026-12-24T12:00:00Z"},
    ["not", "an", "object"],
])
def test_membership_routes_reject_duplicate_keys_unknown_fields_and_non_object_json(body):
    store = FakeMembershipLifecycleStore()
    result = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a", body=body,
    )
    assert result["status"] == "400 Bad Request"


def test_membership_write_routes_reject_cookie_auth_and_missing_store():
    cookie = request(
        api(membership_lifecycle_store=FakeMembershipLifecycleStore()),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a",
        headers={"HTTP_COOKIE": "session=not-supported"},
        body={
            "target_subject": "user-2", "role_code": "viewer",
            "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
        },
    )
    assert cookie["status"] == "400 Bad Request"
    unavailable = request(
        api(), "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a",
        body={
            "target_subject": "user-2", "role_code": "viewer",
            "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
        },
    )
    assert unavailable["status"] == "404 Not Found"


def test_membership_routes_reject_query_strings_and_oversized_bodies():
    store = FakeMembershipLifecycleStore()
    payload = {
        "target_subject": "user-2", "role_code": "viewer",
        "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
    }
    query = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a", query="role=tenant_admin",
        body=payload,
    )
    assert query["status"] == "400 Bad Request"

    oversized = request(
        api(membership_lifecycle_store=store, maximum_request_bytes=32),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a", body=payload,
    )
    assert oversized["status"] == "413 Payload Too Large"


def test_market_data_and_portfolio_reads_require_server_derived_scopes():
    no_market_scope = request(
        api(FakeMarketStore(), membership_scopes=frozenset({"portfolio:read"})),
        "/v1/market-data/observations", token="valid-token",
        tenant="tenant-a", query=market_query(),
    )
    assert no_market_scope["status"] == "403 Forbidden"

    no_portfolio_scope = request(
        api(portfolio_store=FakePortfolioStore(), membership_scopes=frozenset({"market:read"})),
        "/v1/portfolios", token="valid-token", tenant="tenant-a",
    )
    assert no_portfolio_scope["status"] == "403 Forbidden"


def test_invitation_creation_requires_idempotency_key():
    result = request(
        api(membership_lifecycle_store=FakeMembershipLifecycleStore()),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a",
        body={
            "target_subject": "user-2", "role_code": "viewer",
            "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
        },
    )
    assert result["status"] == "400 Bad Request"


def test_invitation_idempotency_replay_never_redelivers_raw_token():
    store = FakeMembershipLifecycleStore(replayed=True)
    result = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/invitations", method="POST",
        token="valid-token", tenant="tenant-a",
        headers={"HTTP_IDEMPOTENCY_KEY": "idempotency-key-0001"},
        body={
            "target_subject": "user-2", "role_code": "analyst",
            "expires_at": "2026-12-24T12:00:00Z", "reason_code": "business_need",
        },
    )
    assert result["status"] == "200 OK"
    assert result["body"]["replayed"] is True
    assert result["body"]["invitation_token"] is None


@pytest.mark.parametrize("path", [
    "/v1/identity/invitations",
    "/v1/identity/invitations/accept",
    "/v1/identity/members/suspend",
])
def test_identity_lifecycle_mutations_reject_non_post_methods(path):
    store = FakeMembershipLifecycleStore()
    result = request(
        api(membership_lifecycle_store=store), path, method="GET",
        token="valid-token", tenant="tenant-a",
    )
    assert result["status"] == "405 Method Not Allowed"
    assert store.calls == []


def test_governed_membership_cancellation_role_change_and_recovery_routes():
    store = FakeMembershipLifecycleStore()
    invitation_id = uuid4()
    cancelled = request(
        api(membership_lifecycle_store=store),
        f"/v1/identity/invitations/{invitation_id}/cancel", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"reason_code": "user_request"},
    )
    assert cancelled["status"] == "200 OK"
    assert cancelled["body"] == {"cancelled": True}

    changed = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/members/role-change", method="POST",
        token="valid-token", tenant="tenant-a",
        body={
            "target_subject": "member-2", "expected_version": 3,
            "role_code": "analyst", "reason_code": "business_need",
            "decision_sha256": "a" * 64,
        },
    )
    assert changed["status"] == "202 Accepted"
    request_id = changed["body"]["request_id"]

    approved = request(
        api(membership_lifecycle_store=store),
        f"/v1/identity/members/role-change/{request_id}/approve", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"decision_sha256": "a" * 64},
    )
    assert approved["status"] == "200 OK"
    assert approved["body"] == {"approved": True, "membership_version": 7}

    recovery = request(
        api(membership_lifecycle_store=store),
        "/v1/identity/members/recovery-cases", method="POST",
        token="valid-token", tenant="tenant-a",
        body={
            "case_type": "appeal", "reason_code": "user_request",
            "evidence_sha256": "b" * 64,
            "expires_at": "2030-01-01T00:00:00+00:00",
        },
    )
    assert recovery["status"] == "201 Created"
    case_id = recovery["body"]["case_id"]

    reviewed = request(
        api(membership_lifecycle_store=store),
        f"/v1/identity/members/recovery-cases/{case_id}/review", method="POST",
        token="valid-token", tenant="tenant-a",
        body={"approve": True, "review_reason": "Evidence reviewed"},
    )
    assert reviewed["status"] == "200 OK"
    assert reviewed["body"] == {"reviewed": True, "approved": True}

    assert [call[0] for call in store.calls] == [
        "cancel_invitation", "request_role_change",
        "approve_governance_request", "submit_recovery_case", "review_recovery_case",
    ]
