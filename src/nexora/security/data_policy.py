"""Data classification and controlled external-processing decisions."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum


class DataClassification(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    RESTRICTED = "restricted"
    CONFIDENTIAL = "confidential"


class ProcessingDestination(str, Enum):
    INTERNAL = "internal"
    EXTERNAL_VENDOR = "external_vendor"
    EXTERNAL_AI = "external_ai"


@dataclass(frozen=True, slots=True)
class DataEgressContext:
    classification: DataClassification
    destination: ProcessingDestination
    purpose: str
    licensed_for_use: bool
    need_to_know: bool = False
    customer_approved: bool = False
    security_approved: bool = False
    nda_or_dpa: bool = False
    deidentified: bool = False
    no_retention_contract: bool = False
    deletion_verified: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.classification, DataClassification):
            raise TypeError("classification must be DataClassification")
        if not isinstance(self.destination, ProcessingDestination):
            raise TypeError("destination must be ProcessingDestination")
        if not isinstance(self.purpose, str) or not self.purpose.strip():
            raise ValueError("processing purpose is required")
        for name in (
            "licensed_for_use", "need_to_know", "customer_approved",
            "security_approved", "nda_or_dpa", "deidentified",
            "no_retention_contract", "deletion_verified",
        ):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be a strict boolean")


@dataclass(frozen=True, slots=True)
class DataEgressDecision:
    allowed: bool
    reasons: tuple[str, ...]


def evaluate_data_egress(context: DataEgressContext) -> DataEgressDecision:
    if not isinstance(context, DataEgressContext):
        raise TypeError("context must be DataEgressContext")
    if not context.licensed_for_use:
        return DataEgressDecision(False, ("data_license_or_usage_right_missing",))
    if context.destination == ProcessingDestination.INTERNAL:
        if not context.need_to_know:
            return DataEgressDecision(False, ("need_to_know_required",))
        return DataEgressDecision(True, ("internal_access_authorized_by_need_to_know",))
    if context.classification == DataClassification.PUBLIC:
        return DataEgressDecision(True, ("public_data_external_use_is_license_permitted",))
    common = (context.customer_approved, context.security_approved, context.nda_or_dpa)
    if not all(common):
        return DataEgressDecision(False, ("customer_security_approval_and_nda_or_dpa_required",))
    if context.classification == DataClassification.INTERNAL:
        return DataEgressDecision(True, ("internal_data_external_use_approved",))
    if context.classification == DataClassification.RESTRICTED:
        return DataEgressDecision(True, ("restricted_data_explicitly_approved",))
    if context.classification == DataClassification.CONFIDENTIAL:
        controls = (context.deidentified, context.no_retention_contract, context.deletion_verified)
        if not all(controls):
            return DataEgressDecision(False, ("confidential_data_requires_deidentification_no_retention_and_verified_deletion",))
        return DataEgressDecision(True, ("confidential_data_deidentified_and_strictly_controlled",))
    return DataEgressDecision(False, ("unknown_classification_or_destination",))


@dataclass(frozen=True, slots=True)
class AccessAuditEvent:
    event_id: str
    actor_id: str
    tenant_id: str
    resource_id: str
    purpose: str
    action: str
    outcome: str
    occurred_at: int

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (
            self.event_id, self.actor_id, self.tenant_id, self.resource_id,
            self.purpose, self.action, self.outcome
        )):
            raise ValueError("all audit identity and action fields are required")
        if isinstance(self.occurred_at, bool) or not isinstance(self.occurred_at, int) or self.occurred_at < 0:
            raise ValueError("occurred_at must be a non-negative integer")
