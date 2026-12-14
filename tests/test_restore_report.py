from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import stat

import pytest

from nexora.security.restore_evidence import SignedRestoreVerificationReport
from nexora.security.restore_report import (
    RestorePromotionBlocked,
    create_restore_verification_artifact,
    require_restore_promotion_allowed,
    write_restore_verification_artifact,
)
from nexora.security.restore_verification import RestoreVerificationReport


class EphemeralHmacProvider:
    """Test-only signer; never use as a production KMS/HSM substitute."""

    def __init__(self):
        self._key = b"unit-test-only-not-a-production-key"

    def sign(self, *, key_id, algorithm, payload):
        assert key_id == "test-restore-key"
        assert algorithm == "HMAC-SHA256-TEST"
        return hmac.new(self._key, payload, hashlib.sha256).digest()

    def verify(self, *, key_id, algorithm, payload, signature):
        if key_id != "test-restore-key" or algorithm != "HMAC-SHA256-TEST":
            return False
        return hmac.compare_digest(
            hmac.new(self._key, payload, hashlib.sha256).digest(), signature
        )


def _signer():
    return EphemeralHmacProvider()


TRUSTED_KEYS = frozenset({"test-restore-key"})
TRUSTED_ALGORITHMS = frozenset({"HMAC-SHA256-TEST"})


def _require(artifact, signer):
    return require_restore_promotion_allowed(
        artifact, signature_provider=signer,
        trusted_signer_key_ids=TRUSTED_KEYS,
        trusted_signature_algorithms=TRUSTED_ALGORITHMS,
    )


def _write(path, artifact, signer):
    return write_restore_verification_artifact(
        path, artifact, signature_provider=signer,
        trusted_signer_key_ids=TRUSTED_KEYS,
        trusted_signature_algorithms=TRUSTED_ALGORITHMS,
    )


def _create(report, *, decided_at=None, signer=None):
    provider = signer or _signer()
    return create_restore_verification_artifact(
        report, decided_at=decided_at or datetime.now(timezone.utc),
        signature_provider=provider, signature_algorithm="HMAC-SHA256-TEST",
        signer_key_id="test-restore-key",
    )


def _report(*, evidence_verified=True, restore_verified=True, issues=()):
    restore = RestoreVerificationReport(
        tenant_id="tenant-a",
        schema="nexora",
        schema_sha256="1" * 64,
        table_row_counts={"outbox": 2},
        table_sha256={"outbox": "2" * 64},
        sequence_states=(),
        runtime_role_verified=True,
        audit_entries=0,
        audit_head_sha256="0" * 64,
        verified=restore_verified,
        issues=tuple(issues),
    )
    return SignedRestoreVerificationReport(
        evidence_verified=evidence_verified,
        evidence_sha256="3" * 64,
        restore_report=restore,
        verified=restore_verified,
    )


def test_restore_report_is_canonical_and_allows_only_verified_promotion():
    timestamp = datetime(2026, 12, 12, tzinfo=timezone.utc)
    signer = _signer()
    first = _create(_report(), decided_at=timestamp, signer=signer)
    second = _create(_report(), decided_at=timestamp, signer=signer)
    assert first.content == second.content
    assert first.artifact_sha256 == hashlib.sha256(first.content).hexdigest()
    assert first.decision.allowed is True
    assert first.decision.reasons == ()
    assert _require(first, signer).allowed is True
    decoded = json.loads(first.content)
    assert decoded["promotion_decision"]["allowed"] is True
    assert decoded["report"]["restore"]["verified"] is True


@pytest.mark.parametrize(
    "report",
    [
        _report(evidence_verified=False),
        _report(restore_verified=False),
        _report(issues=("audit mismatch",)),
    ],
)
def test_restore_report_blocks_promotion_on_any_failed_gate(report):
    signer = _signer()
    artifact = _create(report, signer=signer)
    assert artifact.decision.allowed is False
    assert artifact.decision.reasons
    with pytest.raises(RestorePromotionBlocked, match="restore promotion blocked"):
        _require(artifact, signer)


def test_restore_report_persists_atomically_without_overwrite(tmp_path):
    signer = _signer()
    artifact = _create(_report(), signer=signer)
    path = write_restore_verification_artifact(tmp_path / "restore-report.json", artifact, signature_provider=signer)
    assert path.read_bytes() == artifact.content
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_restore_verification_artifact(path, artifact, signature_provider=signer)


def test_restore_report_writer_rejects_tampered_artifact_bytes(tmp_path):
    signer = _signer()
    artifact = _create(_report(), signer=signer)
    tampered = type(artifact)(
        content=artifact.content + b" ",
        report_sha256=artifact.report_sha256,
        artifact_sha256=artifact.artifact_sha256,
        decision=artifact.decision,
        signature_algorithm=artifact.signature_algorithm,
        signer_key_id=artifact.signer_key_id,
        signature_b64=artifact.signature_b64,
    )
    with pytest.raises(ValueError, match="artifact digest mismatch"):
        _write(tmp_path / "tampered.json", tampered, signer)


def test_restore_promotion_gate_rejects_rehashed_report_with_invalid_signature():
    signer = _signer()
    artifact = _create(_report(), signer=signer)
    decoded = json.loads(artifact.content)
    decoded["report"]["restore"]["verified"] = False
    tampered_content = json.dumps(
        decoded, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    report_bytes = json.dumps(
        decoded["report"], sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    tampered = type(artifact)(
        content=tampered_content,
        report_sha256=hashlib.sha256(report_bytes).hexdigest(),
        artifact_sha256=hashlib.sha256(tampered_content).hexdigest(),
        decision=artifact.decision,
        signature_algorithm=artifact.signature_algorithm,
        signer_key_id=artifact.signer_key_id,
        signature_b64=artifact.signature_b64,
    )
    with pytest.raises(RestorePromotionBlocked, match="artifact integrity failure"):
        _require(tampered, signer)


def test_restore_promotion_gate_recomputes_decision_instead_of_trusting_allowed_flag():
    signer = _signer()
    artifact = _create(_report(evidence_verified=False), signer=signer)
    decoded = json.loads(artifact.content)
    decoded["promotion_decision"]["allowed"] = True
    decoded["promotion_decision"]["reasons"] = []
    tampered_content = json.dumps(
        decoded, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    forged_decision = type(artifact.decision)(
        allowed=True, reasons=(), report_sha256=artifact.report_sha256,
        decided_at=artifact.decision.decided_at,
    )
    tampered = type(artifact)(
        content=tampered_content,
        report_sha256=artifact.report_sha256,
        artifact_sha256=hashlib.sha256(tampered_content).hexdigest(),
        decision=forged_decision,
        signature_algorithm=artifact.signature_algorithm,
        signer_key_id=artifact.signer_key_id,
        signature_b64=artifact.signature_b64,
    )
    with pytest.raises(RestorePromotionBlocked, match="artifact integrity failure"):
        require_restore_promotion_allowed(tampered, signature_provider=signer)
