"""Live OIDC contract test against an ephemeral, TLS-enabled Keycloak IdP.

The provider is a real Keycloak server started by the dedicated GitHub Actions
workflow. Test credentials and signing keys are disposable and never reused.
"""
from __future__ import annotations

import json
import os
import ssl
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from nexora.security.oidc import PyJWTJWKSVerifier

pytestmark = pytest.mark.skipif(
    not os.environ.get("NEXORA_OIDC_TEST_ISSUER"),
    reason="live OIDC provider is started only in the dedicated OIDC workflow",
)


def _live_token() -> tuple[str, str]:
    issuer = os.environ["NEXORA_OIDC_TEST_ISSUER"].rstrip("/")
    client_id = os.environ["NEXORA_OIDC_TEST_CLIENT_ID"]
    client_secret = os.environ["NEXORA_OIDC_TEST_CLIENT_SECRET"]
    ca_file = os.environ["SSL_CERT_FILE"]
    payload = urlencode({
        "grant_type": "password",
        "client_id": client_id,
        "client_secret": client_secret,
        "username": os.environ["NEXORA_OIDC_TEST_USERNAME"],
        "password": os.environ["NEXORA_OIDC_TEST_PASSWORD"],
    }).encode("ascii")
    request = Request(
        f"{issuer}/protocol/openid-connect/token",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    context = ssl.create_default_context(cafile=ca_file)
    try:
        with urlopen(request, context=context, timeout=10) as response:
            token_response = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Surface the provider's structured OAuth error without logging credentials or tokens.
        error_body = exc.read().decode("utf-8", errors="replace")[:1000]
        raise AssertionError(
            f"Keycloak token endpoint rejected the configured test grant: HTTP {exc.code}: {error_body}"
        ) from exc
    access_token = token_response.get("access_token")
    assert isinstance(access_token, str) and access_token
    return issuer, access_token


def test_real_keycloak_access_token_is_verified_through_live_https_jwks():
    import jwt

    issuer, token = _live_token()
    raw_claims = jwt.decode(
        token,
        options={
            "verify_signature": False,
            "verify_exp": False,
            "verify_aud": False,
            "verify_iss": False,
        },
        algorithms=["RS256"],
    )
    print("live Keycloak token claim names:", sorted(raw_claims))
    print("live Keycloak identity/time claims:", {
        key: raw_claims.get(key)
        for key in ("iss", "aud", "sub", "nbf", "iat", "exp", "typ", "azp", "preferred_username")
    })
    required_claims = {"iss", "aud", "sub", "jti", "iat", "nbf", "exp"}
    assert required_claims.issubset(raw_claims), (
        "live IdP token does not satisfy the NEXORA required-claim contract; "
        f"missing={sorted(required_claims - set(raw_claims))}"
    )
    assert raw_claims["preferred_username"] == os.environ["NEXORA_OIDC_TEST_USERNAME"]
    assert raw_claims["iss"] == issuer
    assert "nexora-api" in (
        [raw_claims["aud"]] if isinstance(raw_claims["aud"], str) else raw_claims["aud"]
    )

    verifier = PyJWTJWKSVerifier.from_jwks_url(
        f"{issuer}/protocol/openid-connect/certs",
        timeout_seconds=5,
        cache_lifespan_seconds=30,
        maximum_token_age_seconds=600,
    )
    claims = verifier.verify(
        token,
        issuer=issuer,
        audience="nexora-api",
        now_ts=int(time.time()),
    )
    assert claims.subject == raw_claims["sub"]
    assert claims.issuer == issuer
    assert "nexora-api" in claims.audiences
    assert claims.expires_at == raw_claims["exp"]
    assert claims.not_before == raw_claims["nbf"]
