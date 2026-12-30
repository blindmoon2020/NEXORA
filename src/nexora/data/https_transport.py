"""Fail-closed HTTPS JSON transport for allowlisted market-data providers.

This is a transport primitive, not a provider-specific market-data adapter.
TLS certificate and hostname verification are enabled by default.
"""
from __future__ import annotations

import json
import math
import ssl
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from .provider_contracts import ProviderRequestError

from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)


class _RejectRedirects(HTTPRedirectHandler):
    """Do not follow redirects; callers must explicitly approve a new endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpsJsonTransport:
    """Bounded HTTPS GET transport with host allowlisting and strict TLS checks."""

    def __init__(
        self,
        *,
        allowed_hosts: tuple[str, ...] | list[str] | set[str],
        timeout_seconds: float = 5.0,
        max_response_bytes: int = 1_000_000,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        hosts = frozenset(
            host.strip().lower().rstrip(".")
            for host in allowed_hosts
            if isinstance(host, str) and host.strip()
        )
        if not hosts or len(hosts) != len(allowed_hosts):
            raise ValueError("allowed_hosts must contain unique non-empty host names")
        if any("/" in host or ":" in host or "@" in host for host in hosts):
            raise ValueError("allowed_hosts must contain host names only")
        if (isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, (int, float))
                or not math.isfinite(float(timeout_seconds))
                or timeout_seconds <= 0):
            raise ValueError("timeout_seconds must be finite and positive")
        if isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int) or max_response_bytes < 1:
            raise ValueError("max_response_bytes must be a positive integer")
        if ssl_context is not None and not isinstance(ssl_context, ssl.SSLContext):
            raise TypeError("ssl_context must be an SSLContext")

        self._allowed_hosts = hosts
        self._timeout_seconds = float(timeout_seconds)
        self._max_response_bytes = max_response_bytes
        self._ssl_context = ssl_context or ssl.create_default_context()
        if self._ssl_context.verify_mode != ssl.CERT_REQUIRED or not self._ssl_context.check_hostname:
            raise ValueError("TLS context must require certificate and hostname verification")
        self._opener = build_opener(
            ProxyHandler({}),
            HTTPSHandler(context=self._ssl_context),
            _RejectRedirects(),
        )

    def get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> object:
        if not isinstance(url, str) or not url:
            raise ValueError("URL is required")
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme.lower() != "https"
            or host not in self._allowed_hosts
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            raise ValueError("URL must be HTTPS, credential-free, fragment-free, and host-allowlisted")

        safe_headers = {"Accept": "application/json", "User-Agent": "NEXORA-DataGateway/1"}
        for name, value in (headers or {}).items():
            if (
                not isinstance(name, str) or not isinstance(value, str)
                or not name or "\r" in name or "\n" in name
                or "\r" in value or "\n" in value
                or name.lower() in {"host", "content-length", "connection", "transfer-encoding"}
            ):
                raise ValueError("invalid or transport-controlled HTTP header")
            safe_headers[name] = value

        request = Request(url, headers=safe_headers, method="GET")
        try:
            with self._opener.open(request, timeout=self._timeout_seconds) as response:
                if response.status != 200:
                    raise ValueError(f"provider returned unexpected HTTP status {response.status}")
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    raise ValueError("provider response must use application/json or application/*+json")
                payload = response.read(self._max_response_bytes + 1)
        except HTTPError as exc:
            if 300 <= exc.code < 400:
                raise ValueError("provider redirects are not followed") from exc
            if exc.code in {429, 500, 502, 503, 504}:
                retry_after = None
                raw_retry_after = exc.headers.get("Retry-After")
                if raw_retry_after:
                    try:
                        retry_after = float(raw_retry_after)
                    except ValueError:
                        try:
                            retry_at = parsedate_to_datetime(raw_retry_after)
                            if retry_at.tzinfo is None:
                                retry_at = retry_at.replace(tzinfo=timezone.utc)
                            retry_after = max(
                                0.0, (retry_at - datetime.now(timezone.utc)).total_seconds()
                            )
                        except (TypeError, ValueError, OverflowError) as parse_error:
                            raise ValueError("provider returned an invalid Retry-After header") from parse_error
                    if not math.isfinite(retry_after) or retry_after < 0:
                        raise ValueError("provider returned an invalid Retry-After header")
                raise ProviderRequestError(
                    f"provider returned retryable HTTP status {exc.code}",
                    retryable=True,
                    retry_after_seconds=retry_after,
                    status_code=exc.code,
                ) from exc
            raise ValueError(f"provider HTTP request failed with status {exc.code}") from exc
        except URLError as exc:
            raise ValueError("provider HTTPS request failed") from exc

        if len(payload) > self._max_response_bytes:
            raise ValueError("provider response exceeds configured size limit")
        try:
            return json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("provider returned invalid JSON") from exc
