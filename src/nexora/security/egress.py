"""Mandatory, auditable data-egress authorization contracts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .data_policy import (
    DataClassification, DataEgressContext, DataEgressDecision,
    ProcessingDestination, evaluate_data_egress,
)


class EgressDenied(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class EgressAuditRecord:
    request_id: str
    tenant_id: str
    actor_id: str
    provider_id: str
    classification: str
    destination: str
    allowed: bool
    reasons: tuple[str, ...]
    occurred_at: int


class EgressAuditSink(Protocol):
    def append(self, record: EgressAuditRecord) -> None:
        """Durably append an immutable allow/deny event before outbound transport."""


class EgressGateway:
    """Fail-closed gate to be invoked immediately before every external transmission."""

    _MODEL_CLASSIFICATION = {
        0: DataClassification.PUBLIC,
        1: DataClassification.INTERNAL,
        2: DataClassification.CONFIDENTIAL,
        3: DataClassification.RESTRICTED,
    }

    def __init__(self, audit_sink: EgressAuditSink) -> None:
        self._audit_sink = audit_sink

    def authorize_model_request(
        self,
        *,
        request_id: str,
        actor_id: str,
        tenant_id: str,
        provider_id: str,
        model_classification: object,
        context: DataEgressContext,
        now_ts: int,
    ) -> DataEgressDecision:
        for name, value in (("request_id", request_id), ("actor_id", actor_id),
                            ("tenant_id", tenant_id), ("provider_id", provider_id)):
            if not isinstance(value, str) or not value.strip():
                raise EgressDenied(f"{name} is required")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        numeric_class = getattr(model_classification, "value", None)
        expected = self._MODEL_CLASSIFICATION.get(numeric_class)
        if expected is None or not isinstance(context, DataEgressContext):
            raise EgressDenied("unknown model classification or missing egress context")
        if context.classification is not expected or context.destination is not ProcessingDestination.EXTERNAL_AI:
            raise EgressDenied("request classification or destination does not match approved context")
        decision = evaluate_data_egress(context)
        record = EgressAuditRecord(
            request_id=request_id, tenant_id=tenant_id, actor_id=actor_id,
            provider_id=provider_id, classification=context.classification.value,
            destination=context.destination.value, allowed=decision.allowed,
            reasons=decision.reasons, occurred_at=now_ts,
        )
        try:
            self._audit_sink.append(record)
        except Exception as exc:
            raise EgressDenied("durable egress audit unavailable; transmission denied") from exc
        if not decision.allowed:
            raise EgressDenied("external processing denied by data policy")
        return decision
