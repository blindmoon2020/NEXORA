"""Live OIDC, HTTPS JWKS and signing-key rotation tests against Keycloak.

The provider is a real, ephemeral Keycloak server started by the dedicated
GitHub Actions workflow. Credentials, keys and certificates are disposable.
"""
from __future__ import annotations

import base64
import hashlib
from http.cookiejar import CookieJar
from html.parser import HTMLParser
import json
import os
import secrets
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    HTTPSHandler,
    Request,
    build_opener,
    urlopen,
)

import pytest

from nexora.security.oidc import PyJWTJWKSVerifier

pytestmark = pytest.mark.skipif(
    not os.environ.get("NEXORA_OIDC_TEST_ISSUER"),
    reason="live OIDC provider is started only in the dedicated OIDC workflow",
)


class _LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.fields: dict[str, str] = {}
        self._active = False

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        if tag == "form" and "login-actions/authenticate" in values.get("action", ""):
            self.action = values["action"]
            self._active = True
        elif tag == "input" and self._active and values.get("name"):
            self.fields[values["name"]] = values.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._active:
            self._active = False


class _CallbackRedirect(Exception):
    def __init__(self, location: str) -> None:
        self.location = location


class _CaptureCallbackRedirect(HTTPRedirectHandler):
    def __init__(self, redirect_uri: str) -> None:
        super().__init__()
        self.redirect_uri = redirect_uri

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl.startswith(self.redirect_uri):
            raise _CallbackRedirect(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _tls_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])


