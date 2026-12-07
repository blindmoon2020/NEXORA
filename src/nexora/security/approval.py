"""Provider-neutral, signed human-approval verification contracts.

Approval evidence is not trusted because it is represented by a Python object.
A deployment adapter must verify its signature against a managed signing key and
consume its nonce in durable, tenant-scoped storage before any sensitive action.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Protocol
import re


_HASH = re.compile(r"^[0-9a-f]{64}$")


class ApprovalDenied(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class ApprovalEvidence:
    approval_id: str
    tenant_id: str
    approver_subject: str
    initiator_subject: str
    decision_sha256: str
    action_scope: str
    reason: str
    issued_at: int
    expires_at: int
    mfa_authenticated_at: int
    nonce: str
    signature: bytes


class ApprovalSignatureVerifier(Protocol):
    def verify(self, evidence: ApprovalEvidence) -> bool:
        """Verify canonical evidence signature using a trusted managed public key."""


class ApprovalReplayStore(Protocol):
    def consume_once(self, *, tenant_id: str, nonce: str, expires_at: int, now_ts: int) -> bool:
        """Atomically consume nonce; return False if it was already consumed."""


def authorize_sensitive_action(
    evidence: ApprovalEvidence,
    *,
    verifier: ApprovalSignatureVerifier,
    replay_store: ApprovalReplayStore,
    tenant_id: str,
    initiator_subject: str,
    decision_sha256: str,
    action_scope: str,
    now_ts: int,
    maximum_mfa_age_seconds: int = 300,
) -> None:
    if not isinstance(evidence, ApprovalEvidence):
        raise ApprovalDenied("authenticated approval evidence is required")
    for name, value in (("tenant_id", tenant_id), ("initiator_subject", initiator_subject),
                        ("action_scope", action_scope)):
        if not isinstance(value, str) or not value.strip():
            raise ApprovalDenied(f"{name} is required")
    if not isinstance(decision_sha256, str) or not _HASH.fullmatch(decision_sha256):
        raise ApprovalDenied("decision hash must be a SHA-256 hex digest")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    if isinstance(maximum_mfa_age_seconds, bool) or not isinstance(maximum_mfa_age_seconds, int) or maximum_mfa_age_seconds < 0:
        raise ValueError("maximum_mfa_age_seconds must be a non-negative integer")
    required_strings = (
        evidence.approval_id, evidence.tenant_id, evidence.approver_subject,
        evidence.initiator_subject, evidence.action_scope, evidence.reason,
        evidence.nonce,
    )
    if any(not isinstance(value, str) or not value.strip() for value in required_strings):
        raise ApprovalDenied("approval identity, scope, reason and nonce are required")
    if not isinstance(evidence.signature, bytes) or not evidence.signature:
        raise ApprovalDenied("signed approval evidence is required")
    if evidence.tenant_id != tenant_id or evidence.initiator_subject != initiator_subject:
        raise ApprovalDenied("approval tenant or initiator mismatch")
    if evidence.approver_subject == initiator_subject:
        raise ApprovalDenied("separation of duties: initiator cannot approve own action")
    if evidence.decision_sha256 != decision_sha256 or evidence.action_scope != action_scope:
        raise ApprovalDenied("approval does not cover this decision and action")
    for value in (evidence.issued_at, evidence.expires_at, evidence.mfa_authenticated_at):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ApprovalDenied("approval timestamps are invalid")
    if evidence.issued_at > now_ts or evidence.expires_at <= now_ts or evidence.expires_at <= evidence.issued_at:
        raise ApprovalDenied("approval is not currently valid")
    if evidence.mfa_authenticated_at > now_ts or now_ts - evidence.mfa_authenticated_at > maximum_mfa_age_seconds:
        raise ApprovalDenied("recent MFA authentication is required")
    try:
        valid_signature = verifier.verify(evidence)
    except Exception as exc:
        raise ApprovalDenied("approval signature verification failed") from exc
    if valid_signature is not True:
        raise ApprovalDenied("approval signature is invalid")
    if replay_store.consume_once(
        tenant_id=tenant_id, nonce=evidence.nonce,
        expires_at=evidence.expires_at, now_ts=now_ts
    ) is not True:
        raise ApprovalDenied("approval nonce has already been consumed")



class SQLiteApprovalReplayStore:
    """Durable, tenant-scoped nonce consumption for controlled deployments.

    The SQLite file must be placed on protected storage. Production deployments
    should use a managed transactional database with encryption and backup controls.
    """

    def __init__(self, path: str | Path):
        self.path = str(path)
        with sqlite3.connect(self.path, timeout=10) as db:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """CREATE TABLE IF NOT EXISTS approval_nonces (
                    tenant_id TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    consumed_at INTEGER NOT NULL,
                    PRIMARY KEY (tenant_id, nonce)
                )"""
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def consume_once(self, *, tenant_id: str, nonce: str, expires_at: int, now_ts: int) -> bool:
        for name, value in (("tenant_id", tenant_id), ("nonce", nonce)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        for name, value in (("expires_at", expires_at), ("now_ts", now_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if expires_at <= now_ts:
            return False
        with self._connect() as db:
            db.execute("DELETE FROM approval_nonces WHERE expires_at <= ?", (now_ts,))
            try:
                db.execute(
                    "INSERT INTO approval_nonces(tenant_id, nonce, expires_at, consumed_at) VALUES(?,?,?,?)",
                    (tenant_id, nonce, expires_at, now_ts),
                )
            except sqlite3.IntegrityError:
                return False
        return True
