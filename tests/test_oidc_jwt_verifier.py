from __future__ import annotations

import pytest

jwt = pytest.importorskip("jwt")
cryptography = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric import rsa

from nexora.security.identity import VerifiedTokenClaims
from nexora.security.oidc import OIDCJWTVerificationError, PyJWTJWKSVerifier


class SigningKey:
    def __init__(self, key):
        self.key = key


class FakeJWKS:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return SigningKey(self.key)


def make_token(private_key, **overrides):
    payload = {
        "iss": "https://issuer.example",
        "aud": "nexora-api",
        "sub": "user-1",
        "jti": "token-1",
        "iat": 990,
        "nbf": 990,
        "exp": 1200,
        "auth_time": 995,
        "amr": ["pwd", "mfa"],
    }
    payload.update(overrides)
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-key"})


def verifier(private_key):
    return PyJWTJWKSVerifier(
        jwks_client=FakeJWKS(private_key.public_key()),
        algorithms=("RS256",),
        clock_skew_seconds=10,
        maximum_token_age_seconds=600,
    )


@pytest.fixture
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def test_jwks_verifier_accepts_signed_oidc_token_and_maps_mfa(rsa_key):
    token = make_token(rsa_key)
    claims = verifier(rsa_key).verify(
        token, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
    )
    assert isinstance(claims, VerifiedTokenClaims)
    assert claims.subject == "user-1"
    assert claims.audiences == ("nexora-api",)
    assert claims.mfa_authenticated_at == 995


def test_jwks_verifier_rejects_invalid_signature(rsa_key):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = make_token(other_key)
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            token, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
        )


def test_jwks_verifier_rejects_wrong_issuer_audience_and_expired_tokens(rsa_key):
    token = make_token(rsa_key)
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            token, issuer="https://wrong.example", audience="nexora-api", now_ts=1000
        )
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            token, issuer="https://issuer.example", audience="wrong-api", now_ts=1000
        )
    expired = make_token(rsa_key, exp=900)
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            expired, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
        )


def test_jwks_verifier_rejects_not_yet_valid_and_mfa_without_auth_time(rsa_key):
    future = make_token(rsa_key, nbf=2000)
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            future, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
        )
    missing_mfa_time = make_token(rsa_key, auth_time=None)
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            missing_mfa_time, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
        )


def test_jwks_verifier_rejects_alg_none(rsa_key):
    payload = {
        "iss": "https://issuer.example", "aud": "nexora-api",
        "sub": "user-1", "jti": "token-1",
        "iat": 990, "nbf": 990, "exp": 1200,
    }
    token = jwt.encode(payload, key="", algorithm="none")
    with pytest.raises(OIDCJWTVerificationError):
        verifier(rsa_key).verify(
            token, issuer="https://issuer.example", audience="nexora-api", now_ts=1000
        )


def test_jwks_factory_requires_https_and_uses_bounded_cache(monkeypatch):
    with pytest.raises(ValueError):
        PyJWTJWKSVerifier.from_jwks_url("http://issuer.example/jwks.json")

    captured = {}

    class FakePyJWKClient:
        def __init__(self, url, **kwargs):
            captured["url"] = url
            captured["kwargs"] = kwargs

        def get_signing_key_from_jwt(self, token):
            raise AssertionError("not used in factory test")

    monkeypatch.setattr(jwt, "PyJWKClient", FakePyJWKClient)
    instance = PyJWTJWKSVerifier.from_jwks_url(
        "https://issuer.example/.well-known/jwks.json",
        timeout_seconds=4,
        cache_lifespan_seconds=120,
    )
    assert isinstance(instance, PyJWTJWKSVerifier)
    assert captured["url"] == "https://issuer.example/.well-known/jwks.json"
    assert captured["kwargs"]["timeout"] == 4
    assert captured["kwargs"]["lifespan"] == 120
    assert captured["kwargs"]["cache_jwk_set"] is True



@pytest.mark.parametrize(
    "jwks_url",
    [
        "http://issuer.example/jwks.json",
        "https://user:password@issuer.example/jwks.json",
        "https://issuer.example/jwks.json?redirect=https://attacker.example",
        "https://issuer.example/jwks.json#fragment",
    ],
)
def test_jwks_factory_rejects_noncanonical_or_credentialed_urls(jwks_url):
    with pytest.raises(ValueError):
        PyJWTJWKSVerifier.from_jwks_url(jwks_url)


def test_postgres_authentication_factory_requires_trusted_jwks_host(monkeypatch):
    from nexora.security.oidc import PyJWTJWKSVerifier
    from nexora.security.postgres_identity import build_postgres_authentication_boundary

    class DummyVerifier:
        def verify(self, token, *, issuer, audience, now_ts):
            raise AssertionError("not used")

    class Pool:
        def connection(self):
            raise AssertionError("not used")

    monkeypatch.setattr(
        PyJWTJWKSVerifier,
        "from_jwks_url",
        lambda *args, **kwargs: DummyVerifier(),
    )
    common = dict(
        pool=Pool(),
        issuer="https://issuer.example",
        tenant_context_signing_key=b"k" * 32,
        tenant_context_key_id="test-key",
    )
    with pytest.raises(ValueError, match="JWKS host"):
        build_postgres_authentication_boundary(
            **common,
            audience="nexora-api",
            jwks_url="https://keys.example/jwks.json",
        )

    boundary = build_postgres_authentication_boundary(
        **common,
        audience="nexora-api",
        jwks_url="https://keys.example/jwks.json",
        jwks_allowed_hosts=("keys.example",),
    )
    assert boundary.revocation_enforced is True