def _live_token() -> tuple[str, str, str, str]:
    issuer = os.environ["NEXORA_OIDC_TEST_ISSUER"].rstrip("/")
    client_id = os.environ["NEXORA_OIDC_TEST_CLIENT_ID"]
    client_secret = os.environ["NEXORA_OIDC_TEST_CLIENT_SECRET"]
    username = os.environ["NEXORA_OIDC_TEST_USERNAME"]
    password = os.environ["NEXORA_OIDC_TEST_PASSWORD"]
    redirect_uri = "https://localhost:8444/callback"

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")

    authorization_query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    authorization_url = f"{issuer}/protocol/openid-connect/auth?{authorization_query}"
    context = _tls_context()
    cookies = CookieJar()
    opener = build_opener(
        HTTPCookieProcessor(cookies),
        _CaptureCallbackRedirect(redirect_uri),
        HTTPSHandler(context=context),
    )

    with opener.open(Request(authorization_url), timeout=10) as response:
        login_html = response.read().decode("utf-8", errors="replace")
    form = _LoginFormParser()
    form.feed(login_html)
    assert form.action, "Keycloak OIDC authorization did not return its login form"
    form_url = urljoin(issuer + "/", form.action)
    form_fields = dict(form.fields)
    form_fields["username"] = username
    form_fields["password"] = password
    login_request = Request(
        form_url,
        data=urlencode(form_fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        opener.open(login_request, timeout=10)
        raise AssertionError("Keycloak login did not redirect to the registered callback")
    except _CallbackRedirect as redirect:
        callback = urlparse(redirect.location)
    callback_query = parse_qs(callback.query)
    if callback_query.get("error"):
        raise AssertionError(
            "Keycloak OIDC authorization failed: "
            + callback_query["error"][0]
            + " "
            + callback_query.get("error_description", [""])[0]
        )
    assert callback_query.get("state", [None])[0] == state, "OIDC state mismatch"
    authorization_code = callback_query.get("code", [None])[0]
    assert authorization_code, "Keycloak callback did not contain an authorization code"

    token_payload = urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "code": authorization_code,
        "code_verifier": verifier,
    }).encode("ascii")
    token_request = Request(
        f"{issuer}/protocol/openid-connect/token",
        data=token_payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(token_request, context=context, timeout=10) as response:
            token_response = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")[:1000]
        raise AssertionError(
            f"Keycloak authorization-code exchange failed: HTTP {exc.code}: {error_body}"
        ) from exc
    access_token = token_response.get("access_token")
    id_token = token_response.get("id_token")
    assert isinstance(access_token, str) and access_token
    assert isinstance(id_token, str) and id_token
    return issuer, access_token, id_token, nonce


def _fetch_jwks(issuer: str) -> dict:
    request = Request(f"{issuer}/protocol/openid-connect/certs")
    with urlopen(request, context=_tls_context(), timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _rotate_keycloak_signing_key(issuer: str) -> set[str]:
    base = issuer.split("/realms/", 1)[0]
    admin_username = os.environ["NEXORA_OIDC_TEST_ADMIN_USERNAME"]
    admin_password = os.environ["NEXORA_OIDC_TEST_ADMIN_PASSWORD"]
    context = _tls_context()

    admin_payload = urlencode({
        "grant_type": "password",
        "client_id": "admin-cli",
        "username": admin_username,
        "password": admin_password,
    }).encode("ascii")
    admin_request = Request(
        f"{base}/realms/master/protocol/openid-connect/token",
        data=admin_payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(admin_request, context=context, timeout=10) as response:
            admin_token = json.loads(response.read().decode("utf-8"))["access_token"]
    except (HTTPError, KeyError) as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000] if isinstance(exc, HTTPError) else str(exc)
        raise AssertionError(f"Unable to obtain ephemeral Keycloak admin token: {detail}") from exc

    auth_headers = {"Authorization": f"Bearer {admin_token}"}
    realm_request = Request(
        f"{base}/admin/realms/nexora-integration",
        headers=auth_headers,
    )
    with urlopen(realm_request, context=context, timeout=10) as response:
        realm_id = json.loads(response.read().decode("utf-8"))["id"]

    before = {key["kid"] for key in _fetch_jwks(issuer).get("keys", [])}
    component = {
        "name": "nexora-rotation-rsa",
        "providerId": "rsa-generated",
        "providerType": "org.keycloak.keys.KeyProvider",
        "parentId": realm_id,
        "config": {
            "priority": ["1000"],
            "enabled": ["true"],
            "active": ["true"],
            "algorithm": ["RS256"],
            "keySize": ["2048"],
        },
    }
    create_request = Request(
        f"{base}/admin/realms/nexora-integration/components",
        data=json.dumps(component).encode("utf-8"),
        headers={**auth_headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(create_request, context=context, timeout=10):
            pass
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1500]
        raise AssertionError(
            f"Keycloak rejected the signing-key rotation component: HTTP {exc.code}: {detail}"
        ) from exc

    for _ in range(40):
        after = {key["kid"] for key in _fetch_jwks(issuer).get("keys", [])}
        new_kids = after - before
        if new_kids:
            return after
        time.sleep(0.5)
    raise AssertionError("New Keycloak signing key did not appear in the live JWKS")


def test_real_keycloak_access_token_and_id_token_are_verified_through_live_https_jwks():
    import jwt

    issuer, token, id_token, nonce = _live_token()
    id_jwks = jwt.PyJWKClient(f"{issuer}/protocol/openid-connect/certs")
    id_signing_key = id_jwks.get_signing_key_from_jwt(id_token)
    id_claims = jwt.decode(
        id_token,
        id_signing_key.key,
        algorithms=["RS256"],
        issuer=issuer,
        audience=os.environ["NEXORA_OIDC_TEST_CLIENT_ID"],
    )
    assert id_claims["nonce"] == nonce, "OIDC ID token nonce mismatch"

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
    assert raw_claims["iss"] == issuer
    assert id_claims["sub"] == raw_claims["sub"]
    assert "nexora-api" in (
        [raw_claims["aud"]] if isinstance(raw_claims["aud"], str) else raw_claims["aud"]
    )

    verifier = PyJWTJWKSVerifier.from_jwks_url(
        f"{issuer}/protocol/openid-connect/certs",
        timeout_seconds=5,
        cache_lifespan_seconds=300,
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


def test_keycloak_signing_key_rotation_refreshes_jwks_and_retains_previous_key():
    import jwt

    issuer, old_token, _, _ = _live_token()
    old_kid = jwt.get_unverified_header(old_token)["kid"]
    verifier = PyJWTJWKSVerifier.from_jwks_url(
        f"{issuer}/protocol/openid-connect/certs",
        timeout_seconds=5,
        cache_lifespan_seconds=300,
        maximum_token_age_seconds=600,
    )
    old_claims = verifier.verify(
        old_token,
        issuer=issuer,
        audience="nexora-api",
        now_ts=int(time.time()),
    )

    # PyJWT rate-limits unknown-kid refreshes with a 30-second cooldown.
    # Let that bounded refresh window elapse so this test exercises the real
    # cache-refresh path instead of relying on a test-only cooldown override.
    time.sleep(31)

    _rotate_keycloak_signing_key(issuer)
    new_issuer, new_token, _, _ = _live_token()
    assert new_issuer == issuer
    new_kid = jwt.get_unverified_header(new_token)["kid"]
    assert new_kid != old_kid, "Keycloak did not sign the new token with the rotated key"

    # The verifier still has a cached pre-rotation JWKS. An unknown kid must
    # trigger a live refresh, while the old key remains published for overlap.
    new_claims = verifier.verify(
        new_token,
        issuer=issuer,
        audience="nexora-api",
        now_ts=int(time.time()),
    )
    assert new_claims.subject == old_claims.subject
    old_after_rotation = verifier.verify(
        old_token,
        issuer=issuer,
        audience="nexora-api",
        now_ts=int(time.time()),
    )
    assert old_after_rotation.subject == old_claims.subject

    published_kids = {key["kid"] for key in _fetch_jwks(issuer).get("keys", [])}
    assert old_kid in published_kids, "Previous signing key disappeared before overlap expiry"
    assert new_kid in published_kids, "New signing key is not published by live JWKS"
    print(f"Keycloak rotation overlap passed: old kid {old_kid}, new kid {new_kid}")
