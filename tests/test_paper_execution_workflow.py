from __future__ import annotations

import pytest

from nexora.execution.sqlite_ledger import SQLitePaperLedger
from nexora.data.fx import FxConversionResult
from nexora.execution.workflow import (
    PaperExecutionWorkflow, SubmissionStatus, paper_decision_digest,
)
from nexora.execution.policy import ExecutionMode
from nexora.risk import RiskGate, RiskLimits
from nexora.risk.models import RiskState
from nexora.security.approval import ApprovalDenied, ApprovalEvidence


class FakeSignatureVerifier:
    def verify(self, evidence):
        return True


class FakeKillSwitch:
    def __init__(self, *, halted=False, error=None):
        self.halted = halted
        self.error = error

    def is_halted(self, *, tenant_id, bearer_token, now_ts):
        assert tenant_id == "tenant-a"
        assert bearer_token == "trusted-bearer"
        if self.error:
            raise self.error
        return self.halted


class FakeReplayStore:
    def __init__(self):
        self.used = set()

    def consume_once(self, *, tenant_id, nonce, expires_at, now_ts):
        key = (tenant_id, nonce)
        if key in self.used:
            return False
        self.used.add(key)
        return True


def state(**kw):
    values=dict(day_start_equity=100_000,peak_equity=100_000,realized_pnl_today=0,
                unrealized_pnl=0,daily_trades=0,open_positions=0,kill_switch_reason=None,
                as_of_ts=100)
    values.update(kw); return RiskState(**values)


def workflow(tmp_path):
    return PaperExecutionWorkflow(
        RiskGate(RiskLimits()), SQLitePaperLedger(tmp_path/"paper.db"),
        approval_verifier=FakeSignatureVerifier(),
        approval_replay_store=FakeReplayStore(),
        kill_switch=FakeKillSwitch(),
        legacy_mode=True,
    )


def approval_for(values, *, nonce="nonce-1", **changes):
    defaults = dict(
        approval_id="approval-1", tenant_id="tenant-a",
        approver_subject="independent-risk-officer", initiator_subject="portfolio-manager",
        decision_sha256=paper_decision_digest(
            order_id=values["order_id"], symbol=values["symbol"], side=values["side"],
            entry=values["entry"], stop=values["stop"], equity=values["equity"],
            now_ts=values["now_ts"], decision_units=values["decision_units"],
            risk_amount=values["risk_amount"], risk_reason=values["risk_reason"],
            state=values["state"],
            fx_conversion=values.get("fx_conversion"),
        ),
        action_scope="paper_order:create", reason="approved after independent risk review",
        issued_at=values["now_ts"]-10, expires_at=values["now_ts"]+100,
        mfa_authenticated_at=values["now_ts"]-5, nonce=nonce, signature=b"test-signature",
    )
    defaults.update(changes)
    return ApprovalEvidence(**defaults)


def submit(wf, **kw):
    values=dict(order_id="ord-1",symbol="EURUSD",side="long",entry=100,stop=95,
                equity=100_000,state=state(),now_ts=100,tenant_id="tenant-a",
                initiator_subject="portfolio-manager",bearer_token="trusted-bearer",approval_evidence=None)
    values.update(kw)
    if values["approval_evidence"] == "valid":
        decision=wf.risk_gate.evaluate(
            symbol=values["symbol"], side=values["side"], entry=values["entry"],
            stop=values["stop"], equity=values["equity"], state=values["state"],
        )
        values["approval_evidence"]=approval_for({
            **values, "decision_units":decision.units, "risk_amount":decision.risk_amount,
            "risk_reason":decision.reason,
        })
    return wf.submit(**values)


def test_paper_order_requires_risk_gate_and_signed_human_approval(tmp_path):
    wf=workflow(tmp_path)
    pending=submit(wf)
    assert pending.status==SubmissionStatus.PENDING_HUMAN_APPROVAL
    assert wf.ledger.get_order("ord-1") is None
    accepted=submit(wf,approval_evidence="valid")
    assert accepted.status==SubmissionStatus.ACCEPTED_FOR_PAPER
    assert accepted.order is not None
    assert accepted.order.side=="buy"
    assert wf.ledger.get_order("ord-1")==accepted.order


def test_risk_rejection_prevents_order_creation_even_with_approval(tmp_path):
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


