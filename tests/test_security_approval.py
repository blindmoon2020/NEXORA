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



def test_sqlite_replay_store_is_durable_and_tenant_scoped(tmp_path):
    from nexora.security.approval import SQLiteApprovalReplayStore

    path = tmp_path / "approval-replay.db"
    first = SQLiteApprovalReplayStore(path)
    assert first.consume_once(tenant_id="tenant-a", nonce="nonce-1", expires_at=200, now_ts=100)
    assert not SQLiteApprovalReplayStore(path).consume_once(
        tenant_id="tenant-a", nonce="nonce-1", expires_at=200, now_ts=101
    )
    # The replay namespace is tenant-scoped; the same nonce in another tenant is independent.
    assert first.consume_once(tenant_id="tenant-b", nonce="nonce-1", expires_at=200, now_ts=101)


def test_sqlite_replay_store_rejects_expired_or_malformed_values(tmp_path):
    from nexora.security.approval import SQLiteApprovalReplayStore

    store = SQLiteApprovalReplayStore(tmp_path / "approval-replay.db")
    assert not store.consume_once(tenant_id="tenant-a", nonce="expired", expires_at=100, now_ts=100)
    with pytest.raises(ValueError):
        store.consume_once(tenant_id="tenant-a", nonce="n", expires_at=True, now_ts=1)
    with pytest.raises(ValueError):
        store.consume_once(tenant_id="", nonce="n", expires_at=100, now_ts=1)



def test_sqlite_replay_store_consumes_same_nonce_once_under_concurrency(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from nexora.security.approval import SQLiteApprovalReplayStore

    path = tmp_path / "concurrent-approval-replay.db"

    def consume():
        store = SQLiteApprovalReplayStore(path)
        return store.consume_once(
            tenant_id="tenant-a", nonce="single-use", expires_at=500, now_ts=100
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: consume(), range(2)))
    assert sorted(results) == [False, True]
