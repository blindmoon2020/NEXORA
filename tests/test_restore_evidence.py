from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import hmac

import pytest

from nexora.security.restore_evidence import (
    RestoreEvidenceError,
    SnapshotTableDigest,
    create_restore_snapshot_evidence,
    restore_evidence_payload_sha256,
    verify_restore_snapshot_evidence,
)


class EphemeralHmacProvider:
    """Ephemeral test signer; never use as a production KMS/HSM substitute."""

    def __init__(self):
        self._key = b"unit-test-only-not-a-production-key"

    def sign(self, *, key_id, algorithm, payload):
        assert key_id == "test-key"
        assert algorithm == "HMAC-SHA256-TEST"
        return hmac.new(self._key, payload, hashlib.sha256).digest()

    def verify(self, *, key_id, algorithm, payload, signature):
        if key_id != "test-key" or algorithm != "HMAC-SHA256-TEST":
            return False
        return hmac.compare_digest(
            hmac.new(self._key, payload, hashlib.sha256).digest(), signature
        )


def _evidence(provider, captured_at=None):
    artifact = b"synthetic-encrypted-backup"
    return create_restore_snapshot_evidence(
        tenant_id="tenant-a", backup_id="backup-001",
        captured_at=captured_at or datetime.now(timezone.utc),
        schema="nexora", schema_sha256="1" * 64,
        encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
        encrypted_bytes=len(artifact),
        writes_quiesced=True,
        sequence_quiesced=True,
        table_digests=(SnapshotTableDigest("orders", 3, "2" * 64),),
        audit_head_sha256="3" * 64, sequence_states=(),
        signature_algorithm="HMAC-SHA256-TEST", signer_key_id="test-key",
        signature_provider=provider,
    )


def test_signed_restore_evidence_accepts_matching_artifact_identity():
    provider = EphemeralHmacProvider()
    evidence = _evidence(provider)
    artifact = b"synthetic-encrypted-backup"
    digest = verify_restore_snapshot_evidence(
        evidence, signature_provider=provider,
        expected_tenant_id="tenant-a", expected_backup_id="backup-001",
        expected_encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
        expected_encrypted_bytes=len(artifact), now=datetime.now(timezone.utc),
    )
    assert digest == restore_evidence_payload_sha256(evidence)
    assert len(digest) == 64


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"tenant_id": "tenant-b"}, "identity mismatch"),
        ({"backup_id": "backup-other"}, "identity mismatch"),
        ({"encrypted_bytes": 1}, "size mismatch"),
        ({"encrypted_sha256": "0" * 64}, "digest mismatch"),
    ],
)
def test_signed_restore_evidence_rejects_identity_or_artifact_tampering(overrides, message):
    provider = EphemeralHmacProvider()
    evidence = _evidence(provider)
    tampered = replace(evidence, **overrides)
    artifact = b"synthetic-encrypted-backup"
    with pytest.raises(RestoreEvidenceError, match=message):
        verify_restore_snapshot_evidence(
            tampered, signature_provider=provider,
            expected_tenant_id="tenant-a", expected_backup_id="backup-001",
            expected_encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
            expected_encrypted_bytes=len(artifact), now=datetime.now(timezone.utc),
        )


def test_signed_restore_evidence_rejects_expired_snapshot_when_policy_requires_freshness():
    provider = EphemeralHmacProvider()
    evidence = _evidence(provider, datetime.now(timezone.utc) - timedelta(days=31))
    artifact = b"synthetic-encrypted-backup"
    with pytest.raises(RestoreEvidenceError, match="older than the allowed age"):
        verify_restore_snapshot_evidence(
            evidence, signature_provider=provider,
            expected_tenant_id="tenant-a", expected_backup_id="backup-001",
            expected_encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
            expected_encrypted_bytes=len(artifact), now=datetime.now(timezone.utc),
            max_age_seconds=30 * 86400,
        )


def test_signed_restore_evidence_rejects_invalid_signature():
    provider = EphemeralHmacProvider()
    evidence = _evidence(provider)
    tampered = replace(evidence, signature_b64="bm90LXRoZS1zaWduYXR1cmU=")
    artifact = b"synthetic-encrypted-backup"
    with pytest.raises(RestoreEvidenceError, match="signature verification failed"):
        verify_restore_snapshot_evidence(
            tampered, signature_provider=provider,
            expected_tenant_id="tenant-a", expected_backup_id="backup-001",
            expected_encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
            expected_encrypted_bytes=len(artifact), now=datetime.now(timezone.utc),
        )


def test_restore_evidence_rejects_missing_quiescence_attestation():
    provider = EphemeralHmacProvider()
    evidence = _evidence(provider)
    with pytest.raises(ValueError, match="quiescence attestations"):
        replace(evidence, writes_quiesced=False)
