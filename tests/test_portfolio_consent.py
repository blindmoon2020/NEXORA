from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import pytest

from nexora.portfolio.consent import (
    ConsentDecision,
    ConsentPurpose,
    PostgresConsentStore,
    SuitabilityPolicyReference,
)
from nexora.security.approval import ApprovalDenied
from nexora.storage.postgres import PostgresTenantDatabase


@dataclass
class Principal:
    tenant_id: str = "tenant-a"
    subject: str = "investor-1"
    scopes: frozenset[str] = frozenset({"investor_consent:record", "investor_consent:read"})


class FakeCursor:
    def __init__(self, row=None):
        self.row = row
        self.calls = []
        self.last_query = ""

    def execute(self, query, params=()):
        self.calls.append((query, params))
        self.last_query = query
        return self

    def fetchone(self):
        if "clock_timestamp()" in self.last_query:
            return (datetime.fromtimestamp(1500, tz=timezone.utc),)
        return self.row


class FakePolicyRegistry:
    def __init__(self, version="suitability-2026-12-23-v1", digest="a" * 64, approved=True):
        self.version = version
        self.digest = digest
        self.approved = approved

    def resolve(self, *, purpose, version):
        if version != self.version:
            return None
        return SuitabilityPolicyReference(purpose, self.version, self.digest, self.approved)


class FakeDatabase(PostgresTenantDatabase):
    def __init__(self, latest=None, principal=None):
        self.cursor = FakeCursor(latest)
        self.principal = principal or Principal()

    @contextmanager
    def tenant_transaction(self, **kwargs):
        yield self.cursor, self.principal


def make_store(latest=None, principal=None, registry=None):
    return PostgresConsentStore(
        FakeDatabase(latest, principal),
        policy_registry=registry or FakePolicyRegistry(),
    )


def kwargs(**overrides):
    values = dict(
        bearer_token="opaque-token",
        tenant_id="tenant-a",
        subject_id="investor-1",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        decision=ConsentDecision.GRANTED,
        policy_version="suitability-2026-12-23-v1",
        policy_sha256="a" * 64,
        locale="en-GB",
        capture_method="web",
        expires_at_ts=2000,
        correlation_id="consent-test-1",
        now_ts=1000,
    )
    values.update(overrides)
    return values


def test_grant_records_append_only_event_and_audit_in_same_transaction():
    database = FakeDatabase()
    store = PostgresConsentStore(database, policy_registry=FakePolicyRegistry())
    event_id = store.record(**kwargs())
    assert isinstance(event_id, UUID)
    inserts = [call for call in database.cursor.calls if "INSERT INTO" in call[0]]
    assert len(inserts) == 2
    assert "investor_consent_events" in inserts[0][0]
    assert "audit_events" in inserts[1][0]
    assert inserts[0][1][0] == "tenant-a"
    assert inserts[0][1][2] == "investor-1"
    assert len(inserts[0][1][7]) == 64


def test_withdrawal_requires_prior_grant():
    with pytest.raises(ApprovalDenied):
        make_store().record(**kwargs(decision=ConsentDecision.WITHDRAWN))


def test_withdrawal_appends_event_after_grant():
    database = FakeDatabase(latest=("granted", "suitability-2026-12-23-v1", "a" * 64))
    event_id = PostgresConsentStore(database, policy_registry=FakePolicyRegistry()).record(
        **kwargs(decision=ConsentDecision.WITHDRAWN)
    )
    assert isinstance(event_id, UUID)
    assert any("decision" in query for query, _ in database.cursor.calls)


@pytest.mark.parametrize("changes", [
    {"tenant_id": "tenant-b"},
    {"subject_id": "another-investor"},
])

def test_withdrawal_remains_available_when_policy_is_retired_or_unapproved():
    database = FakeDatabase(
        latest=("granted", "suitability-2026-12-23-v1", "a" * 64)
    )
    store = PostgresConsentStore(
        database, policy_registry=FakePolicyRegistry(approved=False)
    )
    event_id = store.record(**kwargs(decision=ConsentDecision.WITHDRAWN))
    assert isinstance(event_id, UUID)


