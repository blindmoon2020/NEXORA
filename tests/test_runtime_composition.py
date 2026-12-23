from __future__ import annotations

import pytest

from nexora.risk import RiskGate, RiskLimits
from nexora.runtime.paper_execution import build_paper_execution_runtime
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)


TEST_CONTEXT_KEY = bytes.fromhex("88" * 32)
TEST_CONTEXT_KEY_ID = "composition-test-v1"


class Pool:
    def connection(self):
        raise AssertionError("composition must not connect before runtime startup")

    def close(self):
        pass


class TokenVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        return VerifiedTokenClaims(
            subject="runtime-user", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 1, not_before=now_ts - 1,
            expires_at=now_ts + 300, token_id="runtime-token",
        )


class Memberships:
    def get_membership(self, *, subject, tenant_id):
        return TenantMembership(
            subject=subject, tenant_id=tenant_id,
            roles=frozenset({"analyst"}), scopes=frozenset({"portfolio:read"}),
            active=True,
        )


class ApprovalVerifier:
    def verify(self, evidence):
        return True


def test_composition_wires_all_paper_services_to_one_authenticated_database():
    authentication = AuthenticationBoundary(
        verifier=TokenVerifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    runtime = build_paper_execution_runtime(
        pool=Pool(), authentication=authentication,
        risk_gate=RiskGate(RiskLimits()), approval_verifier=ApprovalVerifier(),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    stores = (
        runtime.approvals._database,
        runtime.orders._database,
        runtime.operations._database,
    )
    assert all(database is runtime.database for database in stores)
    assert runtime.workflow.order_store is runtime.orders
    assert runtime.workflow.approval_store is runtime.approvals
    assert runtime.workflow.kill_switch is runtime.operations
    assert runtime.reconciliation._database is runtime.database


def test_composition_rejects_missing_trusted_verifier_and_authentication():
    with pytest.raises(TypeError, match="AuthenticationBoundary"):
        build_paper_execution_runtime(
            pool=Pool(), authentication=object(), risk_gate=RiskGate(RiskLimits()),
            approval_verifier=ApprovalVerifier(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False
