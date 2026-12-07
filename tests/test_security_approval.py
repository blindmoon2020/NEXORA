from __future__ import annotations

import pytest

from nexora.security.approval import (
    ApprovalDenied, ApprovalEvidence, authorize_sensitive_action,
)


class FakeSignatureVerifier:
    def __init__(self, result=True):
        self.result = result

    def verify(self, evidence):
        return self.result


class FakeReplayStore:
    def __init__(self, accepted=True):
        self.accepted = accepted

    def consume_once(self, **kwargs):
        return self.accepted


def evidence(**changes):
    values = dict(
        approval_id="approval-1", tenant_id="tenant-a",
        approver_subject="risk-officer", initiator_subject="portfolio-manager",
        decision_sha256="a" * 64, action_scope="portfolio:rebalance",
        reason="approved after risk review", issued_at=900, expires_at=1100,
        mfa_authenticated_at=990, nonce="nonce-1", signature=b"signed",
    )
    values.update(changes)
    return ApprovalEvidence(**values)


def authorize(item=None, verifier=None, replay=None, **changes):
    params = dict(tenant_id="tenant-a", initiator_subject="portfolio-manager",
        decision_sha256="a" * 64, action_scope="portfolio:rebalance", now_ts=1000)
    params.update(changes)
    return authorize_sensitive_action(
        item or evidence(), verifier=verifier or FakeSignatureVerifier(),
        replay_store=replay or FakeReplayStore(), **params)


def test_valid_signed_recent_mfa_approval_is_accepted():
    assert authorize() is None


@pytest.mark.parametrize("changes", [
    {"tenant_id": "tenant-b"},
    {"initiator_subject": "another-user"},
    {"decision_sha256": "b" * 64},
    {"action_scope": "execution:live"},
    {"now_ts": 1200},
])
def test_approval_rejects_wrong_scope_tenant_or_expired_evidence(changes):
    with pytest.raises(ApprovalDenied):
        authorize(**changes)


def test_approval_rejects_self_approval():
    with pytest.raises(ApprovalDenied):
        authorize(evidence(approver_subject="portfolio-manager"))


def test_approval_rejects_stale_mfa_invalid_signature_and_replay():
    with pytest.raises(ApprovalDenied):
        authorize(evidence(mfa_authenticated_at=1))
    with pytest.raises(ApprovalDenied):
        authorize(verifier=FakeSignatureVerifier(False))
    with pytest.raises(ApprovalDenied):
        authorize(replay=FakeReplayStore(False))


def test_approval_requires_sha256_decision_hash():
    with pytest.raises(ApprovalDenied):
        authorize(decision_sha256="not-a-hash")
