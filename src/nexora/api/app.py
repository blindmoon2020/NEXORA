"""Provider-neutral WSGI API boundary with entitlement-aware market-data reads.

Only health, session introspection and explicitly licensed market-data display
are exposed. Portfolio mutations, customer administration and trading routes
remain absent; live execution is always disabled.
"""
from __future__ import annotations

from datetime import datetime
import json
from typing import Callable, Iterable
from urllib.parse import parse_qs
from uuid import UUID

from nexora.data.entitlements import DataUsePurpose
from nexora.data.postgres_store import MarketObservationCursor
from nexora.portfolio.postgres_store import PortfolioCursor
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


def _aware_datetime(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone offset")
    return parsed


class NexoraAPI:
    """WSGI app with fail-closed auth and an optional licensed market-data route."""

    def __init__(
        self,
        authentication: AuthenticationBoundary,
        *,
        clock: Callable[[], int],
        market_observation_store: object | None = None,
        portfolio_store: object | None = None,
    ):
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        if not callable(clock):
            raise TypeError("clock must be callable")
        if market_observation_store is not None and not callable(
            getattr(market_observation_store, "list_page", None)
        ):
            raise TypeError("market_observation_store must provide list_page()")
        if portfolio_store is not None and not callable(getattr(portfolio_store, "list_page", None)):
            raise TypeError("portfolio_store must provide list_page()")
        self.authentication = authentication
        self.clock = clock
        self.market_observation_store = market_observation_store
        self.portfolio_store = portfolio_store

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
            page_size = 500
            if "page_size" in query:
                raw_page_size = query["page_size"][0]
                if not raw_page_size.isascii() or not raw_page_size.isdigit():
                    raise ValueError("page_size must be an integer")
                page_size = int(raw_page_size)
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

    def __call__(self, environ: dict[str, object], start_response: StartResponse) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")
        if method == "GET" and path == "/health":
            return _response(start_response, "200 OK", {
                "status": "ok", "service": "nexora-api", "live_execution": False,
            })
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
