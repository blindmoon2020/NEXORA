from __future__ import annotations

import json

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
    def get_membership(self, *, subject, tenant_id):
        if subject != "user-1" or tenant_id != "tenant-a":
            return None
        return TenantMembership(
            subject, tenant_id, frozenset({"analyst"}),
            frozenset({"portfolio:read"}), True,
        )


def api():
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
    )
    return NexoraAPI(boundary, clock=lambda: 1000)


def request(app, path, *, method="GET", token=None, tenant=None):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path}
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if tenant is not None:
        environ["HTTP_X_TENANT_ID"] = tenant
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
    assert result["body"]["scopes"] == ["portfolio:read"]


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
