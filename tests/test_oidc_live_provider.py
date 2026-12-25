"""Live OIDC contract test against an ephemeral, TLS-enabled Keycloak IdP.

The provider is a real Keycloak server started by the dedicated GitHub Actions
workflow. Test credentials and signing keys are disposable and never reused.
"""
from __future__ import annotations

import base64
import hashlib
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
from http.cookiejar import CookieJar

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


def _live_token() -> tuple[str, str]:
    issuer = os.environ["NEXORA_OIDC_TEST_ISSUER"].rstrip("/")
    client_id = os.environ["NEXORA_OIDC_TEST_CLIENT_ID"]
    client_secret = os.environ["NEXORA_OIDC_TEST_CLIENT_SECRET"]
    username = os.environ["NEXORA_OIDC_TEST_USERNAME"]
    password = os.environ["NEXORA_OIDC_TEST_PASSWORD"]
    redirect_uri = "https://localhost:8444/callback"
    ca_file = os.environ["SSL_CERT_FILE"]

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
    context = ssl.create_default_context(cafile=ca_file)
    cookies = CookieJar()
    opener = build_opener(
        HTTPCookieProcessor(cookies),
        _CaptureCallbackRedirect(redirect_uri),
        # Use the same test CA for the authorization and login pages.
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
    assert isinstance(access_token, str) and access_token
    assert isinstance(token_response.get("id_token"), str) and token_response["id_token"]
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
