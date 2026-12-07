"""Minimal provider-neutral WSGI API boundary.

Only health and authenticated session introspection are exposed. Portfolio,
customer, trading and administrative endpoints are intentionally absent until
authorization, persistence and operational controls are independently validated.
"""
from __future__ import annotations

import json
from typing import Callable, Iterable

from nexora.security.identity import AuthenticationBoundary, AuthenticationError


StartResponse = Callable[[str, list[tuple[str, str]]], object]


def _response(start_response: StartResponse, status: str, payload: dict[str, object]):
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("X-Frame-Options", "DENY"),
        ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"),
        ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("Cross-Origin-Opener-Policy", "same-origin"),
    ]
    start_response(status, headers)
    return [body]


class NexoraAPI:
    """WSGI app with fail-closed bearer authentication and server-side tenant lookup."""

    def __init__(self, authentication: AuthenticationBoundary, *, clock: Callable[[], int]):
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self.authentication = authentication
        self.clock = clock

    def __call__(self, environ: dict[str, object], start_response: StartResponse) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")
        if method == "GET" and path == "/health":
            return _response(start_response, "200 OK", {
                "status": "ok", "service": "nexora-api", "live_execution": False,
            })
        if method != "GET":
            return _response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})
        if path != "/v1/session":
            return _response(start_response, "404 Not Found", {"error": "not_found"})

        authorization = environ.get("HTTP_AUTHORIZATION", "")
        tenant_id = environ.get("HTTP_X_TENANT_ID", "")
        if not isinstance(authorization, str) or not authorization.startswith("Bearer "):
            return _response(start_response, "401 Unauthorized", {"error": "authentication_required"})
        token = authorization[7:].strip()
        if not token or not isinstance(tenant_id, str) or not tenant_id.strip():
            return _response(start_response, "401 Unauthorized", {"error": "authentication_required"})
        try:
            principal = self.authentication.authenticate(
                token, requested_tenant_id=tenant_id, now_ts=self.clock()
            )
        except (AuthenticationError, ValueError, TypeError):
            return _response(start_response, "401 Unauthorized", {"error": "authentication_failed"})

        return _response(start_response, "200 OK", {
            "subject": principal.subject,
            "tenant_id": principal.tenant_id,
            "roles": sorted(principal.roles),
            "scopes": sorted(principal.scopes),
        })
