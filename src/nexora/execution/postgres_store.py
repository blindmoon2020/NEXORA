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


    def initialize_paper_account(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        portfolio_id: UUID, base_currency: str, initial_cash_base: Decimal,
    ) -> None:
        """Create a paper cash account once under a dedicated authenticated scope."""
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(portfolio_id, UUID):
            raise TypeError("portfolio_id must be a UUID")
        if not isinstance(base_currency, str) or not re.fullmatch(r"[A-Z]{3}", base_currency):
            raise ValueError("base_currency must be a three-letter uppercase code")
        if not isinstance(initial_cash_base, Decimal) or not initial_cash_base.is_finite() or initial_cash_base < 0:
            raise ValueError("initial_cash_base must be a finite non-negative Decimal")
        if initial_cash_base != 0 and initial_cash_base.adjusted() >= 18 or initial_cash_base.normalize().as_tuple().exponent < -10:
            raise ValueError("initial_cash_base exceeds PostgreSQL numeric(28, 10) precision")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if "paper_account:initialize" not in principal.scopes:
                raise PermissionError("paper_account:initialize scope is required")
            import hashlib
            import json
            created = connection.execute(
                """INSERT INTO nexora.paper_accounting_accounts
                   (tenant_id,portfolio_id,base_currency,cash_base)
                   VALUES (%s,%s,%s,%s)
                   ON CONFLICT (tenant_id,portfolio_id) DO NOTHING
                   RETURNING portfolio_id""",
                (principal.tenant_id, portfolio_id, base_currency, initial_cash_base),
            ).fetchone()
            if created is not None:
                payload = {
                    "portfolio_id": str(portfolio_id),
                    "base_currency": base_currency,
                    "initial_cash_base": format(initial_cash_base, "f"),
                }
                canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
                payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                connection.execute(
                    """INSERT INTO nexora.audit_events
                       (tenant_id,actor_subject,correlation_id,event_type,payload_hash,payload)
                       VALUES (%s,%s,%s,'paper_account.initialized',%s,%s::jsonb)""",
                    (
                        principal.tenant_id, principal.subject,
                        f"paper-account-init:{portfolio_id}", payload_hash, canonical,
                    ),
                )
            existing = connection.execute(
                """SELECT base_currency,cash_base
                   FROM nexora.paper_accounting_accounts
                   WHERE tenant_id=%s AND portfolio_id=%s""",
                (principal.tenant_id, portfolio_id),
            ).fetchone()
            if existing is None or existing[0].strip() != base_currency or existing[1] != initial_cash_base:
                raise IdempotencyConflict("paper account already exists with different opening terms")

    def record_paper_fill_and_accounting(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        fill_id: UUID, order_id: UUID, execution_price: Decimal,
        executed_quantity: Decimal, fee_amount: Decimal, fee_currency: str,
        executed_at: datetime, contract_multiplier: Decimal,
        price_fx_to_base: Decimal, fee_fx_to_base: Decimal,
    ) -> UUID:
        """Persist the observed paper fill and all accounting effects atomically in PostgreSQL."""
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(fill_id, UUID) or not isinstance(order_id, UUID):
            raise TypeError("fill_id and order_id must be UUID values")
        for name, value, allow_zero in (
            ("execution_price", execution_price, False),
            ("executed_quantity", executed_quantity, False),
            ("fee_amount", fee_amount, True),
            ("contract_multiplier", contract_multiplier, False),
            ("price_fx_to_base", price_fx_to_base, False),
            ("fee_fx_to_base", fee_fx_to_base, False),
        ):
            if not isinstance(value, Decimal) or not value.is_finite() or (value < 0 if allow_zero else value <= 0):
                raise ValueError(f"{name} must be a finite {'non-negative' if allow_zero else 'positive'} Decimal")
        precision = {
            "execution_price": (18, 10),
            "executed_quantity": (20, 12),
            "fee_amount": (18, 10),
            "contract_multiplier": (12, 8),
            "price_fx_to_base": (10, 10),
            "fee_fx_to_base": (10, 10),
        }
        for name, value, _allow_zero in (
            ("execution_price", execution_price, False),
            ("executed_quantity", executed_quantity, False),
            ("fee_amount", fee_amount, True),
            ("contract_multiplier", contract_multiplier, False),
            ("price_fx_to_base", price_fx_to_base, False),
            ("fee_fx_to_base", fee_fx_to_base, False),
        ):
            integer_digits, scale = precision[name]
            if value.normalize().as_tuple().exponent < -scale or (value != 0 and value.adjusted() >= integer_digits):
                raise ValueError(f"{name} exceeds PostgreSQL numeric precision")
        if not isinstance(fee_currency, str) or not re.fullmatch(r"[A-Z]{3}", fee_currency):
            raise ValueError("fee_currency must be a three-letter uppercase code")
        if not isinstance(executed_at, datetime) or executed_at.tzinfo is None or executed_at.utcoffset() is None:
            raise ValueError("executed_at must be timezone-aware")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if "paper_order:fill" not in principal.scopes:
                raise PermissionError("paper_order:fill scope is required")
            result = connection.execute(
                """SELECT nexora.record_paper_fill_and_accounting(
                       %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    fill_id, order_id, execution_price, executed_quantity,
                    fee_amount, fee_currency, executed_at, contract_multiplier,
                    price_fx_to_base, fee_fx_to_base,
                ),
            ).fetchone()
            if result is None or result[0] != fill_id:
                raise RuntimeError("PostgreSQL paper fill accounting returned an unexpected identifier")
            return result[0]

    def verify_paper_accounting_audit(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        portfolio_id: UUID,
    ) -> bool:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(portfolio_id, UUID):
            raise TypeError("portfolio_id must be a UUID")
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if "paper_order:fill" not in principal.scopes:
                raise PermissionError("paper_order:fill scope is required")
            row = connection.execute(
                "SELECT nexora.verify_paper_accounting_audit(%s)",
                (portfolio_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("PostgreSQL audit verification returned no result")
            return bool(row[0])
