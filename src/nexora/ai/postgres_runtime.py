"""Request-scoped PostgreSQL composition for external AI egress.

Construct this orchestrator inside the authenticated request boundary. The
bearer token must come from verified server middleware, never request payload
fields. A new instance is built per authenticated request so audit writes use
the same tenant identity and token as the model invocation.
"""
from __future__ import annotations

from collections.abc import Callable

from nexora.security.egress import EgressApprovalVerifier, EgressGateway
from nexora.security.postgres_egress_audit import PostgresEgressAuditSink
from nexora.storage.postgres import PostgresTenantDatabase

from .orchestrator import ModelPolicy, ModelRegistry, MultiModelOrchestrator


def build_postgres_multi_model_orchestrator(
    registry: ModelRegistry,
    policy: ModelPolicy,
    database: PostgresTenantDatabase,
    *,
    bearer_token: str,
    clock: Callable[[], int],
    approval_verifier: EgressApprovalVerifier,
) -> MultiModelOrchestrator:
    """Build an AI orchestrator whose egress gate persists audit to PostgreSQL."""
    if not isinstance(registry, ModelRegistry):
        raise TypeError("registry must be ModelRegistry")
    if not isinstance(policy, ModelPolicy):
        raise TypeError("policy must be ModelPolicy")
    if not isinstance(database, PostgresTenantDatabase):
        raise TypeError("PostgresTenantDatabase is required")
    if not isinstance(bearer_token, str) or not bearer_token.strip():
        raise ValueError("trusted request bearer token is required")
    if not callable(clock):
        raise TypeError("clock must be callable")
    if not callable(getattr(approval_verifier, "verify", None)):
        raise TypeError("trusted approval_verifier must implement verify()")

    sink = PostgresEgressAuditSink(
        database,
        bearer_token=bearer_token,
        clock=clock,
    )
    return MultiModelOrchestrator(
        registry=registry,
        policy=policy,
        egress_gateway=EgressGateway(sink, approval_verifier=approval_verifier),
    )
