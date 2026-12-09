"""Risk-gated, cryptographically approved paper order workflow; no broker connectivity."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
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
        "quote_to_account_fx": quote_to_account_fx,
        "fx_conversion": None if fx_conversion is None else {
            "from_currency": fx_conversion.from_currency,
            "to_currency": fx_conversion.to_currency,
            "rate": fx_conversion.rate,
            "provider_id": fx_conversion.provider_id,
            "event_ts": fx_conversion.event_ts,
            "received_ts": fx_conversion.received_ts,
            "spread_bps": fx_conversion.spread_bps,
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
    def __init__(
        self, risk_gate: RiskGate, ledger: SQLitePaperLedger, *,
        approval_verifier: ApprovalSignatureVerifier,
        approval_replay_store: ApprovalReplayStore,
        kill_switch: ExecutionHaltCheck,
    ):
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
                if not math.isclose(float(quote_to_account_fx), float(fx_conversion.rate), rel_tol=1e-12, abs_tol=1e-12):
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
            quote_to_account_fx=quote_to_account_fx,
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
