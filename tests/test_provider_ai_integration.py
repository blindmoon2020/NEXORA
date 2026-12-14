from __future__ import annotations

import pytest

from nexora.data.providers import (
    MarketQuote, MarketDataRouter, ProviderRegistry, ProviderUnavailableError,
)
from nexora.ai import (
    DataClassification, ModelPolicy, ModelPolicyError, ModelRegistry,
    ModelRequest, ModelResponse, MultiModelOrchestrator,
)
from nexora.security.data_policy import DataClassification as EgressClassification
from nexora.security.data_policy import DataEgressContext, ProcessingDestination
from nexora.security.egress import EgressGateway, EgressDenied


class AuditSink:
    def __init__(self, fail=False):
        self.records = []
        self.fail = fail

    def append(self, record):
        if self.fail:
            raise RuntimeError("audit unavailable")
        self.records.append(record)


class ApprovedForTest:
    def verify(self, **kwargs):
        return True


def gateway(sink=None):
    return EgressGateway(sink or AuditSink(), approval_verifier=ApprovedForTest())


def public_context():
    return DataEgressContext(
        classification=EgressClassification.PUBLIC,
        destination=ProcessingDestination.EXTERNAL_AI,
        purpose="public market research",
        licensed_for_use=True,
    )


def call(orchestrator, request, **kwargs):
    if not request.correlation_id:
        request = ModelRequest(
            request.task, request.content, request.classification,
            correlation_id="test-" + request.task,
        )
    return orchestrator.review(
        request, egress_context=public_context(), actor_id="test-actor",
        tenant_id="test-tenant", now_ts=100, **kwargs
    )


class QuoteProvider:
    def __init__(self, provider_id, quote=None, error=None):
        self.provider_id, self.quote, self.error = provider_id, quote, error

    def fetch_quote(self, instrument, *, received_ts):
        if self.error:
            raise self.error
        return self.quote


def quote(provider="primary", event_ts=995, instrument="EURUSD"):
    return MarketQuote(instrument, provider, event_ts, 1000, "USD", last=1.08, bid=1.079, ask=1.081)


def test_quote_validates_spread_finite_values_and_ascii_currency():
    with pytest.raises(ValueError):
        MarketQuote("EURUSD", "p", 1, 1, "USD", bid=2, ask=1)
    with pytest.raises(ValueError):
        MarketQuote("EURUSD", "p", 1, 1, "USD", last=float("nan"))
    with pytest.raises(ValueError, match="ASCII"):
        MarketQuote("EURUSD", "p", 1, 1, "ÅBC", last=1.08)


def test_provider_router_accepts_first_fresh_quote_with_provenance():
    registry = ProviderRegistry([QuoteProvider("primary", quote())])
    router = MarketDataRouter(registry, provider_priority=["primary"])
    result = router.get_quote("EURUSD", now_ts=1000, max_age_seconds=10)
    assert result.quote.provider_id == "primary"
    assert result.attempts[0].accepted


def test_provider_router_fails_over_from_stale_to_fresh():
    stale = QuoteProvider("primary", quote(event_ts=900))
    fresh = QuoteProvider("backup", quote(provider="backup", event_ts=999))
    router = MarketDataRouter(ProviderRegistry([stale, fresh]), provider_priority=["primary", "backup"])
    result = router.get_quote("EURUSD", now_ts=1000, max_age_seconds=10)
    assert result.quote.provider_id == "backup"
    assert [a.accepted for a in result.attempts] == [False, True]


def test_provider_router_fails_closed_when_all_sources_stale():
    router = MarketDataRouter(
        ProviderRegistry([QuoteProvider("primary", quote(event_ts=900))]),
        provider_priority=["primary"],
    )
    with pytest.raises(ProviderUnavailableError):
        router.get_quote("EURUSD", now_ts=1000, max_age_seconds=10)


def test_provider_router_rejects_identity_mismatch_and_unregistered_source():
    with pytest.raises(ProviderUnavailableError):
        MarketDataRouter(
            ProviderRegistry([QuoteProvider("primary", quote(provider="forged"))]),
            provider_priority=["primary"],
        ).get_quote("EURUSD", now_ts=1000, max_age_seconds=10)
    with pytest.raises(KeyError):
        MarketDataRouter(ProviderRegistry([]), provider_priority=["unknown"])


class Model:
    def __init__(self, provider_id, content="reviewed"):
        self.provider_id, self.content = provider_id, content

    def generate(self, request):
        return ModelResponse(self.provider_id, "test-model", self.content, 100)


def test_multi_model_orchestrator_calls_approved_specialists_and_audits_each_call():
    sink = AuditSink()
    registry = ModelRegistry([Model("openai"), Model("anthropic")])
    policy = ModelPolicy(("openai", "anthropic"))
    orchestrator = MultiModelOrchestrator(registry, policy, gateway(sink))
    result = call(orchestrator, ModelRequest("risk_review", "public test", correlation_id="d-1"))
    assert [r.provider_id for r in result.successful_responses] == ["openai", "anthropic"]
    assert [r.provider_id for r in sink.records] == ["openai", "anthropic"]
    assert all(record.allowed for record in sink.records)


def test_ai_policy_blocks_confidential_data_from_external_models():
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([Model("openai")]), ModelPolicy(("openai",)), gateway()
    )
    request = ModelRequest("analysis", "sensitive", DataClassification.CONFIDENTIAL)
    with pytest.raises(ModelPolicyError):
        call(orchestrator, request)


