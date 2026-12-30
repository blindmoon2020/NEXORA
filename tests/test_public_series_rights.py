from __future__ import annotations

import pytest

from nexora.data.entitlements import DataUsePurpose
from nexora.data.public_series_rights import (
    PublicSeriesRightsManifest,
    RightsDecision,
    authorize_public_series_use,
)


def manifest(**overrides):
    values = dict(
        provider_id="oecd-statistics",
        dataset_id="MEI_CLI",
        series_key="DEU.LI...AA...H",
        source_owner="OECD",
        source_url="https://sdmx.oecd.org/public/rest/v1/data/MEI_CLI",
        terms_url="https://www.oecd.org/en/about/terms-conditions.html",
        licence_id="OECD-Data-Terms",
        licence_version="2026-12-28",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Source: OECD, dataset MEI_CLI, accessed 2026-12-28.",
        allowed_territories=frozenset({"DE", "FR"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.PORTFOLIO_ANALYSIS}),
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


def authorize(item, **overrides):
    args = dict(
        provider_id="oecd-statistics",
        dataset_id="MEI_CLI",
        series_key="DEU.LI...AA...H",
        territory="DE",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=200,
    )
    args.update(overrides)
    return authorize_public_series_use(item, **args)


def test_exact_approved_series_and_research_storage_are_authorized():
    result = authorize(manifest())
    assert (result.allowed, result.reason) == (True, "public_series_use_authorized")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider_id", "other-provider"),
        ("dataset_id", "other-dataset"),
        ("series_key", "other-series"),
    ],
)
def test_provider_dataset_and_series_must_match_exactly(field, value):
    assert authorize(manifest(), **{field: value}).reason == "series_identity_mismatch"


def test_public_access_without_approved_rights_review_is_denied():
    assert authorize(manifest(decision=RightsDecision.CONDITIONAL)).reason == "rights_review_not_approved"
    assert authorize(manifest(decision=RightsDecision.REJECTED)).reason == "rights_review_not_approved"


def test_unverified_third_party_rights_are_denied():
    assert authorize(manifest(third_party_rights_verified=False)).reason == "third_party_rights_unverified"


def test_territory_and_revalidation_deadline_are_enforced():
    assert authorize(manifest(), territory="US").reason == "territory_not_licensed"
    assert authorize(manifest(), now_ts=900).reason == "rights_revalidation_due"
    assert authorize(manifest(), now_ts=1000).reason == "rights_outside_validity_window"


def test_storage_display_redistribution_and_external_ai_are_separate_rights():
    assert authorize(manifest(allow_storage=False)).reason == "storage_right_missing"
    display = manifest(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.DISPLAY}),
        allow_display=False,
    )
    assert authorize(display, purpose=DataUsePurpose.DISPLAY, will_store=False).reason == "display_right_missing"
    redistribution = manifest(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.REDISTRIBUTION}),
        allow_redistribution=False,
    )
    assert authorize(redistribution, purpose=DataUsePurpose.REDISTRIBUTION, will_store=False).reason == "redistribution_right_missing"
    external_ai = manifest(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.EXTERNAL_AI}),
        allow_external_ai=False,
    )
    assert authorize(external_ai, purpose=DataUsePurpose.EXTERNAL_AI, will_store=False).reason == "external_ai_right_missing"


def test_invalid_rights_evidence_and_urls_are_rejected():
    with pytest.raises(ValueError, match="SHA-256"):
        manifest(terms_sha256="not-a-digest")
    with pytest.raises(ValueError, match="HTTPS"):
        manifest(terms_url="http://example.org/terms")
    with pytest.raises(ValueError, match="revalidate_at_ts"):
        manifest(revalidate_at_ts=1000)
