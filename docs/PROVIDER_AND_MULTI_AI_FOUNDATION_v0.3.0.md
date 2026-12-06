# NEXORA — Provider and Multi-AI Integration Foundation

Version: 0.3.0  
Status: adapter contracts and policy boundary implemented; vendor connectivity not yet configured.

## Market data providers

`nexora.data.providers` defines a normalized quote contract, explicit provider registry and priority-based router. A provider adapter is responsible for connecting to an exchange, licensed aggregator or official data service. The router validates provider identity, instrument, event/receive timestamps, quote fields and freshness. A stale or failing provider may be bypassed in favor of the next explicitly configured provider.

The router does not blend conflicting quotes. It returns the accepted provider and attempted-source metadata so downstream analytics can preserve provenance. If every source fails or is stale, it fails closed.

This first contract covers latest quotes. Candle/history, fundamentals, macro, news, corporate actions and FX should be separate typed contracts and adapters, not overloaded into one generic payload.

## Multi-AI orchestration

`nexora.ai` defines a vendor-neutral model adapter, request/response contracts, provider registry and policy-gated multi-model review. A deployment can register OpenAI, Anthropic, Gemini, Mistral or local inference adapters after provider-specific legal, security, retention, residency, cost and quality review.

The default classification ceiling is PUBLIC. Internal, confidential and restricted data must not be sent to external models unless an explicitly reviewed deployment policy permits the relevant class. Credentials belong in a runtime secret manager and must never be placed in code or prompts.

Model outputs are advisory. The orchestrator records per-provider success/failure without treating agreement as proof of correctness. It does not modify KYC, customer permissions, suitability, risk limits or orders.

## Operational configuration still required

- Vendor accounts, API credentials, contracts, exchange entitlements and redistribution rights.
- Provider-specific adapters, rate limits, retries, circuit breakers, health checks and monitoring.
- Scheduled/push streaming ingestion, durable raw observation storage and correction handling.
- Provider/model version registry, retention policy, data residency and incident response.
- Independent validation of data quality and model outputs.

## Validation

Tests cover quote validation, source identity, freshness failover, fail-closed behavior, model allowlisting and classification policy. GitHub Actions results must be checked on the pull request; no local test execution is claimed.