def test_ai_policy_blocks_unapproved_provider():
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([Model("openai"), Model("other")]), ModelPolicy(("openai",)), gateway()
    )
    with pytest.raises(ModelPolicyError):
        call(orchestrator, ModelRequest("analysis", "public"), provider_ids=["other"])


def test_model_failures_are_reported_without_leaking_exception_text():
    class Failing:
        provider_id = "bad"
        def generate(self, request):
            raise RuntimeError("secret prompt must not be copied")

    result = call(
        MultiModelOrchestrator(ModelRegistry([Failing()]), ModelPolicy(("bad",)), gateway()),
        ModelRequest("analysis", "public"),
    )
    assert result.attempts[0].error_type == "RuntimeError"
    assert result.attempts[0].response is None


def test_egress_denial_prevents_adapter_invocation():
    class MustNotRun(Model):
        def generate(self, request):
            raise AssertionError("adapter must not be called")

    blocked = DataEgressContext(
        classification=EgressClassification.PUBLIC,
        destination=ProcessingDestination.EXTERNAL_AI,
        purpose="missing license",
        licensed_for_use=False,
    )
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([MustNotRun("openai")]), ModelPolicy(("openai",)), gateway()
    )
    with pytest.raises(EgressDenied):
        orchestrator.review(
            ModelRequest("analysis", "public", correlation_id="blocked-request"), egress_context=blocked,
            actor_id="actor", tenant_id="tenant", now_ts=100,
        )


def test_egress_audit_failure_fails_closed_before_adapter_invocation():
    class MustNotRun(Model):
        def generate(self, request):
            raise AssertionError("adapter must not be called")

    orchestrator = MultiModelOrchestrator(
        ModelRegistry([MustNotRun("openai")]), ModelPolicy(("openai",)),
        gateway(AuditSink(fail=True)),
    )
    with pytest.raises(EgressDenied):
        call(orchestrator, ModelRequest("analysis", "public"))


def test_provider_router_rejects_future_receive_timestamp():
    future = MarketQuote("EURUSD", "primary", 999, 1001, "USD", last=1.08)
    router = MarketDataRouter(
        ProviderRegistry([QuoteProvider("primary", future)]),
        provider_priority=["primary"],
    )
    with pytest.raises(ProviderUnavailableError):
        router.get_quote("EURUSD", now_ts=1000, max_age_seconds=10)



def test_ai_orchestrator_rejects_unattributed_external_request_before_audit():
    sink = AuditSink()
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([Model("openai")]), ModelPolicy(("openai",)), gateway(sink)
    )
    with pytest.raises(ModelPolicyError, match="correlation_id"):
        orchestrator.review(
            ModelRequest("analysis", "public"), egress_context=public_context(),
            actor_id="actor", tenant_id="tenant", now_ts=100,
        )
    assert sink.records == []



def test_postgres_composition_persists_audit_before_model_adapter():
    from contextlib import contextmanager
    from uuid import uuid4

    from nexora.ai.postgres_runtime import build_postgres_multi_model_orchestrator
    from nexora.storage.postgres import PostgresTenantDatabase

    class Principal:
        def __init__(self, tenant_id):
            self.tenant_id = tenant_id

    class Connection:
        def __init__(self):
            self.inserts = []

        def execute(self, query, params=()):
            if "INSERT INTO nexora.egress_audit_events" in query:
                self.inserts.append((query, params))

    class Database(PostgresTenantDatabase):
        def __init__(self):
            self.connection = Connection()

        @contextmanager
        def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
            assert bearer_token == "trusted-server-token"
            yield self.connection, Principal(requested_tenant_id)

    tenant_id = str(uuid4())
    database = Database()

    class VerifyAfterAudit(Model):
        def generate(self, request):
            assert len(database.connection.inserts) == 1
            return super().generate(request)

    orchestrator = build_postgres_multi_model_orchestrator(
        ModelRegistry([VerifyAfterAudit("openai")]),
        ModelPolicy(("openai",)),
        database,
        bearer_token="trusted-server-token",
        clock=lambda: 100,
        approval_verifier=ApprovedForTest(),
    )
    result = orchestrator.review(
        ModelRequest("risk_review", "public data", correlation_id="audit-first"),
        egress_context=public_context(),
        actor_id="trusted-user",
        tenant_id=tenant_id,
        now_ts=100,
    )
    assert len(result.successful_responses) == 1
    assert database.connection.inserts[0][1][0].hex == tenant_id.replace("-", "")


def test_postgres_composition_denies_adapter_when_durable_audit_fails():
    from contextlib import contextmanager
    from uuid import uuid4

    from nexora.ai.postgres_runtime import build_postgres_multi_model_orchestrator
    from nexora.storage.postgres import PostgresTenantDatabase

    class Database(PostgresTenantDatabase):
        def __init__(self):
            pass

        @contextmanager
        def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
            raise OSError("database unavailable")
            yield  # pragma: no cover

    class MustNotRun(Model):
        def generate(self, request):
            raise AssertionError("external adapter must not run without durable audit")

    orchestrator = build_postgres_multi_model_orchestrator(
        ModelRegistry([MustNotRun("openai")]),
        ModelPolicy(("openai",)),
        Database(),
        bearer_token="trusted-server-token",
        clock=lambda: 100,
        approval_verifier=ApprovedForTest(),
    )
    with pytest.raises(EgressDenied, match="durable egress audit unavailable"):
        orchestrator.review(
            ModelRequest("risk_review", "public data", correlation_id="audit-outage"),
            egress_context=public_context(),
            actor_id="trusted-user",
            tenant_id=str(uuid4()),
            now_ts=100,
        )