def test_approval_is_bound_to_exact_order_decision(tmp_path):
    wf=workflow(tmp_path)
    values=dict(order_id="ord-1",symbol="EURUSD",side="long",entry=100,stop=95,
                equity=100_000,state=state(),now_ts=100,tenant_id="tenant-a",
                initiator_subject="portfolio-manager")
    decision=wf.risk_gate.evaluate(symbol="EURUSD",side="long",entry=100,stop=95,
                                   equity=100_000,state=state())
    evidence=approval_for({**values,"decision_units":decision.units,
                           "risk_amount":decision.risk_amount,"risk_reason":decision.reason})
    with pytest.raises(ApprovalDenied):
        submit(wf,entry=101,approval_evidence=evidence)


def test_approval_replay_is_rejected(tmp_path):
    wf=workflow(tmp_path)
    values=dict(order_id="ord-1",symbol="EURUSD",side="long",entry=100,stop=95,
                equity=100_000,state=state(),now_ts=100,tenant_id="tenant-a",
                initiator_subject="portfolio-manager")
    decision=wf.risk_gate.evaluate(symbol="EURUSD",side="long",entry=100,stop=95,
                                   equity=100_000,state=state())
    evidence=approval_for({**values,"decision_units":decision.units,
                           "risk_amount":decision.risk_amount,"risk_reason":decision.reason})
    first=submit(wf,approval_evidence=evidence)
    assert first.status==SubmissionStatus.ACCEPTED_FOR_PAPER
    with pytest.raises(ApprovalDenied):
        submit(wf,approval_evidence=evidence)


def test_durable_kill_switch_rejects_order_before_risk_or_approval(tmp_path):
    kill_switch = FakeKillSwitch(halted=True)
    wf = PaperExecutionWorkflow(
        RiskGate(RiskLimits()), SQLitePaperLedger(tmp_path/"halted.db"),
        approval_verifier=FakeSignatureVerifier(),
        approval_replay_store=FakeReplayStore(),
        kill_switch=kill_switch,
        legacy_mode=True,
    )
    result = submit(wf, approval_evidence="valid")
    assert result.status == SubmissionStatus.REJECTED_BY_RISK
    assert "kill switch" in result.risk_reason
    assert wf.ledger.get_order("ord-1") is None


def test_kill_switch_storage_failure_fails_closed(tmp_path):
    kill_switch = FakeKillSwitch(error=OSError("control store unavailable"))
    wf = PaperExecutionWorkflow(
        RiskGate(RiskLimits()), SQLitePaperLedger(tmp_path/"control-failure.db"),
        approval_verifier=FakeSignatureVerifier(),
        approval_replay_store=FakeReplayStore(),
        kill_switch=kill_switch,
        legacy_mode=True,
    )
    with pytest.raises(OSError):
        submit(wf, approval_evidence="valid")
    assert wf.ledger.get_order("ord-1") is None



def test_paper_workflow_rejects_stale_or_missing_risk_state_before_approval(tmp_path):
    wf = workflow(tmp_path)
    stale = submit(wf, state=state(as_of_ts=1), approval_evidence="valid")
    assert stale.status == SubmissionStatus.REJECTED_BY_RISK
    assert "stale" in stale.risk_reason
    assert wf.ledger.get_order("ord-1") is None

    missing = submit(wf, state=RiskState(100_000, 100_000), approval_evidence="valid")
    assert missing.status == SubmissionStatus.REJECTED_BY_RISK
    assert "timestamp missing" in missing.risk_reason
    assert wf.ledger.get_order("ord-1") is None



def test_human_approval_is_bound_to_contract_multiplier_and_fx_snapshot(tmp_path):
    wf = workflow(tmp_path)
    values = dict(
        order_id="ord-fx", symbol="SYNTH", side="long", entry=100, stop=99,
        equity=100_000, state=state(), now_ts=100, tenant_id="tenant-a",
        initiator_subject="portfolio-manager",
    )
    decision = wf.risk_gate.evaluate(
        symbol="SYNTH", side="long", entry=100, stop=99,
        equity=100_000, state=state(), now_ts=100,
    )
    evidence = approval_for({
        **values, "decision_units": decision.units,
        "risk_amount": decision.risk_amount, "risk_reason": decision.reason,
    })
    with pytest.raises(ApprovalDenied):
        submit(
            wf, order_id="ord-fx", symbol="SYNTH", unit_value_multiplier=10.0,
            quote_to_account_fx=1.25, approval_evidence=evidence,
        )
    assert wf.ledger.get_order("ord-fx") is None


