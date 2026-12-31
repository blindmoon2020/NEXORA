"""PostgreSQL-backed, transaction-scoped data-rights trust registry.

The caller MUST keep the supplied connection transaction open until the
protected storage operation has completed. PostgreSQL holds SHARE locks on the
active approval and trust key until that transaction ends.
"""
from __future__ import annotations

from nexora.data.public_series_rights import PublicSeriesRightsManifest
from nexora.data.rights_attestation import (
    ActiveRightsApproval,
    RightsApprovalAttestation,
    RightsAttestationError,
    RightsTrustKey,
    rights_manifest_sha256,
    verify_rights_approval,
)


class _LockedRegistry:
    """One-approval view over rows already locked by PostgreSQL."""

    def __init__(self, key: RightsTrustKey, approval: ActiveRightsApproval, identity):
        self._key = key
        self._approval = approval
        self._identity = identity

    def get_key(self, key_id: str):
        return self._key if key_id == self._key.key_id else None

    def get_active_approval(self, provider_id: str, dataset_id: str, series_key: str):
        return self._approval if (provider_id, dataset_id, series_key) == self._identity else None

    def is_approval_revoked(self, approval_id: str) -> bool:
        return approval_id != self._approval.approval_id


class PostgresRightsTrustRegistry:
    """Verify a durable approval on the caller's existing PostgreSQL transaction."""

    _LOCK_SQL = """SELECT approval_id,revision,manifest_sha256,key_id,public_key,
                          signing_payload,signature,reviewer_id,reviewer_organization,
                          reviewer_role,review_reference,issued_at_ts,key_valid_from_ts,
                          key_valid_until_ts,authorized_roles,independent_reviewer
                     FROM nexora_private.lock_active_rights_approval(
                          %s,%s,%s,%s,%s,%s)"""

    def authorize(
        self,
        connection,
        manifest: PublicSeriesRightsManifest,
        attestation: RightsApprovalAttestation,
        *,
        territory: str,
        now_ts: int,
    ) -> None:
        if not callable(getattr(connection, "execute", None)):
            raise TypeError("an active PostgreSQL transaction connection is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("manifest must be PublicSeriesRightsManifest")
        if not isinstance(attestation, RightsApprovalAttestation):
            raise RightsAttestationError("rights_attestation_missing")
        if not isinstance(territory, str) or territory not in manifest.allowed_territories:
            raise RightsAttestationError("territory_not_licensed")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative Unix timestamp")

        row = connection.execute(
            self._LOCK_SQL,
            (
                manifest.provider_id, manifest.dataset_id, manifest.series_key,
                territory, rights_manifest_sha256(manifest), now_ts,
            ),
        ).fetchone()
        if row is None:
            raise RightsAttestationError("rights_approval_not_active_or_revoked")

        (
            approval_id, revision, manifest_hash, key_id, public_key,
            signing_payload, signature, reviewer_id, organization, reviewer_role,
            review_reference, issued_at_ts, key_valid_from_ts, key_valid_until_ts,
            authorized_roles, independent_reviewer,
        ) = row
        if (
            approval_id != attestation.approval_id
            or revision != attestation.revision
            or str(manifest_hash).strip() != attestation.manifest_sha256
            or key_id != attestation.key_id
            or bytes(signing_payload) != attestation.signing_payload()
            or bytes(signature) != attestation.signature
            or reviewer_id != attestation.reviewer_id
            or organization != attestation.reviewer_organization
            or reviewer_role != attestation.reviewer_role
            or review_reference != attestation.review_reference
            or issued_at_ts != attestation.issued_at_ts
        ):
            raise RightsAttestationError("rights_database_attestation_mismatch")

        key = RightsTrustKey(
            key_id=key_id,
            public_key=bytes(public_key),
            reviewer_id=reviewer_id,
            organization=organization,
            authorized_roles=frozenset(authorized_roles),
            valid_from_ts=int(key_valid_from_ts),
            valid_until_ts=int(key_valid_until_ts),
            independent_reviewer=independent_reviewer,
        )
        active = ActiveRightsApproval(
            approval_id=approval_id,
            revision=int(revision),
            manifest_sha256=str(manifest_hash).strip(),
        )
        registry = _LockedRegistry(
            key, active, (manifest.provider_id, manifest.dataset_id, manifest.series_key)
        )
        verify_rights_approval(manifest, attestation, registry, now_ts=now_ts)
