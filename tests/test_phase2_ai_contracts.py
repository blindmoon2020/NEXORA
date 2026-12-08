from __future__ import annotations

import pytest

from nexora.ai.contracts import DataClassification, ModelRequest, ModelResponse
from nexora.ai.orchestrator import (
    ModelPolicy, ModelRegistry, MultiModelOrchestrator,
)
from nexora.security.data_policy import (\n    DataClassification as EgressClassification,\n    DataEgressContext, ProcessingDestination,\n)
from nexora.security.egress import EgressGateway


class AuditSink:
    def __init__(self):
        self.records = []

    def append(self, record):
        self.records.append(record)


class Adapter:
    provider_id = "provider-a"

    def __init__(self, response=None):
        self.response = response
        self.calls = 0

    def generate(self, request):
        self.calls += 1
        return self.response or ModelResponse("provider-a", "model-a", "advisory", 100)


def public_context():
    return DataEgressContext(
        classification=__import__(
            "nexora.security.data_policy", fromlist=["DataClassification"]
        ).DataClassification.PUBLIC,
        destination=ProcessingDestination.EXTERNAL_AI,
        purpose="synthetic security test",
        licensed_for_use=True,
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"task": None},
        {"task": " "},
        {"content": None},
        {"content": " "},
        {"classification": "public"},
        {"correlation_id": None},
        {"correlation_id": " padded "},
        {"correlation_id": "x" * 257},
    ],
)
def test_model_request_rejects_invalid_contract_values(kwargs):
    values = dict(task="analysis", content="synthetic input")
    values.update(kwargs)
    with pytest.raises((TypeError, ValueError)):
        ModelRequest(**values)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"provider_id": None},
        {"provider_id": " provider-a "},
        {"model_id": ""},
        {"content": None},
        {"received_ts": True},
        {"received_ts": -1},
    ],
)
def test_model_response_rejects_invalid_contract_values(kwargs):
    values = dict(
        provider_id="provider-a", model_id="model-a",
        content="advisory", received_ts=100,
    )
    values.update(kwargs)
    with pytest.raises((TypeError, ValueError)):
        ModelResponse(**values)


@pytest.mark.parametrize(
    "provider_ids",
    [
        (),
        [],
        ("provider-a", "provider-a"),
        (" provider-a",),
        (None,),
    ],
)
def test_model_policy_rejects_malformed_provider_allowlists(provider_ids):
    with pytest.raises((TypeError, ValueError)):
        ModelPolicy(provider_ids)


def test_registry_rejects_non_normalized_provider_identity():
    class BadAdapter:
        provider_id = " provider-a "

        def generate(self, request):
            raise AssertionError("must never be called")

    with pytest.raises(ValueError, match="normalized"):
        ModelRegistry([BadAdapter()])


def test_orchestrator_rejects_future_model_response_without_promoting_it():
    adapter = Adapter(ModelResponse("provider-a", "model-a", "advisory", 101))
    sink = AuditSink()
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([adapter]),
        ModelPolicy(("provider-a",)),
        EgressGateway(sink),
    )

    result = orchestrator.review(
        ModelRequest("analysis", "synthetic input", correlation_id="phase2-future-ts"),
        egress_context=public_context(),
        actor_id="synthetic-actor",
        tenant_id="synthetic-tenant",
        now_ts=100,
    )

    assert adapter.calls == 1
    assert result.successful_responses == ()
    assert result.attempts[0].error_type == "ValueError"
    assert len(sink.records) == 1
    assert sink.records[0].allowed is True


def test_orchestrator_rejects_invalid_runtime_timestamp_before_egress():
    adapter = Adapter()
    sink = AuditSink()
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([adapter]),
        ModelPolicy(("provider-a",)),
        EgressGateway(sink),
    )

    with pytest.raises(ValueError, match="now_ts"):
        orchestrator.review(
            ModelRequest("analysis", "synthetic input", correlation_id="phase2-invalid-clock"),
            egress_context=public_context(),
            actor_id="synthetic-actor",
            tenant_id="synthetic-tenant",
            now_ts=True,
        )

    assert adapter.calls == 0
    assert sink.records == []