def test_consent_cannot_be_recorded_for_another_tenant_or_subject(changes):
    with pytest.raises(ApprovalDenied):
        make_store().record(**kwargs(**changes))


def test_consent_requires_scope_and_strong_hashes():
    principal = Principal(scopes=frozenset())
    with pytest.raises(PermissionError):
        make_store(principal=principal).record(**kwargs())
    with pytest.raises(ValueError):
        make_store().record(**kwargs(policy_sha256="not-a-hash"))


@pytest.mark.parametrize("changes", [
    {"expires_at_ts": 1000},
    {"expires_at_ts": True},
    {"now_ts": False},
    {"locale": ""},
    {"locale": "en_GB"},
    {"capture_method": "unknown"},
    {"expires_at_ts": 10**100},
])
def test_consent_rejects_invalid_expiry_and_capture_metadata(changes):
    with pytest.raises(ValueError):
        make_store().record(**kwargs(**changes))


def test_consent_check_fails_closed_for_missing_or_old_policy_version():
    store = make_store()
    assert store.has_active_consent(
        bearer_token="opaque-token", tenant_id="tenant-a", subject_id="investor-1",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        policy_version="suitability-2026-12-23-v1", policy_sha256="a" * 64, now_ts=1000,
    ) is False


def test_consent_check_accepts_only_current_unexpired_policy_grant():
    expiry = datetime.fromtimestamp(1500, tz=timezone.utc)
    current_version = "suitability-v1"
    registry = FakePolicyRegistry(version=current_version)
    granted = make_store(
        latest=("granted", current_version, "a" * 64, expiry), registry=registry
    )
    args = dict(
        bearer_token="opaque-token", tenant_id="tenant-a", subject_id="investor-1",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        policy_version=current_version, policy_sha256="a" * 64, now_ts=1000,
    )
    assert granted.has_active_consent(**args) is True
    updated_policy = make_store(
        latest=("granted", current_version, "a" * 64, expiry),
        registry=FakePolicyRegistry(version="suitability-v2", digest="c" * 64),
    )
    assert updated_policy.has_active_consent(
        **{**args, "policy_version": "suitability-v2", "policy_sha256": "c" * 64}
    ) is False
    with pytest.raises(ApprovalDenied):
        granted.has_active_consent(**{**args, "policy_version": "suitability-v2"})
    with pytest.raises(ApprovalDenied):
        granted.has_active_consent(**{**args, "policy_sha256": "c" * 64})

    expired = make_store(
        latest=("granted", current_version, "a" * 64, expiry), registry=registry
    )
    assert expired.has_active_consent(**{**args, "now_ts": 1500}) is False
    withdrawn = make_store(
        latest=("withdrawn", current_version, "a" * 64, expiry), registry=registry
    )
    assert withdrawn.has_active_consent(**args) is False


def test_consent_check_requires_read_scope():
    principal = Principal(scopes=frozenset())
    with pytest.raises(PermissionError):
        make_store(
            principal=principal, registry=FakePolicyRegistry(version="suitability-v1")
        ).has_active_consent(
            bearer_token="opaque-token", tenant_id="tenant-a", subject_id="investor-1",
            purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
            policy_version="suitability-v1", policy_sha256="a" * 64, now_ts=1000,
        )


def test_consent_store_rejects_non_database_dependency():
    with pytest.raises(TypeError):
        PostgresConsentStore(object(), policy_registry=FakePolicyRegistry())


def test_consent_rejects_unregistered_or_unapproved_policy():
    with pytest.raises(ApprovalDenied):
        make_store(registry=FakePolicyRegistry(approved=False)).record(**kwargs())
    with pytest.raises(ApprovalDenied):
        make_store(registry=FakePolicyRegistry(version="another-policy")).record(**kwargs())
