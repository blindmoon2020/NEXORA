from __future__ import annotations
import pytest
from nexora.security.data_policy import (
    DataClassification, ProcessingDestination, DataEgressContext,
    evaluate_data_egress, AccessAuditEvent,
)


def context(**changes):
    values=dict(classification=DataClassification.CONFIDENTIAL,
        destination=ProcessingDestination.EXTERNAL_AI,purpose="portfolio research",
        licensed_for_use=True,customer_approved=True,security_approved=True,
        nda_or_dpa=True,deidentified=True,no_retention_contract=True,deletion_verified=True)
    values.update(changes)
    return DataEgressContext(**values)


@pytest.mark.parametrize("classification", [
    DataClassification.INTERNAL,
    DataClassification.CONFIDENTIAL,
    DataClassification.RESTRICTED,
])
@pytest.mark.parametrize("destination", [
    ProcessingDestination.EXTERNAL_VENDOR,
    ProcessingDestination.EXTERNAL_AI,
])
def test_non_public_external_processing_is_denied_even_when_caller_flags_are_true(
    classification, destination
):
    decision = evaluate_data_egress(context(
        classification=classification,
        destination=destination,
        customer_approved=True,
        security_approved=True,
        nda_or_dpa=True,
        deidentified=True,
        no_retention_contract=True,
        deletion_verified=True,
    ))
    assert decision.allowed is False
    assert decision.reasons == (
        "non_public_external_processing_requires_trusted_approval_provenance",
    )


def test_public_external_processing_remains_license_bounded():
    public = DataEgressContext(
        DataClassification.PUBLIC,
        ProcessingDestination.EXTERNAL_AI,
        "public market research",
        True,
    )
    assert evaluate_data_egress(public).allowed
    unlicensed = DataEgressContext(
        DataClassification.PUBLIC,
        ProcessingDestination.EXTERNAL_AI,
        "public market research",
        False,
    )
    assert not evaluate_data_egress(unlicensed).allowed


def test_internal_data_is_need_to_know_and_public_data_is_license_bounded():
    internal=DataEgressContext(DataClassification.INTERNAL,ProcessingDestination.INTERNAL,
        "customer service",True,need_to_know=False)
    assert not evaluate_data_egress(internal).allowed
    public=DataEgressContext(DataClassification.PUBLIC,ProcessingDestination.EXTERNAL_VENDOR,
        "market research",True)
    assert evaluate_data_egress(public).allowed
    assert not evaluate_data_egress(DataEgressContext(DataClassification.PUBLIC,
        ProcessingDestination.EXTERNAL_VENDOR,"research",False)).allowed


def test_audit_event_requires_actor_tenant_purpose_and_timestamp():
    event=AccessAuditEvent("e1","u1","t1","portfolio-1","review","read","allowed",123)
    assert event.occurred_at==123
    with pytest.raises(ValueError):
        AccessAuditEvent("e1","","t1","p","review","read","allowed",123)


@pytest.mark.parametrize("field", [
    "licensed_for_use", "need_to_know", "customer_approved",
    "security_approved", "nda_or_dpa", "deidentified",
    "no_retention_contract", "deletion_verified",
])
@pytest.mark.parametrize("value", ["false", 1, None])
def test_egress_policy_rejects_non_boolean_control_values(field, value):
    with pytest.raises(TypeError):
        context(**{field: value})


def test_egress_policy_rejects_untyped_classification_and_destination():
    with pytest.raises(TypeError):
        context(classification="public")
    with pytest.raises(TypeError):
        context(destination="external_ai")


def test_evaluate_egress_rejects_arbitrary_context():
    with pytest.raises(TypeError):
        evaluate_data_egress(object())
