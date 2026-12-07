from datetime import datetime, timedelta, timezone
import pytest

from nexora.operations.resilience import (
    ControlState, HaltReason, KillSwitch, RecoveryEvidence, RecoveryObjective,
    assess_recovery,
)


class Store:
    def __init__(self):
        self.state = ControlState("tenant-a", False, None, 0)
    def read(self, *, tenant_id):
        if tenant_id != self.state.tenant_id:
            raise PermissionError("tenant mismatch")
        return self.state
    def compare_and_set(self, *, tenant_id, expected_generation, halted, reason, actor):
        if self.state.generation != expected_generation:
            raise RuntimeError("concurrent state change")
        self.state = ControlState(tenant_id, halted, reason, expected_generation + 1)
        return self.state


def test_kill_switch_halts_and_requires_independent_clearance():
    switch = KillSwitch(Store())
    assert switch.is_halted(tenant_id="tenant-a") is False
    halted = switch.halt(tenant_id="tenant-a", reason=HaltReason.RISK_BREACH, actor="risk-officer")
    assert halted.halted and halted.generation == 1
    with pytest.raises(ValueError):
        switch.resume(tenant_id="tenant-a", actor="operator", independent_clearance="")
    resumed = switch.resume(
        tenant_id="tenant-a", actor="operator", independent_clearance="review-123"
    )
    assert not resumed.halted and resumed.generation == 2


def test_kill_switch_fails_closed_when_store_is_unavailable():
    class Broken:
        def read(self, *, tenant_id):
            raise OSError("database unavailable")
    with pytest.raises(OSError):
        KillSwitch(Broken()).is_halted(tenant_id="tenant-a")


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
