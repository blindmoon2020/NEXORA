"""Risk-gated, cryptographically approved paper order workflow; no broker connectivity."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json

from nexora.risk import RiskGate
from nexora.risk.models import RiskState
from nexora.security.approval import (
    ApprovalEvidence, ApprovalReplayStore, ApprovalSignatureVerifier,
    authorize_sensitive_action,
)
from .orders import Order
from .sqlite_ledger import SQLitePaperLedger
from .policy import ExecutionMode, validate_execution_mode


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
) -> str:
    """Canonical hash binding approval to the complete risk/order snapshot."""
    payload = {
        "order_id": order_id, "symbol": symbol, "side": side,
        "entry": entry, "stop": stop, "equity": equity, "now_ts": now_ts,
        "decision_units": decision_units, "risk_amount": risk_amount,
        "risk_reason": risk_reason,
        "risk_state": {
            "day_start_equity": state.day_start_equity,
            "peak_equity": state.peak_equity,
            "realized_pnl_today": state.realized_pnl_today,
            "unrealized_pnl": state.unrealized_pnl,
            "daily_trades": state.daily_trades,
            "open_positions": state.open_positions,
            "kill_switch_reason": state.kill_switch_reason,
        },
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PaperExecutionWorkflow:
    def __init__(
        self, risk_gate: RiskGate, ledger: SQLitePaperLedger, *,
        approval_verifier: ApprovalSignatureVerifier,
        approval_replay_store: ApprovalReplayStore,
    ):
        if approval_verifier is None or approval_replay_store is None:
            raise TypeError("trusted approval verifier and replay store are mandatory")
        self.risk_gate = risk_gate
        self.ledger = ledger
        self.approval_verifier = approval_verifier
        self.approval_replay_store = approval_replay_store

    def submit(
        self, *, order_id: str, symbol: str, side: str, entry: float, stop: float,
        equity: float, state: RiskState, now_ts: int, tenant_id: str,
        initiator_subject: str, approval_evidence: ApprovalEvidence | None,
        volatility_scalar: float = 1.0,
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

        decision = self.risk_gate.evaluate(
            symbol=symbol, side=side, entry=entry, stop=stop, equity=equity,
            state=state, volatility_scalar=volatility_scalar,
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
