from datetime import datetime, timedelta, timezone
import pytest

from nexora.operations.resilience import (
    ControlState, HaltReason, KillSwitch, RecoveryEvidence, RecoveryObjective,
    assess_recovery,
)


class Store:
    def __init__(self):
        self.state = ControlState("tenant-a", False, None, 0)
    def read(self, *, tenant_id, bearer_token, now_ts):
        if tenant_id != self.state.tenant_id:
            raise PermissionError("tenant mismatch")
        return self.state
    def compare_and_set(self, *, tenant_id, expected_generation, halted, reason, actor, bearer_token, now_ts, clearance_evidence=None):
        if self.state.generation != expected_generation:
            raise RuntimeError("concurrent state change")
        self.state = ControlState(tenant_id, halted, reason, expected_generation + 1)
        return self.state


def test_kill_switch_halts_and_requires_independent_clearance():
    switch = KillSwitch(Store())
    assert switch.is_halted(tenant_id="tenant-a", bearer_token="session", now_ts=100) is False
    halted = switch.halt(tenant_id="tenant-a", reason=HaltReason.RISK_BREACH, actor="risk-officer", bearer_token="session", now_ts=100)
    assert halted.halted and halted.generation == 1
    with pytest.raises(ValueError):
        switch.resume(tenant_id="tenant-a", actor="operator", independent_clearance="", bearer_token="session", now_ts=101)
    resumed = switch.resume(
        tenant_id="tenant-a", actor="operator", independent_clearance="e" * 64,
        bearer_token="session", now_ts=102,
    )
    assert not resumed.halted and resumed.generation == 2


def test_kill_switch_fails_closed_when_store_is_unavailable():
    class Broken:
        def read(self, *, tenant_id, bearer_token, now_ts):
            raise OSError("database unavailable")
    with pytest.raises(OSError):
        KillSwitch(Broken()).is_halted(tenant_id="tenant-a", bearer_token="session", now_ts=100)


def test_recovery_objectives_use_measured_rpo_and_rto():
    now = datetime.now(timezone.utc)
    evidence = RecoveryEvidence(
        tenant_id="tenant-a", operation="restore_drill", provider="kms-backup",
        immutable_reference="backup://immutable/123", manifest_sha256="a" * 64,
        encryption_key_id="key-v4", source_watermark=now - timedelta(minutes=3),
        completed_at=now, duration_seconds=42, integrity_verified=True,
        tenant_scope_verified=True,
    )
    ok, rpo, rto = assess_recovery(
        evidence, RecoveryObjective(rpo_seconds=180, rto_seconds=60)
    )
    assert ok and rpo == pytest.approx(180) and rto == 42


def test_recovery_rejects_unverified_integrity_or_tenant_scope():
    now = datetime.now(timezone.utc)
    with pytest.raises(ValueError):
        RecoveryEvidence(
            tenant_id="tenant-a", operation="restore", provider="provider",
            immutable_reference="ref", manifest_sha256="b" * 64,
            encryption_key_id="key-v1", source_watermark=now,
            completed_at=now, duration_seconds=1, integrity_verified=False,
            tenant_scope_verified=True,
        )


def test_recovery_rejects_naive_timestamps():
    now = datetime.now()
    with pytest.raises(ValueError):
        RecoveryEvidence(
            tenant_id="tenant-a", operation="backup", provider="provider",
            immutable_reference="ref", manifest_sha256="c" * 64,
            encryption_key_id="key-v1", source_watermark=now,
            completed_at=now, duration_seconds=1, integrity_verified=True,
            tenant_scope_verified=True,
        )


def test_key_rotation_requires_provider_confirmed_new_version_and_tenant():
    from nexora.security.signing import (
        KeyLifecycleService, KeyStatus, SigningKeyMetadata,
    )

    old = SigningKeyMetadata("tenant-a", "key-v1", "approved-kms", "ECDSA-P256", 1, KeyStatus.ACTIVE)
    new = SigningKeyMetadata("tenant-a", "key-v2", "approved-kms", "ECDSA-P256", 2, KeyStatus.ACTIVE)

    class Store:
        def __init__(self):
            self.transition = None
        def get_active(self, *, tenant_id, purpose, bearer_token, now_ts):
            assert tenant_id == "tenant-a" and purpose == "signing"
            assert bearer_token == "trusted-session"
            return old
        def record_transition(self, **kwargs):
            self.transition = kwargs

    class Signer:
        def sign(self, **kwargs):
            raise NotImplementedError
        def verify(self, **kwargs):
            raise NotImplementedError
        def rotate(self, **kwargs):
            return new
        def revoke(self, **kwargs):
            return SigningKeyMetadata("tenant-a", "key-v1", "approved-kms",
                                      "ECDSA-P256", 1, KeyStatus.REVOKED)

    store = Store()
    result = KeyLifecycleService(signer=Signer(), store=store).rotate(
        tenant_id="tenant-a", key_id="key-v1", reason="scheduled rotation",
        bearer_token="trusted-session", now_ts=1000,
    )
    assert result == new
    assert store.transition["previous"] == old
    assert store.transition["current"] == new


def test_key_rotation_rejects_non_advancing_provider_response():
    from nexora.security.signing import (
        KeyLifecycleService, KeyStatus, SigningKeyMetadata,
    )
    key = SigningKeyMetadata("tenant-a", "key-v1", "kms", "ECDSA-P256", 1, KeyStatus.ACTIVE)
    class Store:
        def get_active(self, **kwargs): return key
        def record_transition(self, **kwargs): raise AssertionError("must not persist")
    class Signer:
        def rotate(self, **kwargs): return key
    with pytest.raises(RuntimeError):
        KeyLifecycleService(signer=Signer(), store=Store()).rotate(
            tenant_id="tenant-a", key_id="key-v1", reason="rotation",
            bearer_token="token", now_ts=1,
        )


def test_kill_switch_resume_rejects_unverifiable_clearance_reference():
    switch = KillSwitch(Store())
    switch.halt(
        tenant_id="tenant-a", reason=HaltReason.SECURITY_INCIDENT,
        actor="risk-officer", bearer_token="session", now_ts=100,
    )
    with pytest.raises(ValueError):
        switch.resume(
            tenant_id="tenant-a", actor="operator", independent_clearance="unverified",
            bearer_token="session", now_ts=101,
        )


def test_recovery_rejects_completion_before_source_watermark():
    now = datetime.now(timezone.utc)
    with pytest.raises(ValueError):
        RecoveryEvidence(
            tenant_id="tenant-a", operation="restore", provider="provider",
            immutable_reference="ref", manifest_sha256="f" * 64,
            encryption_key_id="key-v1", source_watermark=now,
            completed_at=now - timedelta(seconds=1), duration_seconds=1,
            integrity_verified=True, tenant_scope_verified=True,
        )
