"""Synthetic Ed25519 fixtures. Never represents a real reviewer or licence approval."""
from __future__ import annotations

from dataclasses import replace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nexora.data.rights_attestation import (
    ActiveRightsApproval,
    RightsApprovalAttestation,
    RightsTrustKey,
    RightsTrustRegistry,
    rights_manifest_sha256,
)


def signed_fixture(manifest, *, approval_id="synthetic-approval-1", revision=1,
                   key_id="synthetic-review-key", issued_at_ts=200,
                   key_valid_from_ts=0, key_valid_until_ts=10_000):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    registry = RightsTrustRegistry()
    registry.add_key(RightsTrustKey(
        key_id=key_id,
        public_key=public_key,
        reviewer_id="synthetic-independent-reviewer",
        organization="NEXORA TEST FIXTURE — NOT A REAL REVIEW BODY",
        authorized_roles=frozenset({"data_rights_reviewer", "data_rights:approve"}),
        valid_from_ts=key_valid_from_ts,
        valid_until_ts=key_valid_until_ts,
        independent_reviewer=True,
    ))
    digest = rights_manifest_sha256(manifest)
    unsigned = RightsApprovalAttestation(
        approval_id=approval_id,
        revision=revision,
        manifest_sha256=digest,
        reviewer_id="synthetic-independent-reviewer",
        reviewer_organization="NEXORA TEST FIXTURE — NOT A REAL REVIEW BODY",
        reviewer_role="data_rights_reviewer",
        review_reference="SYNTHETIC-TEST-ONLY",
        conflict_of_interest_declared=False,
        issued_at_ts=issued_at_ts,
        key_id=key_id,
        signature=b"\x00" * 64,
    )
    attestation = replace(unsigned, signature=private_key.sign(unsigned.signing_payload()))
    registry.activate_approval(
        manifest.provider_id, manifest.dataset_id, manifest.series_key,
        ActiveRightsApproval(approval_id, revision, digest),
    )
    return attestation, registry, private_key


def resign_attestation(attestation, private_key, **changes):
    unsigned = replace(attestation, signature=b"\x00" * 64, **changes)
    return replace(unsigned, signature=private_key.sign(unsigned.signing_payload()))
