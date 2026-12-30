"""Risk-gated, cryptographically approved paper order workflow; no broker connectivity."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
from decimal import Decimal, InvalidOperation
from typing import Protocol

from nexora.data.fx import FxConversionResult

from nexora.risk import RiskGate
from nexora.risk.models import RiskState
from nexora.security.approval import (
    ApprovalEvidence, ApprovalReplayStore, ApprovalSignatureVerifier,
    authorize_sensitive_action,
)
from .orders import Fill, Order
from .accounting import AccountingFill, AccountingState
from .sqlite_ledger import SQLitePaperLedger
from .policy import ExecutionMode, validate_execution_mode


class ExecutionHaltCheck(Protocol):
    def is_halted(self, *, tenant_id: str, bearer_token: str, now_ts: int) -> bool:
        """Read the durable tenant kill switch; errors must propagate."""


class SubmissionStatus(str, Enum):
    REJECTED_BY_RISK = "rejected_by_risk"
    PENDING_HUMAN_APPROVAL = "pending_human_approval"
    ACCEPTED_FOR_PAPER = "accepted_for_paper"


@dataclass(frozen=True, slots=True)
class PaperSubmission:
    order_id: str
    status: SubmissionStatus
    risk_reason: str
    order: Order | None


def paper_decision_digest(
    *, order_id: str, symbol: str, side: str, entry: float, stop: float,
    equity: float, now_ts: int, decision_units: float, risk_amount: float,
    risk_reason: str, state: RiskState,
    unit_value_multiplier: float = 1.0, quote_to_account_fx: float = 1.0,
    fx_conversion: FxConversionResult | None = None,
) -> str:
    """Canonical hash binding approval to the complete risk/order snapshot."""
    payload = {
        "order_id": order_id, "symbol": symbol, "side": side,
        "entry": entry, "stop": stop, "equity": equity, "now_ts": now_ts,
        "decision_units": decision_units, "risk_amount": risk_amount,
        "risk_reason": risk_reason,
        "unit_value_multiplier": unit_value_multiplier,
        "quote_to_account_fx": str(quote_to_account_fx) if isinstance(quote_to_account_fx, Decimal) else quote_to_account_fx,
        "fx_conversion": None if fx_conversion is None else {
            "from_currency": fx_conversion.from_currency,
            "to_currency": fx_conversion.to_currency,
            "amount": str(fx_conversion.amount),
            "converted_amount": str(fx_conversion.converted_amount),
            "rate": str(fx_conversion.rate),
            "provider_id": fx_conversion.provider_id,
            "event_ts": fx_conversion.event_ts,
            "received_ts": fx_conversion.received_ts,
            "spread_bps": str(fx_conversion.spread_bps),
        },
        "risk_state": {
            "day_start_equity": state.day_start_equity,
            "peak_equity": state.peak_equity,
            "realized_pnl_today": state.realized_pnl_today,
            "unrealized_pnl": state.unrealized_pnl,
            "daily_trades": state.daily_trades,
            "open_positions": state.open_positions,
            "kill_switch_reason": state.kill_switch_reason,
            "as_of_ts": state.as_of_ts,
        },
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PaperExecutionWorkflow:
    """Legacy SQLite-only workflow; explicit opt-in is mandatory.

    Production composition must use PostgresPaperExecutionWorkflow. This class
    remains solely for compatibility tests and local, non-production exercises.
    """

    def __init__(
        self, risk_gate: RiskGate, ledger: SQLitePaperLedger, *,
        approval_verifier: ApprovalSignatureVerifier,
        approval_replay_store: ApprovalReplayStore,
        kill_switch: ExecutionHaltCheck,
        legacy_mode: bool = False,
    ):
        if legacy_mode is not True:
            raise RuntimeError(
                "SQLite paper execution is legacy-only; pass legacy_mode=True "
                "only for isolated tests/local exercises or use PostgresPaperExecutionWorkflow"
            )
        if approval_verifier is None or approval_replay_store is None or kill_switch is None:
            raise TypeError("trusted approval verifier, replay store and durable kill switch are mandatory")
        self.risk_gate = risk_gate
        self.ledger = ledger
        self.approval_verifier = approval_verifier
        self.approval_replay_store = approval_replay_store
        self.kill_switch = kill_switch

    def submit(
        self, *, order_id: str, symbol: str, side: str, entry: float, stop: float,
        equity: float, state: RiskState, now_ts: int, tenant_id: str,
        initiator_subject: str, bearer_token: str, approval_evidence: ApprovalEvidence | None,
        volatility_scalar: float = 1.0,
        unit_value_multiplier: float = 1.0,
        quote_to_account_fx: float = 1.0,
        quote_currency: str | None = None,
        account_currency: str | None = None,
        fx_conversion: FxConversionResult | None = None,
        fx_max_age_seconds: int = 30,
        fx_max_spread_bps: float = 25.0,
        mode: ExecutionMode = ExecutionMode.PAPER,
    ) -> PaperSubmission:
        validate_execution_mode(mode)
        if not isinstance(order_id, str) or not order_id.strip() or not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("order_id and symbol are required")
        if side not in ("long", "short"):
            raise ValueError("side must be long or short")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required")
        if not isinstance(initiator_subject, str) or not initiator_subject.strip():
            raise ValueError("initiator_subject is required")
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("authenticated bearer_token is required")

        # When currency context is supplied, cross-currency sizing requires
        # a fresh, source-backed FX result; a caller-supplied float alone is not evidence.
        if (quote_currency is None) != (account_currency is None):
            raise ValueError("quote_currency and account_currency must be supplied together")
        if quote_currency is not None:
            for name, value in (("quote_currency", quote_currency), ("account_currency", account_currency)):
                if not isinstance(value, str) or len(value) != 3 or not value.isalpha() or value.upper() != value:
                    raise ValueError(f"{name} must be a three-letter uppercase currency code")
            if isinstance(fx_max_age_seconds, bool) or not isinstance(fx_max_age_seconds, int) or fx_max_age_seconds < 1:
                raise ValueError("fx_max_age_seconds must be a positive integer")
            if isinstance(fx_max_spread_bps, bool) or not isinstance(fx_max_spread_bps, (int, float)) or not math.isfinite(float(fx_max_spread_bps)) or fx_max_spread_bps < 0:
                raise ValueError("fx_max_spread_bps must be finite and non-negative")
            if quote_currency == account_currency:
                if fx_conversion is not None or quote_to_account_fx != 1.0:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "same-currency sizing must use identity FX rate 1.0", None)
            else:
                if not isinstance(fx_conversion, FxConversionResult):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "verified timestamped FX conversion required", None)
                if (fx_conversion.from_currency, fx_conversion.to_currency) != (quote_currency, account_currency):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion currency pair mismatch", None)
                if fx_conversion.provider_id == "identity" or fx_conversion.event_ts > now_ts or fx_conversion.received_ts > now_ts:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion source or timestamp is invalid", None)
                if now_ts - fx_conversion.event_ts > fx_max_age_seconds:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion is stale", None)
                if fx_conversion.spread_bps > fx_max_spread_bps:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion spread exceeds configured limit", None)
                try:
                    supplied_fx_rate = (
                        quote_to_account_fx
                        if isinstance(quote_to_account_fx, Decimal)
                        else Decimal(str(quote_to_account_fx))
                    )
                except (InvalidOperation, ValueError, TypeError):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX rate does not match the approved conversion evidence", None)
                if not supplied_fx_rate.is_finite() or supplied_fx_rate != fx_conversion.rate:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX rate does not match the approved conversion evidence", None)
        elif fx_conversion is not None:
            raise ValueError("FX conversion evidence requires explicit quote and account currencies")

        # A failed durable-state read propagates and prevents order creation.
        if self.kill_switch.is_halted(
            tenant_id=tenant_id, bearer_token=bearer_token, now_ts=now_ts
        ):
            return PaperSubmission(
                order_id, SubmissionStatus.REJECTED_BY_RISK,
                "durable tenant kill switch is active", None,
            )

        decision = self.risk_gate.evaluate(
            symbol=symbol, side=side, entry=entry, stop=stop, equity=equity,
            state=state, volatility_scalar=volatility_scalar, now_ts=now_ts,
            unit_value_multiplier=unit_value_multiplier,
            # RiskGate is currently float-based. Keep the FX evidence Decimal
            # in the approval digest, and make this precision boundary explicit.
            quote_to_account_fx=float(
                fx_conversion.rate if quote_currency is not None and quote_currency != account_currency
                and fx_conversion is not None else quote_to_account_fx
            ),
        )
        if not decision.approved:
            return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK, decision.reason, None)
        if approval_evidence is None:
            return PaperSubmission(
                order_id, SubmissionStatus.PENDING_HUMAN_APPROVAL,
                "authenticated signed human approval required before paper order creation", None,
            )

        decision_hash = paper_decision_digest(
            order_id=order_id, symbol=symbol, side=side, entry=entry, stop=stop,
            equity=equity, now_ts=now_ts, decision_units=decision.units,
            risk_amount=decision.risk_amount, risk_reason=decision.reason, state=state,
            unit_value_multiplier=unit_value_multiplier,
            quote_to_account_fx=quote_to_account_fx,
            fx_conversion=fx_conversion,
        )
        authorize_sensitive_action(
            approval_evidence, verifier=self.approval_verifier,
            replay_store=self.approval_replay_store, tenant_id=tenant_id,
            initiator_subject=initiator_subject, decision_sha256=decision_hash,
            action_scope="paper_order:create", now_ts=now_ts,
        )
        order = Order(
            order_id=order_id, symbol=symbol,
            side="buy" if side == "long" else "sell",
            quantity=decision.units, created_ts=now_ts,
        )
        self.ledger.create_order(order)
        return PaperSubmission(order_id, SubmissionStatus.ACCEPTED_FOR_PAPER, decision.reason, order)

    def record_fill(
        self, fill: Fill, accounting_fill: AccountingFill
    ) -> tuple[Order, AccountingState]:
        """Record an observed paper fill and its accounting effects atomically."""
        return self.ledger.apply_fill_and_accounting(fill, accounting_fill)



class PostgresPaperExecutionWorkflow:
    """PostgreSQL-only application workflow; no SQLite ledger or replay fallback."""

    def __init__(
        self, risk_gate: RiskGate, *, order_store, approval_store,
        approval_verifier: ApprovalSignatureVerifier, kill_switch: ExecutionHaltCheck,
    ):
        from nexora.execution.postgres_approval import PostgresApprovalStore
        from nexora.execution.postgres_store import PostgresPaperOrderStore
        from nexora.operations.postgres import PostgresOperationsStore

        if not isinstance(order_store, PostgresPaperOrderStore):
            raise TypeError("PostgresPaperOrderStore is required")
        if not isinstance(approval_store, PostgresApprovalStore):
            raise TypeError("PostgresApprovalStore is required")
        if not isinstance(kill_switch, PostgresOperationsStore):
            raise TypeError("PostgresOperationsStore is required for the durable kill switch")
        if approval_verifier is None or not callable(getattr(approval_verifier, "verify", None)):
            raise TypeError("trusted approval signature verifier is required")
        databases = (order_store._database, approval_store._database, kill_switch._database)
        if any(database is not databases[0] for database in databases[1:]):
            raise ValueError("approval, order and kill-switch stores must share one PostgreSQL tenant database")
        self.risk_gate = risk_gate
        self.order_store = order_store
        self.approval_store = approval_store
        self.approval_verifier = approval_verifier
        self.kill_switch = kill_switch

    def submit(
        self, *, order_id: str, symbol: str, side: str, entry: float, stop: float,
        equity: float, state: RiskState, now_ts: int, tenant_id: str,
        initiator_subject: str, bearer_token: str, approval_evidence: ApprovalEvidence | None,
        portfolio_id, volatility_scalar: float = 1.0,
        unit_value_multiplier: float = 1.0, quote_to_account_fx: float = 1.0,
        quote_currency: str | None = None, account_currency: str | None = None,
        fx_conversion: FxConversionResult | None = None,
        fx_max_age_seconds: int = 30, fx_max_spread_bps: float = 25.0,
        mode: ExecutionMode = ExecutionMode.PAPER,
    ) -> PaperSubmission:
        from decimal import Decimal
        from uuid import UUID
        from nexora.execution.orders import OrderStatus

        validate_execution_mode(mode)
        if not isinstance(order_id, str) or not order_id.strip() or not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("order_id and symbol are required")
        try:
            stable_order_id = UUID(order_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("PostgreSQL paper order_id must be a UUID string") from exc
        if not isinstance(portfolio_id, UUID):
            raise TypeError("portfolio_id must be a UUID")
        if side not in ("long", "short"):
            raise ValueError("side must be long or short")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required")
        if not isinstance(initiator_subject, str) or not initiator_subject.strip():
            raise ValueError("initiator_subject is required")
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("authenticated bearer_token is required")

        if (quote_currency is None) != (account_currency is None):
            raise ValueError("quote_currency and account_currency must be supplied together")
        if quote_currency is not None:
            for name, value in (("quote_currency", quote_currency), ("account_currency", account_currency)):
                if not isinstance(value, str) or len(value) != 3 or not value.isalpha() or value.upper() != value:
                    raise ValueError(f"{name} must be a three-letter uppercase currency code")
            if isinstance(fx_max_age_seconds, bool) or not isinstance(fx_max_age_seconds, int) or fx_max_age_seconds < 1:
                raise ValueError("fx_max_age_seconds must be a positive integer")
            if (isinstance(fx_max_spread_bps, bool) or not isinstance(fx_max_spread_bps, (int, float))
                    or not math.isfinite(float(fx_max_spread_bps)) or fx_max_spread_bps < 0):
                raise ValueError("fx_max_spread_bps must be finite and non-negative")
            if quote_currency == account_currency:
                if fx_conversion is not None or quote_to_account_fx != 1.0:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "same-currency sizing must use identity FX rate 1.0", None)
            else:
                if not isinstance(fx_conversion, FxConversionResult):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "verified timestamped FX conversion required", None)
                if ((fx_conversion.from_currency, fx_conversion.to_currency) != (quote_currency, account_currency)
                        or fx_conversion.provider_id == "identity"
                        or fx_conversion.event_ts > now_ts or fx_conversion.received_ts > now_ts):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion source, pair or timestamp is invalid", None)
                if now_ts - fx_conversion.event_ts > fx_max_age_seconds:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion is stale", None)
                if fx_conversion.spread_bps > fx_max_spread_bps:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX conversion spread exceeds configured limit", None)
                try:
                    supplied_fx_rate = (
                        quote_to_account_fx
                        if isinstance(quote_to_account_fx, Decimal)
                        else Decimal(str(quote_to_account_fx))
                    )
                except (InvalidOperation, ValueError, TypeError):
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX rate does not match approved conversion evidence", None)
                if not supplied_fx_rate.is_finite() or supplied_fx_rate != fx_conversion.rate:
                    return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                           "FX rate does not match approved conversion evidence", None)
        elif fx_conversion is not None:
            raise ValueError("FX conversion evidence requires explicit quote and account currencies")

        if self.kill_switch.is_halted(
            tenant_id=tenant_id, bearer_token=bearer_token, now_ts=now_ts
        ):
            return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK,
                                   "durable tenant kill switch is active", None)

        decision = self.risk_gate.evaluate(
            symbol=symbol, side=side, entry=entry, stop=stop, equity=equity,
            state=state, volatility_scalar=volatility_scalar, now_ts=now_ts,
            unit_value_multiplier=unit_value_multiplier,
            # The current RiskGate contract is float-based; preserve Decimal
            # FX evidence in the approval digest and convert only at this boundary.
            quote_to_account_fx=float(
                fx_conversion.rate if quote_currency is not None and quote_currency != account_currency
                and fx_conversion is not None else quote_to_account_fx
            ),
        )
        if not decision.approved:
            return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK, decision.reason, None)
        if approval_evidence is None:
            return PaperSubmission(
                order_id, SubmissionStatus.PENDING_HUMAN_APPROVAL,
                "authenticated signed human approval required before paper order creation", None,
            )

        risk_decision_hash = paper_decision_digest(
            order_id=order_id, symbol=symbol, side=side, entry=entry, stop=stop,
            equity=equity, now_ts=now_ts, decision_units=decision.units,
            risk_amount=decision.risk_amount, risk_reason=decision.reason, state=state,
            unit_value_multiplier=unit_value_multiplier,
            quote_to_account_fx=quote_to_account_fx, fx_conversion=fx_conversion,
        )
        instrument_id = self.order_store.resolve_instrument_id(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts, symbol=symbol,
        )
        from nexora.execution.postgres_approval import paper_order_subject_digest
        decision_hash = paper_order_subject_digest(
            tenant_id=tenant_id, portfolio_id=portfolio_id, instrument_id=instrument_id,
            risk_decision_sha256=risk_decision_hash, action_scope="paper_order:create",
        )
        self.approval_store.issue(
            approval_evidence, bearer_token=bearer_token, tenant_id=tenant_id,
            initiator_subject=initiator_subject, decision_sha256=risk_decision_hash,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            action_scope="paper_order:create", now_ts=now_ts,
        )
        created_order_id = self.order_store.create_approved_order(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts,
            approval_id=UUID(approval_evidence.approval_id),
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key=str(stable_order_id), decision_hash=decision_hash,
            risk_decision_sha256=risk_decision_hash,
            side="buy" if side == "long" else "sell",
            quantity=Decimal(str(decision.units)),
            approval_evidence=approval_evidence, approval_verifier=self.approval_verifier,
        )
        order = Order(
            order_id=str(created_order_id), symbol=symbol,
            side="buy" if side == "long" else "sell",
            quantity=decision.units, created_ts=now_ts, status=OrderStatus.PENDING,
        )
        return PaperSubmission(str(created_order_id), SubmissionStatus.ACCEPTED_FOR_PAPER,
                               decision.reason, order)

    def record_fill(
        self, fill: Fill, accounting_fill: AccountingFill, *,
        bearer_token: str, tenant_id: str, now_ts: int,
        contract_multiplier: float, price_fx_to_base: float, fee_fx_to_base: float,
    ):
        from datetime import datetime, timezone
        from decimal import Decimal
        from uuid import UUID

        if not isinstance(fill, Fill) or not isinstance(accounting_fill, AccountingFill):
            raise TypeError("validated Fill and AccountingFill objects are required")
        if (fill.fill_id != accounting_fill.fill_id or fill.symbol != accounting_fill.symbol
                or fill.side != accounting_fill.side or fill.quantity != accounting_fill.quantity
                or fill.price != accounting_fill.price or fill.timestamp != accounting_fill.timestamp):
            raise ValueError("order fill and accounting fill evidence must match exactly")
        try:
            fill_id, order_id = UUID(fill.fill_id), UUID(fill.order_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("PostgreSQL fill and order IDs must be UUID strings") from exc
        executed_at = datetime.fromtimestamp(fill.timestamp, tz=timezone.utc)
        return self.order_store.record_paper_fill_and_accounting(
            bearer_token=bearer_token, tenant_id=tenant_id, now_ts=now_ts,
            fill_id=fill_id, order_id=order_id,
            execution_price=Decimal(str(fill.price)),
            executed_quantity=Decimal(str(fill.quantity)),
            fee_amount=Decimal(str(accounting_fill.fee)),
            fee_currency=accounting_fill.currency, executed_at=executed_at,
            contract_multiplier=Decimal(str(contract_multiplier)),
            price_fx_to_base=Decimal(str(price_fx_to_base)),
            fee_fx_to_base=Decimal(str(fee_fx_to_base)),
        )
