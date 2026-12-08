"""Policy-gated orchestration across independently configured AI providers.

Model output is advisory. This layer has no authority over identity, risk limits,
portfolio permissions, orders, or execution. Every outbound model call is gated
and durably audited before the adapter can transmit request content.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .contracts import DataClassification, ModelAdapter, ModelRequest, ModelResponse
from nexora.security.data_policy import DataEgressContext
from nexora.security.egress import EgressGateway


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    allowed_provider_ids: tuple[str, ...]
    maximum_external_classification: DataClassification = DataClassification.PUBLIC

    def __post_init__(self) -> None:
        if not isinstance(self.allowed_provider_ids, tuple) or not self.allowed_provider_ids:
            raise ValueError("allowed_provider_ids must be a non-empty tuple")
        if any(
            not isinstance(provider_id, str)
            or not provider_id.strip()
            or provider_id != provider_id.strip()
            for provider_id in self.allowed_provider_ids
        ):
            raise ValueError("provider identifiers must be non-empty normalized strings")
        if len(set(self.allowed_provider_ids)) != len(self.allowed_provider_ids):
            raise ValueError("allowed_provider_ids must be unique")
        if not isinstance(self.maximum_external_classification, DataClassification):
            raise ValueError("maximum_external_classification is invalid")


@dataclass(frozen=True, slots=True)
class ModelAttempt:
    provider_id: str
    response: ModelResponse | None
    error_type: str | None


@dataclass(frozen=True, slots=True)
class MultiModelResult:
    correlation_id: str
    attempts: tuple[ModelAttempt, ...]

    @property
    def successful_responses(self) -> tuple[ModelResponse, ...]:
        return tuple(item.response for item in self.attempts if item.response is not None)


class ModelPolicyError(PermissionError):
    pass


class ModelRegistry:
    def __init__(self, adapters: Sequence[ModelAdapter]):
        registry: dict[str, ModelAdapter] = {}
        for adapter in adapters:
            provider_id = getattr(adapter, "provider_id", "")
            if (
                not isinstance(provider_id, str)
                or not provider_id.strip()
                or provider_id != provider_id.strip()
            ):
                raise ValueError("every model adapter must expose a normalized provider_id")
            if provider_id in registry:
                raise ValueError(f"duplicate model provider: {provider_id}")
            registry[provider_id] = adapter
        self._adapters = registry

    def get(self, provider_id: str) -> ModelAdapter:
        try:
            return self._adapters[provider_id]
        except KeyError as exc:
            raise KeyError(f"model provider is not registered: {provider_id}") from exc


class MultiModelOrchestrator:
    def __init__(self, registry: ModelRegistry, policy: ModelPolicy, egress_gateway: EgressGateway):
        if not isinstance(egress_gateway, EgressGateway):
            raise TypeError("a configured EgressGateway is mandatory")
        for provider_id in policy.allowed_provider_ids:
            registry.get(provider_id)
        self.registry = registry
        self.policy = policy
        self.egress_gateway = egress_gateway

    def review(
        self,
        request: ModelRequest,
        *,
        egress_context: DataEgressContext,
        actor_id: str,
        tenant_id: str,
        now_ts: int,
        provider_ids: Sequence[str] | None = None,
    ) -> MultiModelResult:
        if not isinstance(request, ModelRequest):
            raise TypeError("request must be ModelRequest")
        selected = tuple(provider_ids) if provider_ids is not None else self.policy.allowed_provider_ids
        if not selected or any(not isinstance(item, str) or not item.strip() for item in selected):
            raise ValueError("selected provider_ids must be non-empty strings")
        if len(set(selected)) != len(selected):
            raise ValueError("selected provider_ids must be unique")
        if any(provider_id not in self.policy.allowed_provider_ids for provider_id in selected):
            raise ModelPolicyError("requested model provider is not approved by policy")
        if request.classification > self.policy.maximum_external_classification:
            raise ModelPolicyError("data classification exceeds external model policy")
        if not isinstance(egress_context, DataEgressContext):
            raise ModelPolicyError("a validated data-egress context is mandatory")
        if not request.correlation_id:
            raise ModelPolicyError("a unique, non-empty correlation_id is mandatory for audited outbound calls")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")

        attempts: list[ModelAttempt] = []
        for provider_id in selected:
            adapter = self.registry.get(provider_id)
            # Authorization and durable audit happen before the adapter sees the request.
            self.egress_gateway.authorize_model_request(
                request_id=request.correlation_id,
                actor_id=actor_id,
                tenant_id=tenant_id,
                provider_id=provider_id,
                model_classification=request.classification,
                context=egress_context,
                now_ts=now_ts,
            )
            try:
                response = adapter.generate(request)
                if not isinstance(response, ModelResponse):
                    raise TypeError("model adapter returned an unsupported response type")
                if response.provider_id != provider_id:
                    raise ValueError("model response provider identity mismatch")
                if response.received_ts > now_ts:
                    raise ValueError("model response timestamp is in the future")
                attempts.append(ModelAttempt(provider_id, response, None))
            except Exception as exc:
                # Keep diagnostics safe: exception messages can contain prompts or secrets.
                attempts.append(ModelAttempt(provider_id, None, type(exc).__name__))
        return MultiModelResult(request.correlation_id, tuple(attempts))
