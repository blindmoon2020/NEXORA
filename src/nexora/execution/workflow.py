"""Risk-gated, human-approved paper order workflow; no broker connectivity."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

from nexora.risk import RiskGate
from nexora.risk.models import RiskState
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


class PaperExecutionWorkflow:
    def __init__(self, risk_gate: RiskGate, ledger: SQLitePaperLedger):
        self.risk_gate = risk_gate
        self.ledger = ledger

    def submit(self, *, order_id: str, symbol: str, side: str, entry: float, stop: float,
               equity: float, state: RiskState, now_ts: int,
               human_approved: bool, volatility_scalar: float = 1.0,
               mode: ExecutionMode = ExecutionMode.PAPER) -> PaperSubmission:
        validate_execution_mode(mode)
        if not isinstance(order_id, str) or not order_id.strip() or not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("order_id and symbol are required")
        if side not in ("long", "short"):
            raise ValueError("side must be long or short")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(human_approved, bool):
            raise TypeError("human_approved must be boolean")
        decision = self.risk_gate.evaluate(symbol=symbol, side=side, entry=entry, stop=stop,
            equity=equity, state=state, volatility_scalar=volatility_scalar)
        if not decision.approved:
            return PaperSubmission(order_id, SubmissionStatus.REJECTED_BY_RISK, decision.reason, None)
        if not human_approved:
            return PaperSubmission(order_id, SubmissionStatus.PENDING_HUMAN_APPROVAL,
                                   "explicit human approval required before paper order creation", None)
        order = Order(order_id=order_id, symbol=symbol, side="buy" if side == "long" else "sell",
                      quantity=decision.units, created_ts=now_ts)
        self.ledger.create_order(order)
        return PaperSubmission(order_id, SubmissionStatus.ACCEPTED_FOR_PAPER, decision.reason, order)
