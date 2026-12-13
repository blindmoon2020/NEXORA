from __future__ import annotations

import pytest

from nexora.ai.contracts import DataClassification as ModelClassification
from nexora.security.data_policy import DataClassification, DataEgressContext, ProcessingDestination
from nexora.security.egress import EgressAuditRecord, EgressDenied, EgressGateway


class ApprovedForTest:
    def verify(self, **kwargs):
        return True


class MemoryAudit:
    def __init__(self, fail=False):
        self.records = []
        self.fail = fail

    def append(self, record):
        if self.fail:
            raise OSError("audit unavailable")
        self.records.append(record)


def ctx(**changes):
    values = dict(classification=DataClassification.CONFIDENTIAL,
        destination=ProcessingDestination.EXTERNAL_AI, purpose="risk research",
        licensed_for_use=True, customer_approved=True, security_approved=True,
        nda_or_dpa=True, deidentified=True, no_retention_contract=True,
        deletion_verified=True)
    values.update(changes)
    return DataEgressContext(**values)


def test_egress_gateway_audits_before_authorizing_external_ai():
    sink = MemoryAudit()
    gate = EgressGateway(sink, approval_verifier=ApprovedForTest())
    result = gate.authorize_model_request(
        request_id="req-1", actor_id="analyst-1", tenant_id="tenant-a",
        provider_id="model-a", model_classification=ModelClassification.PUBLIC,
        context=ctx(classification=DataClassification.PUBLIC), now_ts=1000)
    assert result.allowed
    assert len(sink.records) == 1
    assert sink.records[0].allowed is True


def test_egress_gateway_denies_and_audits_missing_approval():
    sink = MemoryAudit()
    gate = EgressGateway(sink)
    with pytest.raises(EgressDenied):
        gate.authorize_model_request(
            request_id="req-2", actor_id="analyst-1", tenant_id="tenant-a",
            provider_id="model-a", model_classification=ModelClassification.CONFIDENTIAL,
            context=ctx(customer_approved=False), now_ts=1000)
    assert len(sink.records) == 1
    assert sink.records[0].allowed is False


def test_egress_gateway_fails_closed_when_audit_is_unavailable():
    gate = EgressGateway(MemoryAudit(fail=True), approval_verifier=ApprovedForTest())
    with pytest.raises(EgressDenied):
        gate.authorize_model_request(
            request_id="req-3", actor_id="analyst-1", tenant_id="tenant-a",
            provider_id="model-a", model_classification=ModelClassification.CONFIDENTIAL,
            context=ctx(), now_ts=1000)


def test_egress_gateway_rejects_classification_mismatch():
    gate = EgressGateway(MemoryAudit(), approval_verifier=ApprovedForTest())
    with pytest.raises(EgressDenied):
        gate.authorize_model_request(
            request_id="req-4", actor_id="analyst-1", tenant_id="tenant-a",
            provider_id="model-a", model_classification=ModelClassification.PUBLIC,
            context=ctx(), now_ts=1000)



def test_egress_gateway_denies_public_data_without_trusted_verifier_and_audits():
    sink = MemoryAudit()
    gate = EgressGateway(sink)
    with pytest.raises(EgressDenied, match="data policy"):
        gate.authorize_model_request(
            request_id="req-no-verifier", actor_id="analyst-1", tenant_id="tenant-a",
            provider_id="model-a", model_classification=ModelClassification.PUBLIC,
            context=ctx(classification=DataClassification.PUBLIC), now_ts=1000,
        )
    assert len(sink.records) == 1
    assert sink.records[0].allowed is False
    assert sink.records[0].reasons == ("trusted_external_approval_verifier_missing",)


def test_egress_gateway_denies_unverified_vendor_approval_even_if_caller_flags_are_true():
    class DeniedApproval:
        def verify(self, **kwargs):
            return False

    sink = MemoryAudit()
    gate = EgressGateway(sink, approval_verifier=DeniedApproval())
    with pytest.raises(EgressDenied):
        gate.authorize_model_request(
            request_id="req-unverified", actor_id="analyst-1", tenant_id="tenant-a",
            provider_id="model-a", model_classification=ModelClassification.PUBLIC,
            context=ctx(classification=DataClassification.PUBLIC), now_ts=1000,
        )
    assert len(sink.records) == 1
    assert sink.records[0].allowed is False
    assert sink.records[0].reasons == ("trusted_external_approval_not_verified",)
