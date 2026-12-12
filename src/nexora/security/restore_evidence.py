"""Signed, provider-neutral restore snapshot evidence.

Production signing is delegated to an injected KMS/HSM-backed provider. The
HMAC provider used in tests is explicitly test-only and is not a production
key-management substitute.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Protocol

from nexora.security.restore_verification import (
    RestoreVerificationReport,
    SequenceState,
    TableDigestExpectation,
    capture_sequence_states,
    tenant_table_digest,
    verify_restored_database,
)

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class RestoreEvidenceError(RuntimeError):
    """Raised when signed restore evidence is invalid or mismatched."""


class SnapshotSignatureProvider(Protocol):
    def sign(self, *, key_id: str, algorithm: str, payload: bytes) -> bytes: ...

    def verify(
        self, *, key_id: str, algorithm: str, payload: bytes, signature: bytes
    ) -> bool: ...


def _identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be a safe lowercase identifier")
    return value


def _digest(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class SnapshotTableDigest:
    table_name: str
    row_count: int
    sha256: str

    def __post_init__(self) -> None:
        _identifier(self.table_name, "table_name")
        if isinstance(self.row_count, bool) or not isinstance(self.row_count, int) or self.row_count < 0:
            raise ValueError("row_count must be a non-negative integer")
        _digest(self.sha256, "table digest")


@dataclass(frozen=True, slots=True)
class RestoreSnapshotEvidence:
    evidence_version: int
    tenant_id: str
    backup_id: str
    captured_at: datetime
    schema: str
    schema_sha256: str
    encrypted_sha256: str
    encrypted_bytes: int
    writes_quiesced: bool
    sequence_quiesced: bool
    table_digests: tuple[SnapshotTableDigest, ...]
    audit_head_sha256: str
    sequence_states: tuple[SequenceState, ...]
    signature_algorithm: str
    signer_key_id: str
    signature_b64: str

    def __post_init__(self) -> None:
        if isinstance(self.evidence_version, bool) or self.evidence_version != 1:
            raise ValueError("unsupported restore evidence version")
        for value, field in (
            (self.tenant_id, "tenant_id"), (self.backup_id, "backup_id"),
            (self.signature_algorithm, "signature_algorithm"),
            (self.signer_key_id, "signer_key_id"),
        ):
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{field} must be a normalized non-empty string")
        _utc(self.captured_at, "captured_at")
        _identifier(self.schema, "schema")
        _digest(self.schema_sha256, "schema_sha256")
        _digest(self.encrypted_sha256, "encrypted_sha256")
        _digest(self.audit_head_sha256, "audit_head_sha256")
        if isinstance(self.encrypted_bytes, bool) or not isinstance(self.encrypted_bytes, int) or self.encrypted_bytes < 1:
            raise ValueError("encrypted_bytes must be a positive integer")
        if self.writes_quiesced is not True or self.sequence_quiesced is not True:
            raise ValueError("restore evidence requires signed write and sequence quiescence attestations")
        if not isinstance(self.table_digests, tuple) or not all(
            isinstance(item, SnapshotTableDigest) for item in self.table_digests
        ):
            raise TypeError("table_digests must be a tuple of SnapshotTableDigest")
        if len({item.table_name for item in self.table_digests}) != len(self.table_digests):
            raise ValueError("table_digests must not contain duplicate tables")
        if not isinstance(self.sequence_states, tuple) or not all(
            isinstance(item, SequenceState) for item in self.sequence_states
        ):
            raise TypeError("sequence_states must be a tuple of SequenceState")
        if len({item.sequence_name for item in self.sequence_states}) != len(self.sequence_states):
            raise ValueError("sequence_states must not contain duplicate sequences")
        if any(item.schema != self.schema for item in self.sequence_states):
            raise ValueError("sequence state schema does not match evidence schema")
        if not isinstance(self.signature_b64, str) or not self.signature_b64:
            raise ValueError("signature_b64 must be non-empty")


def _payload(evidence: RestoreSnapshotEvidence) -> bytes:
    material = {
        "evidence_version": evidence.evidence_version,
        "tenant_id": evidence.tenant_id,
        "backup_id": evidence.backup_id,
        "captured_at": _utc(evidence.captured_at, "captured_at").isoformat(),
        "schema": evidence.schema,
        "schema_sha256": evidence.schema_sha256,
        "encrypted_sha256": evidence.encrypted_sha256,
        "encrypted_bytes": evidence.encrypted_bytes,
        "writes_quiesced": evidence.writes_quiesced,
        "sequence_quiesced": evidence.sequence_quiesced,
        "table_digests": [
            {"table_name": item.table_name, "row_count": item.row_count, "sha256": item.sha256}
            for item in sorted(evidence.table_digests, key=lambda item: item.table_name)
        ],
        "audit_head_sha256": evidence.audit_head_sha256,
        "sequence_states": [
            {
                "schema": item.schema, "sequence_name": item.sequence_name,
                "last_value": item.last_value, "is_called": item.is_called,
                "start_value": item.start_value, "increment_by": item.increment_by,
                "max_value": item.max_value, "min_value": item.min_value,
                "cache_size": item.cache_size, "cycle": item.cycle,
            }
            for item in sorted(evidence.sequence_states, key=lambda item: item.sequence_name)
        ],
        "signature_algorithm": evidence.signature_algorithm,
        "signer_key_id": evidence.signer_key_id,
    }
    return json.dumps(material, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def restore_evidence_payload_sha256(evidence: RestoreSnapshotEvidence) -> str:
    """Return a stable digest identifying the signed evidence payload."""
    return hashlib.sha256(_payload(evidence)).hexdigest()


def create_restore_snapshot_evidence(
    *,
    tenant_id: str,
    backup_id: str,
    captured_at: datetime,
    schema: str,
    schema_sha256: str,
    encrypted_sha256: str,
    encrypted_bytes: int,
    writes_quiesced: bool,
    sequence_quiesced: bool,
    table_digests: tuple[SnapshotTableDigest, ...],
    audit_head_sha256: str,
    sequence_states: tuple[SequenceState, ...],
    signature_algorithm: str,
    signer_key_id: str,
    signature_provider: SnapshotSignatureProvider,
) -> RestoreSnapshotEvidence:
    """Create and sign immutable evidence using an injected managed-key provider."""
    unsigned = RestoreSnapshotEvidence(
        evidence_version=1, tenant_id=tenant_id, backup_id=backup_id,
        captured_at=_utc(captured_at, "captured_at"), schema=schema,
        schema_sha256=schema_sha256, encrypted_sha256=encrypted_sha256,
        encrypted_bytes=encrypted_bytes, writes_quiesced=writes_quiesced,
        sequence_quiesced=sequence_quiesced, table_digests=tuple(table_digests),
        audit_head_sha256=audit_head_sha256, sequence_states=tuple(sequence_states),
        signature_algorithm=signature_algorithm, signer_key_id=signer_key_id,
        signature_b64="placeholder",
    )
    signature = signature_provider.sign(
        key_id=signer_key_id, algorithm=signature_algorithm, payload=_payload(unsigned)
    )
    if not isinstance(signature, bytes) or not signature:
        raise RestoreEvidenceError("signature provider returned an empty or invalid signature")
    return RestoreSnapshotEvidence(
        evidence_version=unsigned.evidence_version, tenant_id=unsigned.tenant_id,
        backup_id=unsigned.backup_id, captured_at=unsigned.captured_at,
        schema=unsigned.schema, schema_sha256=unsigned.schema_sha256,
        encrypted_sha256=unsigned.encrypted_sha256, encrypted_bytes=unsigned.encrypted_bytes,
        writes_quiesced=unsigned.writes_quiesced, sequence_quiesced=unsigned.sequence_quiesced,
        table_digests=unsigned.table_digests, audit_head_sha256=unsigned.audit_head_sha256,
        sequence_states=unsigned.sequence_states, signature_algorithm=unsigned.signature_algorithm,
        signer_key_id=unsigned.signer_key_id,
        signature_b64=base64.b64encode(signature).decode("ascii"),
    )


def verify_restore_snapshot_evidence(
    evidence: RestoreSnapshotEvidence,
    *,
    signature_provider: SnapshotSignatureProvider,
    expected_tenant_id: str,
    expected_backup_id: str,
    expected_encrypted_sha256: str,
    expected_encrypted_bytes: int,
    now: datetime,
    max_age_seconds: int | None = None,
    max_future_skew_seconds: int = 300,
) -> str:
    """Verify signature, artifact identity and optional freshness; return payload SHA-256."""
    if not isinstance(evidence, RestoreSnapshotEvidence):
        raise TypeError("evidence must be RestoreSnapshotEvidence")
    if isinstance(max_future_skew_seconds, bool) or not isinstance(max_future_skew_seconds, int) or max_future_skew_seconds < 0:
        raise ValueError("max_future_skew_seconds must be a non-negative integer")
    if max_age_seconds is not None and (
        isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1
    ):
        raise ValueError("max_age_seconds must be a positive integer or None")
    if isinstance(expected_encrypted_bytes, bool) or not isinstance(expected_encrypted_bytes, int) or expected_encrypted_bytes < 1:
        raise ValueError("expected_encrypted_bytes must be a positive integer")
    if evidence.tenant_id != expected_tenant_id or evidence.backup_id != expected_backup_id:
        raise RestoreEvidenceError("restore evidence tenant or backup identity mismatch")
    if evidence.encrypted_sha256 != _digest(expected_encrypted_sha256, "expected_encrypted_sha256"):
        raise RestoreEvidenceError("restore evidence encrypted artifact digest mismatch")
    if evidence.encrypted_bytes != expected_encrypted_bytes:
        raise RestoreEvidenceError("restore evidence encrypted artifact size mismatch")
    age = (_utc(now, "now") - _utc(evidence.captured_at, "captured_at")).total_seconds()
    if age < -max_future_skew_seconds:
        raise RestoreEvidenceError("restore evidence timestamp is in the future")
    if max_age_seconds is not None and age > max_age_seconds:
        raise RestoreEvidenceError("restore evidence is older than the allowed age")
    try:
        signature = base64.b64decode(evidence.signature_b64, validate=True)
    except (ValueError, TypeError) as exc:
        raise RestoreEvidenceError("restore evidence signature is not valid base64") from exc
    payload = _payload(evidence)
    if not signature_provider.verify(
        key_id=evidence.signer_key_id, algorithm=evidence.signature_algorithm,
        payload=payload, signature=signature,
    ):
        raise RestoreEvidenceError("restore evidence signature verification failed")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class SignedRestoreVerificationReport:
    evidence_verified: bool
    evidence_sha256: str
    restore_report: RestoreVerificationReport
    verified: bool



@dataclass(frozen=True, slots=True)
class RestoreSnapshotCapture:
    tenant_id: str
    backup_id: str
    captured_at: datetime
    schema: str
    schema_sha256: str
    writes_quiesced: bool
    sequence_quiesced: bool
    table_digests: tuple[SnapshotTableDigest, ...]
    audit_head_sha256: str
    sequence_states: tuple[SequenceState, ...]


def capture_restore_snapshot(
    connection: Any,
    *,
    tenant_id: str,
    backup_id: str,
    tenant_tables: tuple[str, ...] | list[str],
    schema: str = "nexora",
    runtime_role_name: str = "nexora_runtime",
    writes_quiesced: bool,
    sequence_quiesced: bool,
    captured_at: datetime | None = None,
) -> RestoreSnapshotCapture:
    """Capture tenant expectations from an active REPEATABLE READ, READ ONLY session.

    The caller must start the transaction, SET LOCAL ROLE to the runtime role,
    and set the tenant context before calling. Application writes must remain
    quiesced through pg_dump, and sequence writes must also be quiesced because
    sequence values are not MVCC snapshots. These are caller attestations, not
    conditions the database can independently prove.
    """
    if writes_quiesced is not True:
        raise RestoreEvidenceError("application writes must remain quiesced through backup completion")
    if sequence_quiesced is not True:
        raise RestoreEvidenceError("sequence writes must be quiesced during snapshot capture")
    if not isinstance(tenant_id, str) or not tenant_id or tenant_id != tenant_id.strip():
        raise ValueError("tenant_id must be a normalized non-empty string")
    if not isinstance(backup_id, str) or not backup_id or backup_id != backup_id.strip():
        raise ValueError("backup_id must be a normalized non-empty string")
    _identifier(schema, "schema")
    _identifier(runtime_role_name, "runtime_role_name")
    if not isinstance(tenant_tables, (tuple, list)) or not tenant_tables:
        raise ValueError("tenant_tables must be a non-empty tuple or list")
    tables = tuple(_identifier(table, "tenant table") for table in tenant_tables)
    if len(set(tables)) != len(tables):
        raise ValueError("tenant_tables must not contain duplicates")

    isolation = str(connection.execute("SHOW transaction_isolation").fetchone()[0]).lower()
    read_only = str(connection.execute("SHOW transaction_read_only").fetchone()[0]).lower()
    current_role = connection.execute("SELECT current_user").fetchone()[0]
    current_tenant = connection.execute(
        "SELECT current_setting('nexora.tenant_id', true)"
    ).fetchone()[0]
    if isolation != "repeatable read":
        raise RestoreEvidenceError("snapshot capture requires REPEATABLE READ isolation")
    if read_only not in ("on", "true"):
        raise RestoreEvidenceError("snapshot capture requires a READ ONLY transaction")
    if current_role != runtime_role_name:
        raise RestoreEvidenceError("snapshot capture must run as the configured runtime role")
    if current_tenant != tenant_id:
        raise RestoreEvidenceError("snapshot capture tenant context does not match tenant_id")

    table_digests = []
    for table in sorted(tables):
        digest = tenant_table_digest(
            connection, tenant_id=tenant_id, table=table, schema=schema
        )
        table_digests.append(
            SnapshotTableDigest(table_name=table, row_count=digest.row_count, sha256=digest.sha256)
        )

    sequence_states = capture_sequence_states(connection, schema=schema)
    audit_report = verify_restored_database(
        connection,
        tenant_id=tenant_id,
        expected_table_counts={},
        schema=schema,
        expected_tenant_tables=tables,
        runtime_role_name=runtime_role_name,
    )
    if not audit_report.verified:
        raise RestoreEvidenceError(
            "source snapshot failed pre-capture verification: " + "; ".join(audit_report.issues)
        )
    timestamp = _utc(captured_at or datetime.now(timezone.utc), "captured_at")
    return RestoreSnapshotCapture(
        tenant_id=tenant_id,
        backup_id=backup_id,
        captured_at=timestamp,
        schema=schema,
        schema_sha256=audit_report.schema_sha256,
        writes_quiesced=True, sequence_quiesced=True,
        table_digests=tuple(table_digests),
        audit_head_sha256=audit_report.audit_head_sha256,
        sequence_states=sequence_states,
    )


def sign_restore_snapshot_capture(
    capture: RestoreSnapshotCapture,
    *,
    encrypted_sha256: str,
    encrypted_bytes: int,
    signature_algorithm: str,
    signer_key_id: str,
    signature_provider: SnapshotSignatureProvider,
) -> RestoreSnapshotEvidence:
    """Bind the completed encrypted artifact receipt to a previously captured DB snapshot."""
    if not isinstance(capture, RestoreSnapshotCapture):
        raise TypeError("capture must be RestoreSnapshotCapture")
    return create_restore_snapshot_evidence(
        tenant_id=capture.tenant_id,
        backup_id=capture.backup_id,
        captured_at=capture.captured_at,
        schema=capture.schema,
        schema_sha256=capture.schema_sha256,
        encrypted_sha256=encrypted_sha256,
        encrypted_bytes=encrypted_bytes,
        writes_quiesced=capture.writes_quiesced,
        sequence_quiesced=capture.sequence_quiesced,
        table_digests=capture.table_digests,
        audit_head_sha256=capture.audit_head_sha256,
        sequence_states=capture.sequence_states,
        signature_algorithm=signature_algorithm,
        signer_key_id=signer_key_id,
        signature_provider=signature_provider,
    )

def verify_restore_from_evidence(
    connection: Any,
    evidence: RestoreSnapshotEvidence,
    *,
    signature_provider: SnapshotSignatureProvider,
    expected_tenant_id: str,
    expected_backup_id: str,
    expected_encrypted_sha256: str,
    expected_encrypted_bytes: int,
    now: datetime,
    max_age_seconds: int | None = None,
    expected_tenant_tables: tuple[str, ...] | list[str] | None = None,
) -> SignedRestoreVerificationReport:
    """Verify signed pre-backup evidence, then reconcile the restored database."""
    evidence_hash = verify_restore_snapshot_evidence(
        evidence, signature_provider=signature_provider,
        expected_tenant_id=expected_tenant_id, expected_backup_id=expected_backup_id,
        expected_encrypted_sha256=expected_encrypted_sha256,
        expected_encrypted_bytes=expected_encrypted_bytes, now=now,
        max_age_seconds=max_age_seconds,
    )
    table_counts = {item.table_name: item.row_count for item in evidence.table_digests}
    table_expectations = {
        item.table_name: TableDigestExpectation(row_count=item.row_count, sha256=item.sha256)
        for item in evidence.table_digests
    }
    report = verify_restored_database(
        connection, tenant_id=evidence.tenant_id, expected_table_counts=table_counts,
        schema=evidence.schema, expected_schema_sha256=evidence.schema_sha256,
        expected_audit_head_sha256=evidence.audit_head_sha256,
        expected_table_digests=table_expectations,
        expected_sequence_states=evidence.sequence_states,
        expected_tenant_tables=expected_tenant_tables,
    )
    return SignedRestoreVerificationReport(
        evidence_verified=True, evidence_sha256=evidence_hash,
        restore_report=report, verified=report.verified,
    )
