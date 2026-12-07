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


def test_confidential_external_ai_requires_all_strict_controls():
    assert evaluate_data_egress(context()).allowed
    for field in ("deidentified","no_retention_contract","deletion_verified",
                  "customer_approved","security_approved","nda_or_dpa"):
        assert not evaluate_data_egress(context(**{field:False})).allowed


def test_restricted_data_requires_explicit_customer_and_security_approval():
    assert not evaluate_data_egress(context(classification=DataClassification.RESTRICTED,
        deidentified=False,no_retention_contract=False,deletion_verified=False,
        security_approved=False)).allowed
    assert evaluate_data_egress(context(classification=DataClassification.RESTRICTED,
        deidentified=False,no_retention_contract=False,deletion_verified=False)).allowed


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
