from __future__ import annotations
import pytest
from nexora.execution.sqlite_ledger import SQLitePaperLedger
from nexora.execution.workflow import PaperExecutionWorkflow, SubmissionStatus
from nexora.execution.policy import ExecutionMode
from nexora.risk import RiskGate, RiskLimits
from nexora.risk.models import RiskState


def state(**kw):
    values=dict(day_start_equity=100_000,peak_equity=100_000,realized_pnl_today=0,
                unrealized_pnl=0,daily_trades=0,open_positions=0,kill_switch_reason=None)
    values.update(kw); return RiskState(**values)


def workflow(tmp_path):
    return PaperExecutionWorkflow(RiskGate(RiskLimits()),SQLitePaperLedger(tmp_path/"paper.db"))


def submit(wf, **kw):
    values=dict(order_id="ord-1",symbol="EURUSD",side="long",entry=100,stop=95,
                equity=100_000,state=state(),now_ts=100,human_approved=True)
    values.update(kw); return wf.submit(**values)


def test_paper_order_requires_risk_gate_and_human_approval(tmp_path):
    wf=workflow(tmp_path)
    pending=submit(wf,human_approved=False)
    assert pending.status==SubmissionStatus.PENDING_HUMAN_APPROVAL
    assert wf.ledger.get_order("ord-1") is None
    accepted=submit(wf,human_approved=True)
    assert accepted.status==SubmissionStatus.ACCEPTED_FOR_PAPER
    assert accepted.order is not None
    assert accepted.order.side=="buy"
    assert wf.ledger.get_order("ord-1")==accepted.order


def test_risk_rejection_prevents_order_creation_even_with_human_approval(tmp_path):
    wf=workflow(tmp_path)
    result=submit(wf,state=state(kill_switch_reason="incident"))
    assert result.status==SubmissionStatus.REJECTED_BY_RISK
    assert wf.ledger.get_order("ord-1") is None


def test_wrong_side_stop_is_rejected_by_risk_gate(tmp_path):
    wf=workflow(tmp_path)
    result=submit(wf,side="long",entry=100,stop=101)
    assert result.status==SubmissionStatus.REJECTED_BY_RISK


def test_live_execution_is_rejected_by_workflow(tmp_path):
    wf=workflow(tmp_path)
    with pytest.raises(PermissionError):
        submit(wf,mode=ExecutionMode.LIVE)
