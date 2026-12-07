"""Tenant-scoped PostgreSQL portfolio reads with stable keyset pagination."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from nexora.storage.postgres import PostgresTenantDatabase


@dataclass(frozen=True, slots=True)
class PortfolioCursor:
    updated_at: datetime
    portfolio_id: UUID

    def __post_init__(self) -> None:
        if (
            not isinstance(self.updated_at, datetime)
            or self.updated_at.tzinfo is None
            or self.updated_at.utcoffset() is None
        ):
            raise ValueError("updated_at cursor must be timezone-aware")
        if not isinstance(self.portfolio_id, UUID):
            raise TypeError("portfolio_id cursor must be UUID")


@dataclass(frozen=True, slots=True)
class PortfolioRecord:
    portfolio_id: UUID
    name: str
    base_currency: str
    version: int
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.portfolio_id, UUID):
            raise TypeError("portfolio_id must be UUID")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("portfolio name must be non-empty")
        if (
            not isinstance(self.base_currency, str)
            or len(self.base_currency) != 3
            or not self.base_currency.isascii()
            or not self.base_currency.isalpha()
            or self.base_currency != self.base_currency.upper()
        ):
            raise ValueError("base_currency must be a three-letter uppercase code")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("portfolio version must be a positive integer")
        for name in ("created_at", "updated_at"):
            value = getattr(self, name)
            if (
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
            ):
                raise ValueError(f"{name} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class PortfolioPage:
    portfolios: tuple[PortfolioRecord, ...]
    next_cursor: PortfolioCursor | None
    has_more: bool


class PostgresPortfolioStore:
    """Read tenant-owned portfolios under verified RLS and a bounded cursor."""

    _SELECT = """SELECT portfolio_id, name, base_currency, version, created_at, updated_at
                 FROM nexora.portfolios
                 WHERE tenant_id=%s"""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def list_page(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        page_size: int = 50,
        cursor: PortfolioCursor | None = None,
    ) -> PortfolioPage:
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            raise ValueError("page_size must be an integer between 1 and 100")
        if cursor is not None and not isinstance(cursor, PortfolioCursor):
            raise TypeError("cursor must be PortfolioCursor or None")

        query = self._SELECT
        params: list[object] = [tenant_id]
        if cursor is not None:
            query += " AND (updated_at, portfolio_id) < (%s, %s)"
            params.extend((cursor.updated_at, cursor.portfolio_id))
        query += " ORDER BY updated_at DESC, portfolio_id DESC LIMIT %s"
        params.append(page_size + 1)

        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "portfolio:read" not in principal.scopes:
                raise PermissionError("portfolio:read scope is required")
            params[0] = principal.tenant_id
            rows = connection.execute(query, tuple(params)).fetchall()

        has_more = len(rows) > page_size
        portfolios = tuple(PortfolioRecord(*row) for row in rows[:page_size])
        next_cursor = None
        if has_more and portfolios:
            last = portfolios[-1]
            next_cursor = PortfolioCursor(last.updated_at, last.portfolio_id)
        return PortfolioPage(portfolios, next_cursor, has_more)
