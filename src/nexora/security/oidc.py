"""Cryptographic JWT/JWKS adapter for the provider-neutral identity boundary.

A trusted PyJWKClient-compatible resolver is injected so JWKS URL, TLS, timeout,
cache and rotation policy remain explicit deployment configuration.
"""
from __future__ import annotations

from typing import Protocol

from .identity import VerifiedTokenClaims


class SigningKey(Protocol):
    key: object


class JWKSKeyResolver(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> SigningKey:
        """Resolve a trusted signing key using the token's kid."""


class OIDCJWTVerificationError(PermissionError):
    """JWT/JWKS verification failed; details are intentionally not exposed."""


class PyJWTJWKSVerifier:
    def __init__(
        self,
        *,
        jwks_client: JWKSKeyResolver,
        algorithms: tuple[str, ...] = ("RS256", "ES256"),
        clock_skew_seconds: int = 60,
        maximum_token_age_seconds: int = 3600,
        maximum_token_length: int = 16384,
    ):
        if not callable(getattr(jwks_client, "get_signing_key_from_jwt", None)):
            raise TypeError("jwks_client must implement get_signing_key_from_jwt")
        if not isinstance(algorithms, tuple) or not algorithms or len(set(algorithms)) != len(algorithms):
            raise ValueError("algorithms must be a non-empty unique tuple")
        if any(not isinstance(item, str) or item not in ("RS256", "ES256") for item in algorithms):
            raise ValueError("only explicitly supported asymmetric algorithms RS256 and ES256 are allowed")
        for name, value in (
            ("clock_skew_seconds", clock_skew_seconds),
            ("maximum_token_age_seconds", maximum_token_age_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if isinstance(maximum_token_length, bool) or not isinstance(maximum_token_length, int) or maximum_token_length < 256:
            raise ValueError("maximum_token_length must be an integer >= 256")
        self._jwks = jwks_client
        self._algorithms = algorithms
        self._skew = clock_skew_seconds
        self._max_age = maximum_token_age_seconds
        self._max_length = maximum_token_length

    @classmethod
    def from_jwks_url(
        cls,
        jwks_url: str,
        *,
        algorithms: tuple[str, ...] = ("RS256", "ES256"),
        clock_skew_seconds: int = 60,
        maximum_token_age_seconds: int = 3600,
        timeout_seconds: int = 5,
        cache_lifespan_seconds: int = 300,
    ) -> "PyJWTJWKSVerifier":
        from urllib.parse import urlsplit

        parsed = urlsplit(jwks_url) if isinstance(jwks_url, str) else None
        if (parsed is None or parsed.scheme != "https" or not parsed.netloc
                or parsed.hostname is None or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError("JWKS URL must be a clean HTTPS URL with a host and no credentials, query or fragment")
        for name, value in (
            ("timeout_seconds", timeout_seconds),
            ("cache_lifespan_seconds", cache_lifespan_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        try:
            from jwt import PyJWKClient
        except ImportError as exc:
            raise RuntimeError("OIDC support requires the optional 'oidc' dependency") from exc
        client = PyJWKClient(
            jwks_url,
            cache_jwk_set=True,
            lifespan=cache_lifespan_seconds,
            timeout=timeout_seconds,
        )
        return cls(
            jwks_client=client,
            algorithms=algorithms,
            clock_skew_seconds=clock_skew_seconds,
            maximum_token_age_seconds=maximum_token_age_seconds,
        )

    def verify(self, token: str, *, issuer: str, audience: str, now_ts: int) -> VerifiedTokenClaims:
        if not isinstance(token, str) or not token or len(token) > self._max_length:
            raise OIDCJWTVerificationError("token verification failed")
        if not isinstance(issuer, str) or not issuer.strip() or not isinstance(audience, str) or not audience.strip():
            raise OIDCJWTVerificationError("token verification failed")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        try:
            import jwt

            signing_key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=list(self._algorithms),
                issuer=issuer,
                audience=audience,
                options={
                    "require": ["iss", "aud", "sub", "jti", "iat", "nbf", "exp"],
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                },
            )
            subject = claims.get("sub")
            token_id = claims.get("jti")
            claim_issuer = claims.get("iss")
            raw_audiences = claims.get("aud")
            audiences = (raw_audiences,) if isinstance(raw_audiences, str) else tuple(raw_audiences)
            issued_at, not_before, expires_at = claims.get("iat"), claims.get("nbf"), claims.get("exp")
            if not isinstance(subject, str) or not subject.strip() or not isinstance(token_id, str) or not token_id.strip():
                raise ValueError("invalid subject or token id")
            if not isinstance(claim_issuer, str) or not audiences or any(not isinstance(item, str) for item in audiences):
                raise ValueError("invalid issuer or audience")
            times = (issued_at, not_before, expires_at)
            if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in times):
                raise ValueError("invalid time claims")
            if issued_at > now_ts + self._skew or not_before > now_ts + self._skew:
                raise ValueError("token is not yet valid")
            if expires_at <= now_ts - self._skew:
                raise ValueError("token expired")
            if expires_at <= issued_at or now_ts - issued_at > self._max_age + self._skew:
                raise ValueError("token lifetime or age exceeds policy")
            mfa_timestamp = None
            amr = claims.get("amr", ())
            if isinstance(amr, str):
                amr = (amr,)
            if isinstance(amr, (list, tuple)) and "mfa" in amr:
                auth_time = claims.get("auth_time")
                if isinstance(auth_time, bool) or not isinstance(auth_time, int) or auth_time < 0:
                    raise ValueError("MFA token is missing a valid auth_time")
                if auth_time > now_ts + self._skew:
                    raise ValueError("MFA auth_time is in the future")
                mfa_timestamp = auth_time
            return VerifiedTokenClaims(
                subject=subject,
                issuer=claim_issuer,
                audiences=tuple(audiences),
                issued_at=issued_at,
                not_before=not_before,
                expires_at=expires_at,
                token_id=token_id,
                mfa_authenticated_at=mfa_timestamp,
            )
        except OIDCJWTVerificationError:
            raise
        except Exception as exc:
            raise OIDCJWTVerificationError("token verification failed") from exc
