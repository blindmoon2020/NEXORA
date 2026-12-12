"""Machine-readable restore verification artifacts and fail-closed promotion decisions."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from nexora.security.restore_evidence import SignedRestoreVerificationReport


class RestorePromotionBlocked(RuntimeError):
    """Raised when restore evidence is insufficient to allow promotion."""


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("decided_at must be timezone-aware")
    return value.astimezone(timezone.utc)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class RestorePromotionDecision:
    allowed: bool
    reasons: tuple[str, ...]
    report_sha256: str
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class RestoreVerificationArtifact:
    content: bytes
    report_sha256: str
    artifact_sha256: str
    decision: RestorePromotionDecision


def _report_payload(
    report: SignedRestoreVerificationReport, *, generated_at: datetime
) -> dict[str, Any]:
    restored = report.restore_report
    return {
        "report_version": 1,
        "generated_at": _utc(generated_at).isoformat(),
        "evidence_verified": report.evidence_verified,
        "evidence_sha256": report.evidence_sha256,
        "verified": report.verified,
        "restore": {
            "tenant_id": restored.tenant_id,
            "schema": restored.schema,
            "schema_sha256": restored.schema_sha256,
            "table_row_counts": dict(sorted(restored.table_row_counts.items())),
            "table_sha256": dict(sorted(restored.table_sha256.items())),
            "sequence_states": [
                {
                    "schema": item.schema,
                    "sequence_name": item.sequence_name,
                    "last_value": item.last_value,
                    "is_called": item.is_called,
                    "start_value": item.start_value,
                    "increment_by": item.increment_by,
                    "max_value": item.max_value,
                    "min_value": item.min_value,
                    "cache_size": item.cache_size,
                    "cycle": item.cycle,
                }
                for item in sorted(restored.sequence_states, key=lambda item: item.sequence_name)
            ],
            "runtime_role_verified": restored.runtime_role_verified,
            "audit_entries": restored.audit_entries,
            "audit_head_sha256": restored.audit_head_sha256,
            "issues": list(restored.issues),
            "verified": restored.verified,
        },
    }


def create_restore_verification_artifact(
    report: SignedRestoreVerificationReport, *, decided_at: datetime
) -> RestoreVerificationArtifact:
    """Create canonical report bytes and an explicit allow/block promotion decision."""
    if not isinstance(report, SignedRestoreVerificationReport):
        raise TypeError("report must be SignedRestoreVerificationReport")
    timestamp = _utc(decided_at)
    report_bytes = _canonical(_report_payload(report, generated_at=timestamp))
    report_hash = hashlib.sha256(report_bytes).hexdigest()

    reasons: list[str] = []
    if not report.evidence_verified:
        reasons.append("signed restore evidence was not verified")
    if not report.restore_report.verified:
        reasons.append("restored database reconciliation did not pass")
    if report.restore_report.issues:
        reasons.append("restore verification report contains unresolved issues")
    if not report.verified:
        reasons.append("overall restore verification is not successful")
    if report.verified != report.restore_report.verified:
        reasons.append("overall and database verification states are inconsistent")

    decision = RestorePromotionDecision(
        allowed=not reasons,
        reasons=tuple(reasons),
        report_sha256=report_hash,
        decided_at=timestamp,
    )
    artifact_bytes = _canonical({
        "report": json.loads(report_bytes.decode("utf-8")),
        "promotion_decision": {
            "allowed": decision.allowed,
            "reasons": list(decision.reasons),
            "report_sha256": decision.report_sha256,
            "decided_at": decision.decided_at.isoformat(),
        },
    })
    return RestoreVerificationArtifact(
        content=artifact_bytes,
        report_sha256=report_hash,
        artifact_sha256=hashlib.sha256(artifact_bytes).hexdigest(),
        decision=decision,
    )


def _validate_artifact(artifact: RestoreVerificationArtifact) -> None:
    if not isinstance(artifact, RestoreVerificationArtifact):
        raise TypeError("artifact must be RestoreVerificationArtifact")
    if not isinstance(artifact.content, bytes):
        raise ValueError("restore verification artifact content must be bytes")
    if not isinstance(artifact.decision, RestorePromotionDecision):
        raise ValueError("restore verification artifact decision is invalid")
    if hashlib.sha256(artifact.content).hexdigest() != artifact.artifact_sha256:
        raise ValueError("restore verification artifact digest mismatch")
    try:
        decoded = json.loads(artifact.content.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("restore verification artifact root must be an object")
        report_payload = decoded["report"]
        decision_payload = decoded["promotion_decision"]
        if not isinstance(report_payload, dict) or not isinstance(decision_payload, dict):
            raise ValueError("restore verification report and decision must be objects")
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("restore verification artifact is not valid report JSON") from exc
    if hashlib.sha256(_canonical(report_payload)).hexdigest() != artifact.report_sha256:
        raise ValueError("restore verification report digest mismatch")
    if (
        decision_payload.get("allowed") is not artifact.decision.allowed
        or tuple(decision_payload.get("reasons", ())) != artifact.decision.reasons
        or decision_payload.get("report_sha256") != artifact.decision.report_sha256
        or decision_payload.get("decided_at") != artifact.decision.decided_at.isoformat()
        or artifact.decision.report_sha256 != artifact.report_sha256
    ):
        raise ValueError("restore promotion decision does not match artifact content")


def require_restore_promotion_allowed(
    artifact: RestoreVerificationArtifact,
) -> RestorePromotionDecision:
    """Fail closed unless signed evidence and every restore check passed."""
    try:
        _validate_artifact(artifact)
    except ValueError as exc:
        raise RestorePromotionBlocked("restore report artifact integrity failure") from exc
    if not artifact.decision.allowed:
        raise RestorePromotionBlocked(
            "restore promotion blocked: " + "; ".join(artifact.decision.reasons)
        )
    return artifact.decision


def _fsync_directory(directory: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(directory, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_restore_verification_artifact(
    destination: str | Path, artifact: RestoreVerificationArtifact
) -> Path:
    """Persist a report with mode 0600 and same-directory no-replace atomic publication."""
    _validate_artifact(artifact)
    dst = Path(destination)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{dst.name}.", suffix=".restore-report-tmp", dir=dst.parent
    )
    temp = Path(temp_name)
    open_fd = fd
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            open_fd = -1
            stream.write(artifact.content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, dst)
        temp.unlink()
        _fsync_directory(dst.parent)
    except Exception:
        if open_fd >= 0:
            try:
                os.close(open_fd)
            except OSError:
                pass
        temp.unlink(missing_ok=True)
        raise
    return dst
