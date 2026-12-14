from __future__ import annotations

import pytest

from nexora.data.entitlements import (
    DataEntitlement,
    DataUsePurpose,
    EntitlementStatus,
    evaluate_data_entitlement,
)


def entitlement(**overrides):
    values = dict(
        tenant_id="tenant-1",
        provider_id="ecb-statistics",
        territory_code="DE",
        instrument_scope=frozenset({"D.USD.EUR.SP00.A"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=100,
        valid_until_ts=500,
        retention_until_ts=400,
        agreement_hash="b" * 64,
        status=EntitlementStatus.ACTIVE,
        allow_storage=False,
        allow_display=False,
        allow_redistribution=False,
        allow_external_ai=False,
    )
    values.update(overrides)
    return DataEntitlement(**values)


def decide(item, *, purpose=DataUsePurpose.RESEARCH, now=200, store=False):
    return evaluate_data_entitlement(
        item,
        tenant_id="tenant-1",
        provider_id="ecb-statistics",
        instrument="D.USD.EUR.SP00.A",
        purpose=purpose,
        now_ts=now,
        will_store=store,
    )


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (EntitlementStatus.SUSPENDED, "entitlement_not_active"),
        (EntitlementStatus.EXPIRED, "entitlement_not_active"),
        (EntitlementStatus.REVOKED, "entitlement_not_active"),
    ],
)
def test_non_active_entitlement_statuses_are_denied(status, reason):
    decision = decide(entitlement(status=status))
    assert decision.allowed is False
    assert decision.reason == reason


def test_display_requires_both_purpose_scope_and_explicit_display_right():
    purpose_only = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.DISPLAY})
    )
    denied = decide(purpose_only, purpose=DataUsePurpose.DISPLAY)
    assert (denied.allowed, denied.reason) == (False, "display_right_missing")

    explicitly_allowed = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.DISPLAY}),
        allow_display=True,
    )
    allowed = decide(explicitly_allowed, purpose=DataUsePurpose.DISPLAY)
    assert (allowed.allowed, allowed.reason) == (True, "licensed_use_authorized")


def test_redistribution_requires_both_purpose_scope_and_explicit_right():
    purpose_only = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.REDISTRIBUTION})
    )
    denied = decide(purpose_only, purpose=DataUsePurpose.REDISTRIBUTION)
    assert (denied.allowed, denied.reason) == (False, "redistribution_right_missing")

    explicitly_allowed = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.REDISTRIBUTION}),
        allow_redistribution=True,
    )
    allowed = decide(explicitly_allowed, purpose=DataUsePurpose.REDISTRIBUTION)
    assert (allowed.allowed, allowed.reason) == (True, "licensed_use_authorized")


def test_external_ai_requires_both_scope_and_explicit_right():
    purpose_only = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.EXTERNAL_AI})
    )
    denied = decide(purpose_only, purpose=DataUsePurpose.EXTERNAL_AI)
    assert (denied.allowed, denied.reason) == (False, "external_ai_right_missing")

    explicitly_allowed = entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.EXTERNAL_AI}),
        allow_external_ai=True,
    )
    allowed = decide(explicitly_allowed, purpose=DataUsePurpose.EXTERNAL_AI)
    assert (allowed.allowed, allowed.reason) == (True, "licensed_use_authorized")


def test_entitlement_validity_uses_inclusive_start_and_exclusive_end():
    assert decide(entitlement(), now=100).allowed is True
    end = decide(entitlement(), now=500)
    assert (end.allowed, end.reason) == (False, "entitlement_outside_validity_window")


def test_storage_requires_separate_permission_even_when_research_is_allowed():
    denied = decide(entitlement(), purpose=DataUsePurpose.RESEARCH, store=True)
    assert (denied.allowed, denied.reason) == (False, "storage_right_missing")
