"""Atomic PostgreSQL paper-order creation bound to one-time human approval."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID, uuid4

from nexora.storage.postgres import PostgresTenantDatabase


class ApprovalRejected(PermissionError):
    """The approval is missing, expired, consumed or does not bind this decision."""


class IdempotencyConflict(ValueError):
    """An idempotency key was reused with different order parameters."""


class ExecutionHalted(PermissionError):
    """The durable tenant kill switch is active or its state is unavailable."""


class PostgresPaperOrderStore:
    """Consume approval and create a paper order in one tenant-scoped transaction."""

    def __init__(
        self,
        database: PostgresTenantDatabase,
        *,
        maximum_mfa_age_seconds: int = 300,
        clock_skew_seconds: int = 30,
        allow_legacy_unsigned_approval_rows: bool = False,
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
        if type(allow_legacy_unsigned_approval_rows) is not bool:
            raise TypeError("allow_legacy_unsigned_approval_rows must be a strict boolean")
        self._clock_skew_seconds = clock_skew_seconds
        self._allow_legacy_unsigned_approval_rows = allow_legacy_unsigned_approval_rows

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
        risk_decision_sha256: str | None = None,
        approval_evidence=None,
        approval_verifier=None,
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

        strict_binding = None
        if approval_evidence is not None or approval_verifier is not None:
            if approval_evidence is None or approval_verifier is None:
                raise ValueError("approval evidence and trusted signature verifier must be supplied together")
            from nexora.execution.postgres_approval import (
                _validate_signed_evidence, paper_order_subject_digest,
            )
            if risk_decision_sha256 is None:
                raise ApprovalRejected("risk decision hash is required for portfolio-bound signed approval")
            expected_subject_hash = paper_order_subject_digest(
                tenant_id=tenant_id, portfolio_id=portfolio_id, instrument_id=instrument_id,
                risk_decision_sha256=risk_decision_sha256, action_scope="paper_order:create",
            )
            if decision_hash != expected_subject_hash:
                raise ApprovalRejected("order decision hash does not bind this portfolio and instrument")
            evidence_approval_id, nonce_hash, evidence_hash = _validate_signed_evidence(
                approval_evidence, verifier=approval_verifier,
                tenant_id=tenant_id, initiator_subject=approval_evidence.initiator_subject,
                decision_sha256=expected_subject_hash, action_scope="paper_order:create",
                now_ts=now_ts, maximum_mfa_age_seconds=self._maximum_mfa_age_seconds,
            )
            if evidence_approval_id != approval_id:
                raise ValueError("approval ID does not match signed approval evidence")
            strict_binding = (approval_evidence, nonce_hash, evidence_hash)
        elif not self._allow_legacy_unsigned_approval_rows:
            raise ApprovalRejected("verified signed approval evidence is required")

        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "paper_order:create" not in principal.scopes:
                raise PermissionError("paper_order:create scope is required")

            if strict_binding is None:
                approval_query = """SELECT initiator_subject, decision_hash, consumed_at, expires_at,
                                           action_scope, authentication_strength, mfa_verified_at
                                    FROM nexora.human_approvals
                                    WHERE tenant_id=%s AND approval_id=%s
                                    FOR UPDATE"""
            else:
                approval_query = """SELECT initiator_subject, decision_hash, consumed_at, expires_at,
                                           action_scope, authentication_strength, mfa_verified_at,
                                           approver_subject, nonce_hash, evidence_sha256, revoked_at, created_at,
                                           portfolio_id, instrument_id
                                    FROM nexora.human_approvals
                                    WHERE tenant_id=%s AND approval_id=%s
                                    FOR UPDATE"""
            approval = connection.execute(
                approval_query, (principal.tenant_id, approval_id)
            ).fetchone()
            if approval is None:
                raise ApprovalRejected("approval evidence was not found")
            if strict_binding is None:
                (
                    initiator_subject, approved_hash, consumed_at, expires_at,
                    action_scope, authentication_strength, mfa_verified_at,
                ) = approval
                approver_subject = nonce_hash = evidence_sha256 = revoked_at = created_at = None
            else:
                (
                    initiator_subject, approved_hash, consumed_at, expires_at,
                    action_scope, authentication_strength, mfa_verified_at,
                    approver_subject, nonce_hash, evidence_sha256, revoked_at, created_at,
                    approved_portfolio_id, approved_instrument_id,
                ) = approval
            if initiator_subject != principal.subject:
                raise ApprovalRejected("authenticated initiator does not match approval")
            if strict_binding is not None and (
                approved_portfolio_id != portfolio_id or approved_instrument_id != instrument_id
            ):
                raise ApprovalRejected("approval is bound to a different portfolio or instrument")
            if approved_hash != decision_hash:
                raise ApprovalRejected("approval does not bind the submitted decision")
            if action_scope != "paper_order:create":
                raise ApprovalRejected("approval action scope does not authorize paper order creation")
            if authentication_strength not in ("mfa", "hardware_key", "qualified_signature") or mfa_verified_at is None:
                raise ApprovalRejected("approval lacks acceptable strong-authentication evidence")
            if strict_binding is not None:
                evidence, expected_nonce_hash, expected_evidence_hash = strict_binding
                if principal.subject != evidence.initiator_subject:
                    raise ApprovalRejected("authenticated initiator does not match signed evidence")
                if (approver_subject != evidence.approver_subject
                        or nonce_hash != expected_nonce_hash
                        or evidence_sha256 != expected_evidence_hash
                        or approved_portfolio_id != portfolio_id
                        or approved_instrument_id != instrument_id):
                    raise ApprovalRejected("stored approval does not match signed evidence or target portfolio/instrument")
                if revoked_at is not None:
                    raise ApprovalRejected("approval has been revoked")
                expected_mfa = datetime.fromtimestamp(evidence.mfa_authenticated_at, tz=timezone.utc)
                expected_expiry = datetime.fromtimestamp(evidence.expires_at, tz=timezone.utc)
                expected_issued = datetime.fromtimestamp(evidence.issued_at, tz=timezone.utc)
                if (mfa_verified_at != expected_mfa or expires_at != expected_expiry
                        or created_at != expected_issued):
                    raise ApprovalRejected("stored approval timestamps do not match signed evidence")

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

            # Serialize new order admission with durable halt/resume transitions.
            # Missing state is not interpreted as "running": fail closed.
            control = connection.execute(
                """SELECT halted, generation
                   FROM nexora.tenant_control_state
                   WHERE tenant_id=%s
                   FOR SHARE""",
                (principal.tenant_id,),
            ).fetchone()
            if control is None:
                raise ExecutionHalted("durable tenant kill-switch state is missing")
            if control[0] is not False:
                raise ExecutionHalted("durable tenant kill switch is active")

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


    def resolve_instrument_id(
        self, *, bearer_token: str, tenant_id: str, now_ts: int, symbol: str,
    ) -> UUID:
        """Resolve an active canonical instrument under the authenticated tenant request."""
        if not isinstance(symbol, str) or not symbol.strip() or symbol != symbol.strip():
            raise ValueError("canonical symbol is required without surrounding whitespace")
        canonical = symbol.upper()
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if "paper_order:create" not in principal.scopes:
                raise PermissionError("paper_order:create scope is required")
            rows = connection.execute(
                """SELECT instrument_id FROM nexora.instruments
                   WHERE canonical_symbol=%s AND active=true""",
                (canonical,),
            ).fetchall()
            if len(rows) != 1:
                raise LookupError("active canonical instrument was not found uniquely")
            return rows[0][0]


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
            initialized = connection.execute(
                """SELECT nexora.initialize_paper_account(%s,%s,%s,%s)""",
                (portfolio_id, base_currency, initial_cash_base, principal.subject),
            ).fetchone()
            if initialized is None:
                raise RuntimeError("PostgreSQL paper account initialization returned no result")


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
            if "paper_accounting:audit:read" not in principal.scopes:
                raise PermissionError("paper_accounting:audit:read scope is required")
            row = connection.execute(
                "SELECT nexora.verify_paper_accounting_audit(%s)",
                (portfolio_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("PostgreSQL audit verification returned no result")
            return bool(row[0])


    def accept_order(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        order_id: UUID, idempotency_key: str, reason: str,
    ) -> UUID:
        """Accept a pending paper order into the paper-execution queue."""
        return self._transition_order(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts,
            order_id=order_id, idempotency_key=idempotency_key, reason=reason,
            event_type="accepted", required_scope="paper_order:accept",
        )

    def cancel_order(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        order_id: UUID, idempotency_key: str, reason: str,
    ) -> UUID:
        """Cancel only the unfilled remainder; preserve all previously recorded fills."""
        return self._transition_order(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts,
            order_id=order_id, idempotency_key=idempotency_key, reason=reason,
            event_type="cancelled", required_scope="paper_order:cancel",
        )

    def reject_order(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        order_id: UUID, idempotency_key: str, reason: str,
    ) -> UUID:
        """Reject an unfilled pending/accepted order; partial fills cannot be rejected."""
        return self._transition_order(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts,
            order_id=order_id, idempotency_key=idempotency_key, reason=reason,
            event_type="rejected", required_scope="paper_order:reject",
        )

    def _transition_order(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        order_id: UUID, idempotency_key: str, reason: str,
        event_type: str, required_scope: str,
    ) -> UUID:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(order_id, UUID):
            raise TypeError("order_id must be a UUID")
        if event_type not in ("accepted", "cancelled", "rejected"):
            raise ValueError("unsupported paper-order lifecycle event")
        if (
            not isinstance(idempotency_key, str)
            or idempotency_key != idempotency_key.strip()
            or not 8 <= len(idempotency_key) <= 200
        ):
            raise ValueError("idempotency_key must contain 8 to 200 characters without surrounding whitespace")
        if not isinstance(reason, str) or reason != reason.strip() or not 1 <= len(reason) <= 1000:
            raise ValueError("reason must contain 1 to 1000 non-whitespace characters")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if required_scope not in principal.scopes:
                raise PermissionError(f"{required_scope} scope is required")
            payload = {
                "tenant_id": principal.tenant_id,
                "order_id": str(order_id),
                "event_type": event_type,
                "reason": reason,
                "actor_subject": principal.subject,
            }
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
            payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

            # Serialize retries on the same tenant-scoped idempotency key before
            # reading the event table or attempting a state transition.
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"{principal.tenant_id}:{idempotency_key}",),
            )
            previous = connection.execute(
                """SELECT lifecycle_event_id,payload_sha256
                   FROM nexora.paper_order_lifecycle_events
                   WHERE tenant_id=%s AND idempotency_key=%s""",
                (principal.tenant_id, idempotency_key),
            ).fetchone()
            if previous is not None:
                if previous[1] != payload_hash:
                    raise IdempotencyConflict("lifecycle idempotency key is bound to different event content")
                return previous[0]

            order = connection.execute(
                """SELECT order_status,quantity
                   FROM nexora.paper_orders
                   WHERE tenant_id=%s AND order_id=%s
                   FOR UPDATE""",
                (principal.tenant_id, order_id),
            ).fetchone()
            if order is None:
                raise ValueError("paper order was not found")
            status, ordered_quantity = order
            filled_row = connection.execute(
                """SELECT COALESCE(sum(executed_quantity),0)
                   FROM nexora.paper_fills
                   WHERE tenant_id=%s AND order_id=%s""",
                (principal.tenant_id, order_id),
            ).fetchone()
            filled_quantity = filled_row[0]
            if event_type == "accepted":
                if status != "pending" or filled_quantity != 0:
                    raise ValueError("only an unfilled pending paper order can be accepted")
            elif event_type == "cancelled":
                if status not in ("pending", "accepted", "partially_filled"):
                    raise ValueError("only an open paper order can be cancelled")
                if filled_quantity >= ordered_quantity:
                    raise ValueError("a fully executed paper order cannot be cancelled")
            else:
                if status not in ("pending", "accepted") or filled_quantity != 0:
                    raise ValueError("only an unfilled pending/accepted paper order can be rejected")

            connection.execute(
                """UPDATE nexora.paper_orders
                   SET order_status=%s,updated_at=clock_timestamp()
                   WHERE tenant_id=%s AND order_id=%s""",
                (event_type, principal.tenant_id, order_id),
            )
            lifecycle_event_id = uuid4()
            connection.execute(
                """INSERT INTO nexora.paper_order_lifecycle_events
                   (tenant_id,lifecycle_event_id,order_id,event_type,idempotency_key,
                    actor_subject,reason,payload_sha256)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    principal.tenant_id, lifecycle_event_id, order_id, event_type,
                    idempotency_key, principal.subject, reason, payload_hash,
                ),
            )
            return lifecycle_event_id
