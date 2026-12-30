from __future__ import annotations

from dataclasses import replace

import pytest

from nexora.data.entitlements import DataUsePurpose
from nexora.data.public_series_rights import (
    PublicSeriesRightsManifest,
    RightsDecision,
    authorize_authenticated_public_series_use,
)
from nexora.data.rights_attestation import (
    ActiveRightsApproval,
    RightsAttestationError,
    RightsTrustKey,
    RightsTrustRegistry,
    rights_manifest_sha256,
    verify_rights_approval,
)
from rights_attestation_support import resign_attestation, signed_fixture


def manifest(**overrides):
    values = dict(
        provider_id="synthetic-provider",
        dataset_id="SYNTHETIC_DATASET",
        series_key="DE.TEST.SERIES",
        source_owner="Synthetic Data Owner",
        source_url="https://data.example.test/series",
        terms_url="https://data.example.test/terms",
        licence_id="SYNTHETIC-TEST-LICENCE",
        licence_version="test-v1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Synthetic fixture only.",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=100,
        valid_until_ts=1000,
        revalidate_at_ts=900,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
        storage_retention_until_ts=800,
    )
    values.update(overrides)
    return PublicSeriesRightsManifest(**values)


def authorize(item, attestation, registry, **overrides):
    args = dict(
        attestation=attestation,
        trust_registry=registry,
        provider_id=item.provider_id,
        dataset_id=item.dataset_id,
        series_key=item.series_key,
        territory="DE",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=300,
    )
    args.update(overrides)
    return authorize_authenticated_public_series_use(item, **args)


def test_valid_synthetic_ed25519_approval_allows_only_exact_scoped_request():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    verify_rights_approval(item, attestation, registry, now_ts=300)
    result = authorize(item, attestation, registry)
    assert (result.allowed, result.reason) == (True, "public_series_use_authorized")


def test_missing_attestation_or_registry_fails_closed():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    assert authorize(item, None, registry).reason == "rights_attestation_missing"
    assert authorize(item, attestation, None).reason == "rights_trust_registry_missing"


def test_invalid_ed25519_signature_is_denied():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    tampered = replace(attestation, signature=b"z" * 64)
    with pytest.raises(RightsAttestationError, match="rights_signature_invalid"):
        verify_rights_approval(item, tampered, registry, now_ts=300)


def test_changed_terms_or_metadata_hash_is_denied():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    changed = replace(item, terms_sha256="f" * 64)
    with pytest.raises(RightsAttestationError, match="rights_manifest_hash_mismatch"):
        verify_rights_approval(changed, attestation, registry, now_ts=300)


def test_expired_manifest_and_revalidation_deadline_are_denied():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    assert authorize(item, attestation, registry, now_ts=1000).reason == "rights_outside_validity_window"
    assert authorize(item, attestation, registry, now_ts=900).reason == "rights_revalidation_due"


def test_superseded_approval_revision_cannot_be_replayed():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    digest = rights_manifest_sha256(item)
    registry.activate_approval(
        item.provider_id, item.dataset_id, item.series_key,
        ActiveRightsApproval("synthetic-approval-2", 2, digest),
    )
    with pytest.raises(RightsAttestationError, match="rights_approval_replayed_or_superseded"):
        verify_rights_approval(item, attestation, registry, now_ts=300)


def test_revoked_approval_is_denied():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    registry.revoke_approval(attestation.approval_id)
    with pytest.raises(RightsAttestationError, match="rights_approval_revoked"):
        verify_rights_approval(item, attestation, registry, now_ts=300)


def test_revoked_signing_key_is_denied_even_for_previously_valid_signature():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    registry.revoke_key(attestation.key_id, revoked_at_ts=250)
    with pytest.raises(RightsAttestationError, match="rights_signing_key_revoked"):
        verify_rights_approval(item, attestation, registry, now_ts=300)


def test_reviewer_identity_role_and_conflict_must_match_trust_registry():
    item = manifest()
    attestation, registry, private_key = signed_fixture(item)
    wrong_role = resign_attestation(attestation, private_key, reviewer_role="adapter_author")
    with pytest.raises(RightsAttestationError, match="reviewer_role_not_authorized"):
        verify_rights_approval(item, wrong_role, registry, now_ts=300)
    conflict = resign_attestation(
        attestation, private_key, conflict_of_interest_declared=True
    )
    with pytest.raises(RightsAttestationError, match="reviewer_conflict_of_interest"):
        verify_rights_approval(item, conflict, registry, now_ts=300)


def test_unknown_key_and_non_independent_reviewer_are_denied():
    item = manifest()
    attestation, registry, _ = signed_fixture(item)
    registry._keys.clear()
    with pytest.raises(RightsAttestationError, match="rights_signing_key_unknown"):
        verify_rights_approval(item, attestation, registry, now_ts=300)


def test_approval_revision_cannot_be_downgraded_or_reactivated_after_revocation():
    item = manifest()
    attestation, registry, _ = signed_fixture(item, revision=2)
    digest = rights_manifest_sha256(item)
    with pytest.raises(ValueError, match="revision must increase"):
        registry.activate_approval(
            item.provider_id, item.dataset_id, item.series_key,
            ActiveRightsApproval("old-revision", 1, digest),
        )
    registry.revoke_approval(attestation.approval_id)
    with pytest.raises(ValueError, match="cannot be reactivated"):
        registry.activate_approval(
            item.provider_id, item.dataset_id, item.series_key,
            ActiveRightsApproval(attestation.approval_id, 3, digest),
        )
