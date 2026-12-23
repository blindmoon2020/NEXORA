from __future__ import annotations

import pytest

from nexora.risk import RiskGate, RiskLimits
from nexora.runtime.paper_execution import build_paper_execution_runtime
from nexora.security.identity import AuthenticationBoundary


class _TokenVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        raise AssertionError("runtime construction must not authenticate a request")


class _Memberships:
    def get_membership(self, *, subject, tenant_id):
        raise AssertionError("runtime construction must not resolve membership")


class _Revocations:
    def register_session_and_check(self, *, issuer, token_id, subject, tenant_id, expires_at):
        raise AssertionError("runtime construction must not query revocations")


class _ApprovalVerifier:
    def verify(self, evidence):
        raise AssertionError("runtime construction must not verify an approval")


class _Pool:
    def __init__(self):
        self.connection_calls = 0
        self.closed = False

    def connection(self):
        self.connection_calls += 1
        raise AssertionError("composition must not open a database connection")

    def close(self):
        self.closed = True


def _authentication(*, revocations=True):
    return AuthenticationBoundary(
        verifier=_TokenVerifier(),
        memberships=_Memberships(),
        issuer="https://issuer.example.invalid",
        audience="nexora-stage7-test",
        revocations=_Revocations() if revocations else None,
    )


def test_paper_runtime_composes_all_postgres_services_on_one_database_boundary():
    pool = _Pool()
    verifier = _ApprovalVerifier()
    runtime = build_paper_execution_runtime(
        pool=pool,
        authentication=_authentication(),
        risk_gate=RiskGate(RiskLimits()),
        approval_verifier=verifier,
        tenant_context_signing_key=b"k" * 32,
        tenant_context_key_id="stage7-test-key-v1",
    )

    database = runtime.database
    assert runtime.approvals._database is database
    assert runtime.orders._database is database
    assert runtime.operations._database is database
    assert runtime.reconciliation._database is database
    assert runtime.workflow.order_store is runtime.orders
    assert runtime.workflow.approval_store is runtime.approvals
    assert runtime.workflow.kill_switch is runtime.operations
    assert runtime.workflow.approval_verifier is verifier
    assert runtime.workflow.risk_gate is not None
    assert database._pool is pool
    assert pool.connection_calls == 0
    assert pool.closed is False


def test_paper_runtime_rejects_authentication_without_revocation_store():
    with pytest.raises(TypeError, match="token revocation store"):
        build_paper_execution_runtime(
            pool=_Pool(),
            authentication=_authentication(revocations=False),
            risk_gate=RiskGate(RiskLimits()),
            approval_verifier=_ApprovalVerifier(),
            tenant_context_signing_key=b"k" * 32,
            tenant_context_key_id="stage7-test-key-v1",
        )


@pytest.mark.parametrize("key", [b"", b"x" * 31, "x" * 32, None])
def test_paper_runtime_rejects_missing_or_short_tenant_context_key(key):
    with pytest.raises((TypeError, ValueError)):
        build_paper_execution_runtime(
            pool=_Pool(),
            authentication=_authentication(),
            risk_gate=RiskGate(RiskLimits()),
            approval_verifier=_ApprovalVerifier(),
            tenant_context_signing_key=key,
            tenant_context_key_id="stage7-test-key-v1",
        )


def test_paper_runtime_rejects_untrusted_approval_verifier():
    with pytest.raises(TypeError, match="trusted approval signature verifier"):
        build_paper_execution_runtime(
            pool=_Pool(),
            authentication=_authentication(),
            risk_gate=RiskGate(RiskLimits()),
            approval_verifier=None,
            tenant_context_signing_key=b"k" * 32,
            tenant_context_key_id="stage7-test-key-v1",
        )


def test_paper_runtime_rejects_pool_without_transaction_connection_contract():
    class InvalidPool:
        def close(self):
            pass

    with pytest.raises(TypeError, match="pool must provide connection"):
        build_paper_execution_runtime(
            pool=InvalidPool(),
            authentication=_authentication(),
            risk_gate=RiskGate(RiskLimits()),
            approval_verifier=_ApprovalVerifier(),
            tenant_context_signing_key=b"k" * 32,
            tenant_context_key_id="stage7-test-key-v1",
        )
