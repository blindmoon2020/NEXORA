"""Provider-neutral WSGI API boundary with read-only portfolio/data and governed identity routes.

Identity lifecycle writes are exposed only when a trusted PostgreSQL lifecycle
store is explicitly injected. Live execution and portfolio mutations remain
disabled; all responses are non-cacheable.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Callable, Iterable
from urllib.parse import parse_qs
from uuid import UUID

from nexora.data.entitlements import DataUsePurpose
from nexora.data.postgres_store import MarketObservationCursor
from nexora.portfolio.postgres_store import PortfolioCursor
from nexora.security.identity import AuthenticationBoundary, AuthenticationError
from nexora.api_security import (
    InMemorySlidingWindowStore, RateLimitBackendUnavailable, RateLimitPolicy,
    TenantRateLimiter, correlation_id, rate_limit_headers, validate_pagination,
    validate_request_size,
)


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


class RequestBodyTooLarge(ValueError):
    """Raised when a WSGI consumer attempts to read beyond the configured body cap."""


class _BoundedInput:
    """Bounded WSGI input wrapper, including reads of unknown-length streams."""

    def __init__(self, stream: object, maximum_bytes: int):
        if not callable(getattr(stream, "read", None)) or not callable(getattr(stream, "readline", None)):
            raise TypeError("wsgi.input must provide read() and readline()")
        self._stream = stream
        self._maximum = maximum_bytes
        self._read = 0

    def _bounded_read(self, method: str, size: int = -1):
        remaining = self._maximum - self._read
        requested = remaining + 1 if size is None or size < 0 else min(size, remaining + 1)
        data = getattr(self._stream, method)(requested)
        if data is None:
            return data
        if len(data) > remaining:
            raise RequestBodyTooLarge("request body exceeds configured size limit")
        self._read += len(data)
        return data

    def read(self, size: int = -1):
        return self._bounded_read("read", size)

    def readline(self, size: int = -1):
        return self._bounded_read("readline", size)

    def readlines(self, hint: int = -1):
        lines = []
        total = 0
        while hint < 0 or total < hint:
            line = self.readline()
            if not line:
                break
            lines.append(line)
            total += len(line)
        return lines

    def readinto(self, buffer):
        data = self.read(len(buffer))
        if not data:
            return 0
        buffer[:len(data)] = data
        return len(data)

    def __iter__(self):
        while True:
            line = self.readline()
            if not line:
                return
            yield line


def _aware_datetime(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone offset")
    return parsed


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _read_json_object(environ: dict[str, object], *, maximum_bytes: int = 16384) -> dict[str, object]:
    content_type = environ.get("CONTENT_TYPE", "")
    if not isinstance(content_type, str) or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError("application/json content type is required")
    raw_length = environ.get("CONTENT_LENGTH", "")
    if not isinstance(raw_length, str) or not raw_length.isascii() or not raw_length.isdigit():
        raise ValueError("a valid content length is required")
    length = int(raw_length)
    if length < 1 or length > maximum_bytes:
        raise ValueError("request body length is invalid")
    stream = environ.get("wsgi.input")
    if stream is None or not callable(getattr(stream, "read", None)):
        raise ValueError("request body stream is unavailable")
    raw = stream.read(length)
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != length:
        raise ValueError("request body is incomplete")
    try:
        value = json.loads(
            bytes(raw).decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("non-finite JSON number")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("request body is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("request body must be a JSON object")
    return value


class NexoraAPI:
    """WSGI app with fail-closed auth and an optional licensed market-data route."""

    def __init__(
        self,
        authentication: AuthenticationBoundary,
        *,
        clock: Callable[[], int],
        market_observation_store: object | None = None,
        portfolio_store: object | None = None,
        membership_lifecycle_store: object | None = None,
        rate_limiter: TenantRateLimiter | None = None,
        require_shared_rate_limit_store: bool = False,
        rate_limit_requests: int = 120,
        rate_limit_window_seconds: float = 60,
        maximum_request_bytes: int = 1_048_576,
    ):
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        if not authentication.revocation_enforced:
            raise TypeError("API authentication requires a token revocation store")
        if not callable(clock):
            raise TypeError("clock must be callable")
        if market_observation_store is not None and not callable(
            getattr(market_observation_store, "list_page", None)
        ):
            raise TypeError("market_observation_store must provide list_page()")
        if portfolio_store is not None and not callable(getattr(portfolio_store, "list_page", None)):
            raise TypeError("portfolio_store must provide list_page()")
        if membership_lifecycle_store is not None:
            required = (
                "create_invitation", "approve_invitation", "accept_invitation",
                "suspend_member", "offboard_member", "cancel_invitation",
                "request_role_change", "approve_governance_request",
                "submit_recovery_case", "review_recovery_case",
            )
            if any(not callable(getattr(membership_lifecycle_store, name, None)) for name in required):
                raise TypeError("membership_lifecycle_store does not implement the governed lifecycle contract")
        self.authentication = authentication
        self.clock = clock
        self.market_observation_store = market_observation_store
        if type(require_shared_rate_limit_store) is not bool:
            raise TypeError("require_shared_rate_limit_store must be a strict boolean")
        if isinstance(maximum_request_bytes, bool) or not isinstance(maximum_request_bytes, int) or maximum_request_bytes < 1:
            raise ValueError("maximum_request_bytes must be a positive integer")
        if rate_limiter is None:
            if require_shared_rate_limit_store:
                raise ValueError("a shared rate limiter must be injected for multi-worker deployments")
            rate_limiter = TenantRateLimiter(
                InMemorySlidingWindowStore(),
                RateLimitPolicy(rate_limit_requests, rate_limit_window_seconds),
            )
        elif not isinstance(rate_limiter, TenantRateLimiter):
            raise TypeError("rate_limiter must be a configured TenantRateLimiter")
        if require_shared_rate_limit_store and not rate_limiter.is_shared:
            raise ValueError("multi-worker API requires a shared atomic rate-limit store")
        self.portfolio_store = portfolio_store
        self.membership_lifecycle_store = membership_lifecycle_store
        self.rate_limiter = rate_limiter
        self.maximum_request_bytes = maximum_request_bytes

    def _market_data(self, environ: dict[str, object], start_response: StartResponse):
        store = self.market_observation_store
        if store is None:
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
        if "market_data:read" not in principal.scopes:
            return _response(start_response, "403 Forbidden", {"error": "access_denied"})

        try:
            raw_query = environ.get("QUERY_STRING", "")
            if not isinstance(raw_query, str):
                raise ValueError("invalid query string")
            if len(raw_query) > 4096:
                raise ValueError("query string is too large")
            query = parse_qs(
                raw_query, keep_blank_values=True,
                strict_parsing=False, max_num_fields=20,
            )
            allowed = {
                "instrument_id", "interval_code", "start_at", "end_at", "page_size",
                "cursor_observed_at", "cursor_observation_id",
            }
            if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                raise ValueError("unknown or repeated query parameter")
            required = {"instrument_id", "interval_code", "start_at", "end_at"}
            if not required.issubset(query):
                raise ValueError("required query parameter is missing")

            instrument_id = UUID(query["instrument_id"][0])
            interval_code = query["interval_code"][0]
            start_at = _aware_datetime(query["start_at"][0], "start_at")
            end_at = _aware_datetime(query["end_at"][0], "end_at")
            page_size = 100
            if "page_size" in query:
                raw_page_size = query["page_size"][0]
                if not raw_page_size.isascii() or not raw_page_size.isdigit():
                    raise ValueError("page_size must be an integer")
                page_size = int(raw_page_size)
            _, page_size = validate_pagination(1, page_size, maximum_page_size=100)
            cursor_at = query.get("cursor_observed_at")
            cursor_id = query.get("cursor_observation_id")
            if (cursor_at is None) != (cursor_id is None):
                raise ValueError("both cursor fields must be supplied together")
            cursor = None
            if cursor_at is not None:
                cursor = MarketObservationCursor(
                    _aware_datetime(cursor_at[0], "cursor_observed_at"),
                    UUID(cursor_id[0]),
                )

            page = store.list_page(
                bearer_token=token,
                tenant_id=tenant_id,
                now_ts=self.clock(),
                instrument_id=instrument_id,
                interval_code=interval_code,
                start_at=start_at,
                end_at=end_at,
                page_size=page_size,
                cursor=cursor,
                purpose=DataUsePurpose.DISPLAY,
            )
        except AuthenticationError:
            return _response(start_response, "401 Unauthorized", {"error": "authentication_failed"})
        except PermissionError:
            return _response(start_response, "403 Forbidden", {"error": "access_denied"})
        except (ValueError, TypeError, OverflowError):
            return _response(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            return _response(start_response, "503 Service Unavailable", {"error": "market_data_unavailable"})

        observations = []
        for item in page.observations:
            observations.append({
                "observed_at": item.observed_at.isoformat(),
                "observation_id": str(item.observation_id),
                "instrument_id": str(item.instrument_id),
                "interval_code": item.interval_code,
                "source_id": item.source_id,
                "fetched_at": item.fetched_at.isoformat(),
                "open": str(item.open),
                "high": str(item.high),
                "low": str(item.low),
                "close": str(item.close),
                "volume": str(item.volume),
                "quality_status": item.quality_status,
            })
        next_cursor = None
        if page.next_cursor is not None:
            next_cursor = {
                "observed_at": page.next_cursor.observed_at.isoformat(),
                "observation_id": str(page.next_cursor.observation_id),
            }
        return _response(start_response, "200 OK", {
            "observations": observations,
            "next_cursor": next_cursor,
            "has_more": page.has_more,
            "purpose": DataUsePurpose.DISPLAY.value,
        })

    def _portfolios(self, environ: dict[str, object], start_response: StartResponse):
        store = self.portfolio_store
        if store is None:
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
        if "portfolio:read" not in principal.scopes:
            return _response(start_response, "403 Forbidden", {"error": "access_denied"})

        try:
            raw_query = environ.get("QUERY_STRING", "")
            if not isinstance(raw_query, str) or len(raw_query) > 1024:
                raise ValueError("invalid query string")
            query = parse_qs(
                raw_query, keep_blank_values=True,
                strict_parsing=False, max_num_fields=5,
            )
            allowed = {"page_size", "cursor_updated_at", "cursor_portfolio_id"}
            if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                raise ValueError("unknown or repeated query parameter")
            page_size = 50
            if "page_size" in query:
                raw_page_size = query["page_size"][0]
                if not raw_page_size.isascii() or not raw_page_size.isdigit():
                    raise ValueError("page_size must be an integer")
                page_size = int(raw_page_size)
            _, page_size = validate_pagination(1, page_size, maximum_page_size=50)
            cursor_at = query.get("cursor_updated_at")
            cursor_id = query.get("cursor_portfolio_id")
            if (cursor_at is None) != (cursor_id is None):
                raise ValueError("both cursor fields must be supplied together")
            cursor = None
            if cursor_at is not None:
                cursor = PortfolioCursor(
                    _aware_datetime(cursor_at[0], "cursor_updated_at"),
                    UUID(cursor_id[0]),
                )
            page = store.list_page(
                bearer_token=token,
                tenant_id=tenant_id,
                now_ts=self.clock(),
                page_size=page_size,
                cursor=cursor,
            )
        except AuthenticationError:
            return _response(start_response, "401 Unauthorized", {"error": "authentication_failed"})
        except PermissionError:
            return _response(start_response, "403 Forbidden", {"error": "access_denied"})
        except (ValueError, TypeError, OverflowError):
            return _response(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception:
            return _response(start_response, "503 Service Unavailable", {"error": "portfolio_unavailable"})

        portfolios = [{
            "portfolio_id": str(item.portfolio_id),
            "name": item.name,
            "base_currency": item.base_currency,
            "version": item.version,
            "created_at": item.created_at.isoformat(),
            "updated_at": item.updated_at.isoformat(),
        } for item in page.portfolios]
        next_cursor = None
        if page.next_cursor is not None:
            next_cursor = {
                "updated_at": page.next_cursor.updated_at.isoformat(),
                "portfolio_id": str(page.next_cursor.portfolio_id),
            }
        return _response(start_response, "200 OK", {
            "portfolios": portfolios,
            "next_cursor": next_cursor,
            "has_more": page.has_more,
        })

    def _identity_lifecycle(self, environ: dict[str, object], start_response: StartResponse):
        store = self.membership_lifecycle_store
        if store is None:
            return _response(start_response, "404 Not Found", {"error": "not_found"})
        path = environ.get("PATH_INFO", "")
        if environ.get("REQUEST_METHOD") != "POST":
            return _response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})
        authorization = environ.get("HTTP_AUTHORIZATION", "")
        tenant_id = environ.get("HTTP_X_TENANT_ID", "")
        if environ.get("QUERY_STRING") not in (None, ""):
            return _response(start_response, "400 Bad Request", {"error": "query_not_supported"})
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            return _response(start_response, "400 Bad Request", {"error": "tenant_required"})
        if environ.get("HTTP_COOKIE"):
            return _response(start_response, "400 Bad Request", {"error": "cookie_auth_not_supported"})
        if not isinstance(authorization, str) or not authorization.startswith("Bearer "):
            return _response(start_response, "401 Unauthorized", {"error": "authentication_required"})
        bearer_token = authorization[7:].strip()
        if not bearer_token:
            return _response(start_response, "401 Unauthorized", {"error": "authentication_required"})

        is_acceptance = path == "/v1/identity/invitations/accept"
        is_self_service_case = path == "/v1/identity/members/recovery-cases"
        principal = None
        if not is_acceptance and not is_self_service_case:
            try:
                principal = self.authentication.authenticate(
                    bearer_token, requested_tenant_id=tenant_id, now_ts=self.clock()
                )
            except (AuthenticationError, ValueError, TypeError):
                return _response(start_response, "401 Unauthorized", {"error": "authentication_failed"})

        try:
            if path == "/v1/identity/invitations/accept":
                body = _read_json_object(environ)
                if set(body) != {"invitation_token"} or not isinstance(body["invitation_token"], str):
                    raise ValueError("invalid invitation acceptance payload")
                accepted = store.accept_invitation(
                    bearer_token, tenant_id=tenant_id,
                    invitation_token=body["invitation_token"], now_ts=self.clock(),
                )
                return _response(start_response, "200 OK", {
                    "accepted": True, "tenant_id": accepted.tenant_id,
                    "subject": accepted.subject, "role_code": accepted.role_code,
                })

            if path == "/v1/identity/invitations":
                body = _read_json_object(environ)
                if set(body) != {"target_subject", "role_code", "expires_at", "reason_code"}:
                    raise ValueError("invalid invitation payload")
                if any(not isinstance(body[key], str) for key in body):
                    raise ValueError("invitation fields must be strings")
                correlation = UUID(str(environ["nexora.correlation_id"]))
                idempotency_key = environ.get("HTTP_IDEMPOTENCY_KEY")
                if not isinstance(idempotency_key, str) or len(idempotency_key) < 16 or len(idempotency_key) > 128:
                    raise ValueError("a bounded Idempotency-Key header is required")
                created = store.create_invitation(
                    principal, bearer_token=bearer_token,
                    idempotency_key=idempotency_key,
                    target_subject=body["target_subject"],
                    role_code=body["role_code"],
                    expires_at=_aware_datetime(body["expires_at"], "expires_at"),
                    reason_code=body["reason_code"],
                    correlation_id=correlation,
                    now_ts=self.clock(),
                )
                return _response(start_response, "200 OK" if created.replayed else "201 Created", {
                    "invitation_id": str(created.invitation_id),
                    "invitation_token": created.invitation_token,
                    "replayed": created.replayed,
                    "tenant_id": created.tenant_id,
                    "target_subject": created.target_subject,
                    "role_code": created.role_code,
                    "expires_at": created.expires_at.isoformat(),
                })

            parts = path.split("/")
            if (
                len(parts) == 6 and parts[:4] == ["", "v1", "identity", "invitations"]
                and parts[5] == "approve"
            ):
                if environ.get("CONTENT_LENGTH", "0") not in ("", "0"):
                    raise ValueError("approval endpoint does not accept a request body")
                approved = store.approve_invitation(
                    principal, bearer_token=bearer_token,
                    invitation_id=UUID(parts[4]), now_ts=self.clock()
                )
                return _response(start_response, "200 OK", {"approved": approved})

            if len(parts) == 6 and parts[:4] == ["", "v1", "identity", "invitations"] and parts[5] == "cancel":
                body = _read_json_object(environ)
                if set(body) != {"reason_code"} or not isinstance(body["reason_code"], str):
                    raise ValueError("invalid invitation cancellation payload")
                cancelled = store.cancel_invitation(
                    principal, bearer_token=bearer_token, invitation_id=UUID(parts[4]),
                    reason_code=body["reason_code"],
                    correlation_id=UUID(str(environ["nexora.correlation_id"])), now_ts=self.clock(),
                )
                return _response(start_response, "200 OK", {"cancelled": cancelled})

            if path == "/v1/identity/members/role-change":
                body = _read_json_object(environ)
                required = {"target_subject", "expected_version", "role_code", "reason_code", "decision_sha256"}
                if set(body) != required:
                    raise ValueError("invalid role change payload")
                if not isinstance(body["target_subject"], str) or not isinstance(body["role_code"], str) or not isinstance(body["reason_code"], str) or not isinstance(body["decision_sha256"], str):
                    raise ValueError("invalid role change fields")
                if isinstance(body["expected_version"], bool) or not isinstance(body["expected_version"], int):
                    raise ValueError("invalid expected membership version")
                request_id = store.request_role_change(
                    principal, bearer_token=bearer_token, target_subject=body["target_subject"],
                    expected_version=body["expected_version"], role_code=body["role_code"],
                    reason_code=body["reason_code"], correlation_id=UUID(str(environ["nexora.correlation_id"])),
                    decision_sha256=body["decision_sha256"], now_ts=self.clock(),
                )
                return _response(start_response, "202 Accepted", {"request_id": str(request_id), "status": "pending"})

            if len(parts) == 7 and parts[:4] == ["", "v1", "identity", "members"] and parts[4] == "role-change" and parts[6] == "approve":
                body = _read_json_object(environ)
                if set(body) != {"decision_sha256"} or not isinstance(body["decision_sha256"], str):
                    raise ValueError("invalid governance approval payload")
                version = store.approve_governance_request(
                    principal, bearer_token=bearer_token, request_id=UUID(parts[5]),
                    decision_sha256=body["decision_sha256"], now_ts=self.clock(),
                )
                return _response(start_response, "200 OK", {"approved": True, "membership_version": version})

            if path == "/v1/identity/members/recovery-cases":
                body = _read_json_object(environ)
                required = {"case_type", "reason_code", "evidence_sha256", "expires_at"}
                if set(body) != required or any(not isinstance(body[key], str) for key in required):
                    raise ValueError("invalid recovery case payload")
                case_id = store.submit_recovery_case(
                    bearer_token, tenant_id=tenant_id, case_type=body["case_type"],
                    reason_code=body["reason_code"], evidence_sha256=body["evidence_sha256"],
                    correlation_id=UUID(str(environ["nexora.correlation_id"])),
                    expires_at=_aware_datetime(body["expires_at"], "expires_at"), now_ts=self.clock(),
                )
                return _response(start_response, "201 Created", {"case_id": str(case_id), "status": "pending"})

            if len(parts) == 7 and parts[:4] == ["", "v1", "identity", "members"] and parts[4] == "recovery-cases" and parts[6] == "review":
                body = _read_json_object(environ)
                if set(body) != {"approve", "review_reason"} or type(body["approve"]) is not bool or not isinstance(body["review_reason"], str):
                    raise ValueError("invalid recovery review payload")
                approved = store.review_recovery_case(
                    principal, bearer_token=bearer_token, case_id=UUID(parts[5]),
                    approve=body["approve"], review_reason=body["review_reason"], now_ts=self.clock(),
                )
                return _response(start_response, "200 OK", {"reviewed": True, "approved": approved})

            if path in ("/v1/identity/members/suspend", "/v1/identity/members/offboard"):
                body = _read_json_object(environ)
                if set(body) != {"target_subject", "expected_version"}:
                    raise ValueError("invalid membership transition payload")
                target = body["target_subject"]
                version = body["expected_version"]
                if not isinstance(target, str) or isinstance(version, bool) or not isinstance(version, int):
                    raise ValueError("invalid membership transition fields")
                correlation = UUID(str(environ["nexora.correlation_id"]))
                if path.endswith("/suspend"):
                    new_version = store.suspend_member(
                        principal, bearer_token=bearer_token,
                        target_subject=target, expected_version=version,
                        correlation_id=correlation, now_ts=self.clock(),
                    )
                    state = "suspended"
                else:
                    new_version = store.offboard_member(
                        principal, bearer_token=bearer_token,
                        target_subject=target, expected_version=version,
                        correlation_id=correlation, now_ts=self.clock(),
                    )
                    state = "disabled"
                return _response(start_response, "200 OK", {
                    "subject": target, "status": state, "version": new_version,
                })

            return _response(start_response, "404 Not Found", {"error": "not_found"})
        except AuthenticationError:
            unauthenticated_flow = is_acceptance or is_self_service_case
            status = "401 Unauthorized" if unauthenticated_flow else "403 Forbidden"
            return _response(start_response, status, {"error": "authentication_failed" if unauthenticated_flow else "access_denied"})
        except PermissionError:
            return _response(start_response, "403 Forbidden", {"error": "access_denied"})
        except (ValueError, TypeError, OverflowError):
            return _response(start_response, "400 Bad Request", {"error": "invalid_request"})
        except Exception as exc:
            sqlstate = getattr(exc, "sqlstate", None)
            if sqlstate in {"23505", "40001"}:
                return _response(start_response, "409 Conflict", {"error": "membership_state_conflict"})
            if sqlstate == "42501":
                unauthenticated_flow = is_acceptance or is_self_service_case
                status = "401 Unauthorized" if unauthenticated_flow else "403 Forbidden"
                return _response(start_response, status, {"error": "authentication_failed" if unauthenticated_flow else "access_denied"})
            return _response(start_response, "503 Service Unavailable", {"error": "identity_service_unavailable"})

    def _dispatch(self, environ: dict[str, object], start_response: StartResponse) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")
        if method == "GET" and path == "/health":
            return _response(start_response, "200 OK", {
                "status": "ok", "service": "nexora-api", "live_execution": False,
            })
        if isinstance(path, str) and path.startswith("/v1/identity/"):
            if method != "POST":
                return _response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})
            return self._identity_lifecycle(environ, start_response)
        if method != "GET":
            return _response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})
        if path == "/v1/market-data/observations":
            return self._market_data(environ, start_response)
        if path == "/v1/portfolios":
            return self._portfolios(environ, start_response)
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


    def __call__(self, environ: dict[str, object], start_response: StartResponse) -> Iterable[bytes]:
        """Apply request-size, correlation and authenticated tenant quota controls."""
        raw_correlation = environ.get("HTTP_X_CORRELATION_ID")
        try:
            request_correlation = correlation_id(
                raw_correlation if isinstance(raw_correlation, str) else None
            )
        except ValueError:
            request_correlation = correlation_id()
        environ["nexora.correlation_id"] = request_correlation

        extra_headers: dict[str, str] = {}
        request_path = environ.get("PATH_INFO", "")
        request_method = environ.get("REQUEST_METHOD", "")
        is_lifecycle_write = (
            request_method == "POST"
            and isinstance(request_path, str)
            and request_path.startswith("/v1/identity/")
        )

        def secured_start_response(status: str, headers: list[tuple[str, str]]):
            filtered = [
                (key, value) for key, value in headers
                if key.lower() not in {"x-correlation-id", "x-ratelimit-limit",
                                       "x-ratelimit-remaining", "x-ratelimit-reset-after",
                                       "retry-after"}
            ]
            filtered.append(("X-Correlation-ID", request_correlation))
            filtered.extend(extra_headers.items())
            return start_response(status, filtered)

        raw_length = environ.get("CONTENT_LENGTH", "")
        if raw_length in (None, ""):
            content_length = None
        elif (
            not isinstance(raw_length, str) or not raw_length.isascii()
            or not raw_length.isdigit()
        ):
            return _response(
                secured_start_response, "400 Bad Request",
                {"error": "invalid_content_length"},
            )
        elif len(raw_length) > 20:
            return _response(
                secured_start_response, "413 Payload Too Large",
                {"error": "request_too_large"},
            )
        else:
            content_length = int(raw_length)
            try:
                validate_request_size(
                    content_length, maximum_bytes=self.maximum_request_bytes
                )
            except ValueError:
                return _response(
                    secured_start_response, "413 Payload Too Large",
                    {"error": "request_too_large"},
                )

        if environ.get("HTTP_TRANSFER_ENCODING"):
            return _response(
                secured_start_response, "400 Bad Request",
                {"error": "unsupported_transfer_encoding"},
            )

        if content_length is None and environ.get("wsgi.input_terminated"):
            return _response(
                secured_start_response, "411 Length Required",
                {"error": "content_length_required"},
            )
        if content_length not in (None, 0) and not is_lifecycle_write:
            return _response(
                secured_start_response, "400 Bad Request",
                {"error": "request_body_not_supported"},
            )

        input_stream = environ.get("wsgi.input")
        if input_stream is not None:
            try:
                environ["wsgi.input"] = _BoundedInput(
                    input_stream, self.maximum_request_bytes
                )
            except TypeError:
                return _response(
                    secured_start_response, "400 Bad Request",
                    {"error": "invalid_request_stream"},
                )

        path = request_path
        method = request_method
        if isinstance(path, str) and path.startswith("/v1/") and method in {"GET", "POST"}:
            authorization = environ.get("HTTP_AUTHORIZATION", "")
            requested_tenant = environ.get("HTTP_X_TENANT_ID", "")
            is_invitation_acceptance = (
                method == "POST" and path == "/v1/identity/invitations/accept"
            )
            rate_tenants = []
            if is_invitation_acceptance:
                remote_addr = environ.get("REMOTE_ADDR", "unknown")
                if not isinstance(remote_addr, str) or not remote_addr:
                    remote_addr = "unknown"
                ip_bucket = "invite-ip-" + hashlib.sha256(
                    remote_addr.encode("utf-8", errors="replace")
                ).hexdigest()
                rate_tenants.append(ip_bucket)
                if isinstance(requested_tenant, str) and requested_tenant.strip():
                    try:
                        rate_tenants.append(str(UUID(requested_tenant)))
                    except ValueError:
                        pass
            elif (
                isinstance(authorization, str)
                and authorization.startswith("Bearer ")
                and isinstance(requested_tenant, str)
                and requested_tenant.strip()
            ):
                try:
                    principal = self.authentication.authenticate(
                        authorization[7:].strip(),
                        requested_tenant_id=requested_tenant,
                        now_ts=self.clock(),
                    )
                except (AuthenticationError, ValueError, TypeError):
                    # The route returns the established non-disclosing 401 response.
                    return self._dispatch(environ, secured_start_response)
                rate_tenants.append(principal.tenant_id)

            for rate_tenant in rate_tenants:
                try:
                    decision = self.rate_limiter.check(
                        rate_tenant, now=float(self.clock())
                    )
                except RateLimitBackendUnavailable:
                    return _response(
                        secured_start_response, "503 Service Unavailable",
                        {"error": "rate_limit_unavailable"},
                    )
                except ValueError:
                    return _response(
                        secured_start_response, "401 Unauthorized",
                        {"error": "authentication_failed"},
                    )
                extra_headers.update(rate_limit_headers(decision))
                if not decision.allowed:
                    return _response(
                        secured_start_response, "429 Too Many Requests",
                        {"error": "rate_limit_exceeded"},
                    )

        return self._dispatch(environ, secured_start_response)