def test_paper_workflow_uses_account_currency_contract_and_fx_for_position_size(tmp_path):
    wf = workflow(tmp_path)
    result = submit(
        wf, order_id="ord-multiplier", symbol="SYNTH",
        unit_value_multiplier=10.0, quote_to_account_fx=1.25,
        approval_evidence=None,
    )
    assert result.status == SubmissionStatus.PENDING_HUMAN_APPROVAL
    decision = wf.risk_gate.evaluate(
        symbol="SYNTH", side="long", entry=100, stop=95, equity=100_000,
        state=state(), now_ts=100, unit_value_multiplier=10.0,
        quote_to_account_fx=1.25,
    )
    assert decision.approved
    assert decision.units == pytest.approx(8.0)



def test_cross_currency_paper_sizing_requires_fresh_fx_evidence(tmp_path):
    wf = workflow(tmp_path)
    missing = submit(
        wf, order_id="ord-no-fx", quote_currency="EUR", account_currency="USD",
        quote_to_account_fx=1.08,
    )
    assert missing.status == SubmissionStatus.REJECTED_BY_RISK
    assert "FX conversion required" in missing.risk_reason
    assert wf.ledger.get_order("ord-no-fx") is None

    fx = FxConversionResult(
        "EUR", "USD", 100.0, 108.1, 1.081, "licensed-provider",
        95, 98, 4.0, (),
    )
    pending = submit(
        wf, order_id="ord-fx-pending", quote_currency="EUR", account_currency="USD",
        quote_to_account_fx=fx.rate, fx_conversion=fx,
    )
    assert pending.status == SubmissionStatus.PENDING_HUMAN_APPROVAL

    stale = FxConversionResult(
        "EUR", "USD", 100.0, 108.1, 1.081, "licensed-provider",
        1, 98, 4.0, (),
    )
    rejected = submit(
        wf, order_id="ord-fx-stale", quote_currency="EUR", account_currency="USD",
        quote_to_account_fx=stale.rate, fx_conversion=stale,
    )
    assert rejected.status == SubmissionStatus.REJECTED_BY_RISK
    assert "stale" in rejected.risk_reason


def test_human_approval_binds_fx_provider_and_timestamp_provenance(tmp_path):
    wf = workflow(tmp_path)
    values = dict(
        order_id="ord-fx-provenance", symbol="EURUSD", side="long",
        entry=100, stop=95, equity=100_000, state=state(), now_ts=100,
        tenant_id="tenant-a", initiator_subject="portfolio-manager",
        quote_currency="EUR", account_currency="USD", quote_to_account_fx=1.081,
        fx_conversion=FxConversionResult(
            "EUR", "USD", 100.0, 108.1, 1.081, "provider-A", 95, 98, 4.0, ()
        ),
    )
    decision = wf.risk_gate.evaluate(
        symbol="EURUSD", side="long", entry=100, stop=95, equity=100_000,
        state=state(), now_ts=100, quote_to_account_fx=1.081,
    )
    evidence = approval_for({
        **values, "decision_units": decision.units,
        "risk_amount": decision.risk_amount, "risk_reason": decision.reason,
    })
    altered_fx = FxConversionResult(
        "EUR", "USD", 100.0, 108.1, 1.081, "provider-B", 95, 98, 4.0, ()
    )
    with pytest.raises(ApprovalDenied):
        submit(
            wf, order_id="ord-fx-provenance", quote_currency="EUR",
            account_currency="USD", quote_to_account_fx=1.081,
            fx_conversion=altered_fx, approval_evidence=evidence,
        )
    assert wf.ledger.get_order("ord-fx-provenance") is None


def test_legacy_sqlite_workflow_is_disabled_without_explicit_opt_in(tmp_path):
    with pytest.raises(RuntimeError, match="SQLite paper execution is legacy-only"):
        PaperExecutionWorkflow(
            RiskGate(RiskLimits()), SQLitePaperLedger(tmp_path / "blocked.db"),
            approval_verifier=FakeSignatureVerifier(),
            approval_replay_store=FakeReplayStore(),
            kill_switch=FakeKillSwitch(),
        )
