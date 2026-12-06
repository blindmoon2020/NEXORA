from __future__ import annotations

import pytest

from nexora.data.providers import (
    MarketQuote, MarketDataRouter, ProviderRegistry, ProviderUnavailableError,
)
from nexora.ai import (
    DataClassification, ModelPolicy, ModelPolicyError, ModelRegistry,
    ModelRequest, ModelResponse, MultiModelOrchestrator,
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


def test_quote_validates_spread_and_finite_values():
    with pytest.raises(ValueError):
        MarketQuote("EURUSD", "p", 1, 1, "USD", bid=2, ask=1)
    with pytest.raises(ValueError):
        MarketQuote("EURUSD", "p", 1, 1, "USD", last=float("nan"))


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


def test_multi_model_orchestrator_calls_approved_specialists():
    registry = ModelRegistry([Model("openai"), Model("anthropic")])
    policy = ModelPolicy(("openai", "anthropic"))
    orchestrator = MultiModelOrchestrator(registry, policy)
    result = orchestrator.review(ModelRequest("risk_review", "public test", correlation_id="d-1"))
    assert [r.provider_id for r in result.successful_responses] == ["openai", "anthropic"]


def test_ai_policy_blocks_confidential_data_from_external_models():
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([Model("openai")]), ModelPolicy(("openai",))
    )
    request = ModelRequest("analysis", "sensitive", DataClassification.CONFIDENTIAL)
    with pytest.raises(ModelPolicyError):
        orchestrator.review(request)


def test_ai_policy_blocks_unapproved_provider():
    orchestrator = MultiModelOrchestrator(
        ModelRegistry([Model("openai"), Model("other")]), ModelPolicy(("openai",))
    )
    with pytest.raises(ModelPolicyError):
        orchestrator.review(ModelRequest("analysis", "public"), provider_ids=["other"])


def test_model_failures_are_reported_without_leaking_exception_text():
    class Failing:
        provider_id = "bad"
        def generate(self, request):
            raise RuntimeError("secret prompt must not be copied")

    result = MultiModelOrchestrator(
        ModelRegistry([Failing()]), ModelPolicy(("bad",))
    ).review(ModelRequest("analysis", "public"))
    assert result.attempts[0].error_type == "RuntimeError"
    assert result.attempts[0].response is None


def test_provider_router_rejects_future_receive_timestamp():
    future = MarketQuote("EURUSD", "primary", 999, 1001, "USD", last=1.08)
    router = MarketDataRouter(
        ProviderRegistry([QuoteProvider("primary", future)]),
        provider_priority=["primary"],
    )
    with pytest.raises(ProviderUnavailableError):
        router.get_quote("EURUSD", now_ts=1000, max_age_seconds=10)
