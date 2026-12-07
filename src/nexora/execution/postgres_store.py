"""Atomic PostgreSQL paper-order creation bound to one-time human approval."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from nexora.storage.postgres import PostgresTenantDatabase


class ApprovalRejected(PermissionError):
    """The approval is missing, expired, consumed or does not bind this decision."""


class IdempotencyConflict(ValueError):
    """An idempotency key was reused with different order parameters."""


class PostgresPaperOrderStore:
    """Consume approval and create a paper order in one tenant-scoped transaction."""

    def __init__(
        self,
        database: PostgresTenantDatabase,
        *,
        maximum_mfa_age_seconds: int = 300,
        clock_skew_seconds: int = 30,
    ):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        for name, value in (
            ("maximum_mfa_age_seconds", maximum_mfa_age_seconds),
            ("clock_skew_seconds", clock_skew_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if maximum_mfa_age_seconds == 0:
            raise ValueError("maximum_mfa_age_seconds must be positive")
        self._database = database
        self._maximum_mfa_age_seconds = maximum_mfa_age_seconds
        self._clock_skew_seconds = clock_skew_seconds

    def create_approved_order(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        approval_id: UUID,
        portfolio_id: UUID,
        instrument_id: UUID,
        idempotency_key: str,
        decision_hash: str,
        side: str,
        quantity: Decimal,
    ) -> UUID:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not all(isinstance(value, UUID) for value in (approval_id, portfolio_id, instrument_id)):
            raise TypeError("approval_id, portfolio_id and instrument_id must be UUID values")
        if (
            not isinstance(idempotency_key, str)
            or idempotency_key != idempotency_key.strip()
            or not 8 <= len(idempotency_key) <= 200
        ):
            raise ValueError("idempotency_key must contain 8 to 200 characters without surrounding whitespace")
        if not isinstance(decision_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", decision_hash):
            raise ValueError("decision_hash must be a lowercase SHA-256 hex digest")
        if side not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        if not isinstance(quantity, Decimal) or not quantity.is_finite() or quantity <= 0:
            raise ValueError("quantity must be a finite positive Decimal")
        if quantity.adjusted() >= 20 or quantity.normalize().as_tuple().exponent < -12:
            raise ValueError("quantity exceeds PostgreSQL numeric(32, 12) precision")

        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "paper_order:create" not in principal.scopes:
                raise PermissionError("paper_order:create scope is required")

            approval = connection.execute(
                """SELECT initiator_subject, decision_hash, consumed_at, expires_at,
                          action_scope, authentication_strength, mfa_verified_at
                   FROM nexora.human_approvals
                   WHERE tenant_id=%s AND approval_id=%s
                   FOR UPDATE""",
                (principal.tenant_id, approval_id),
            ).fetchone()
            if approval is None:
                raise ApprovalRejected("approval evidence was not found")
            (
                initiator_subject, approved_hash, consumed_at, expires_at,
                action_scope, authentication_strength, mfa_verified_at,
            ) = approval
            if initiator_subject != principal.subject:
                raise ApprovalRejected("authenticated initiator does not match approval")
            if approved_hash != decision_hash:
                raise ApprovalRejected("approval does not bind the submitted decision")
            if action_scope != "paper_order:create":
                raise ApprovalRejected("approval action scope does not authorize paper order creation")
            if authentication_strength not in ("mfa", "hardware_key", "qualified_signature") or mfa_verified_at is None:
                raise ApprovalRejected("approval lacks acceptable strong-authentication evidence")

            existing = connection.execute(
                """SELECT order_id, approval_id, portfolio_id, instrument_id,
                          decision_hash, side, quantity
                   FROM nexora.paper_orders
                   WHERE tenant_id=%s AND idempotency_key=%s""",
                (principal.tenant_id, idempotency_key),
            ).fetchone()
            if existing is not None:
                existing_id, existing_approval, existing_portfolio, existing_instrument, existing_hash, existing_side, existing_quantity = existing
                if (
                    existing_approval == approval_id
                    and existing_portfolio == portfolio_id
                    and existing_instrument == instrument_id
                    and existing_hash == decision_hash
                    and existing_side == side
                    and existing_quantity == quantity
                ):
                    return existing_id
                raise IdempotencyConflict("idempotency key is already bound to another order")

            if consumed_at is not None or expires_at is None:
                raise ApprovalRejected("approval has already been consumed or is invalid")
            if not isinstance(mfa_verified_at, datetime) or mfa_verified_at.tzinfo is None or mfa_verified_at.utcoffset() is None:
                raise ApprovalRejected("approval MFA evidence must be timezone-aware")
            trusted_now = datetime.fromtimestamp(now_ts, tz=timezone.utc)
            mfa_age_seconds = (trusted_now - mfa_verified_at.astimezone(timezone.utc)).total_seconds()
            if mfa_age_seconds < -self._clock_skew_seconds:
                raise ApprovalRejected("approval MFA evidence is from the future")
            if mfa_age_seconds > self._maximum_mfa_age_seconds:
                raise ApprovalRejected("approval MFA evidence is stale")
            consumed = connection.execute(
                """UPDATE nexora.human_approvals
                   SET consumed_at=clock_timestamp()
                   WHERE tenant_id=%s AND approval_id=%s
                     AND consumed_at IS NULL AND expires_at > clock_timestamp()
                     AND decision_hash=%s
                   RETURNING approval_id""",
                (principal.tenant_id, approval_id, decision_hash),
            ).fetchone()
            if consumed is None:
                raise ApprovalRejected("approval expired or was concurrently consumed")

            created = connection.execute(
                """INSERT INTO nexora.paper_orders
                   (tenant_id, portfolio_id, instrument_id, approval_id,
                    idempotency_key, decision_hash, side, quantity, order_status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'pending')
                   RETURNING order_id""",
                (
                    principal.tenant_id, portfolio_id, instrument_id, approval_id,
                    idempotency_key, decision_hash, side, quantity,
                ),
            ).fetchone()
            if created is None:
                raise RuntimeError("paper order insert returned no identifier")
            return created[0]
