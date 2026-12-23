-- Immutable, tenant-scoped investor consent event ledger.
-- Consent is purpose- and policy-version-bound; current state is derived from the latest event.
CREATE TABLE IF NOT EXISTS nexora.investor_consent_events (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    event_seq bigint GENERATED ALWAYS AS IDENTITY,
    consent_event_id uuid NOT NULL DEFAULT gen_random_uuid(),
    subject_id text NOT NULL,
    purpose_code text NOT NULL
        CHECK (purpose_code IN ('suitability_assessment', 'behavioral_profiling')),
    decision text NOT NULL CHECK (decision IN ('granted', 'withdrawn')),
    policy_version text NOT NULL,
    policy_sha256 char(64) NOT NULL,
    evidence_sha256 char(64) NOT NULL,
    locale text NOT NULL,
    capture_method text NOT NULL
        CHECK (capture_method IN ('web', 'mobile', 'signed_document', 'assisted')),
    recorded_by text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    correlation_id text NOT NULL,
    PRIMARY KEY (tenant_id, event_seq),
    UNIQUE (tenant_id, consent_event_id),
    CHECK (length(trim(subject_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(policy_version)) BETWEEN 1 AND 80),
    CHECK (policy_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (length(trim(locale)) BETWEEN 2 AND 35),
    CHECK (length(trim(recorded_by)) BETWEEN 1 AND 200),
    CHECK (length(trim(correlation_id)) BETWEEN 1 AND 200),
    CHECK (expires_at > recorded_at)
);
CREATE INDEX IF NOT EXISTS ix_investor_consent_latest
    ON nexora.investor_consent_events
       (tenant_id, subject_id, purpose_code, event_seq DESC);

ALTER TABLE nexora.investor_consent_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.investor_consent_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON nexora.investor_consent_events;
CREATE POLICY tenant_isolation ON nexora.investor_consent_events
    USING (
        tenant_id = nexora_private.current_tenant_id()::uuid
        AND subject_id = nexora_private.current_subject_id()
    )
    WITH CHECK (
        tenant_id = nexora_private.current_tenant_id()::uuid
        AND subject_id = nexora_private.current_subject_id()
        AND recorded_by = nexora_private.current_subject_id()
    );

CREATE OR REPLACE FUNCTION nexora.reject_consent_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'investor consent events are immutable; append a new event';
END;
$$;
DROP TRIGGER IF EXISTS trg_investor_consent_events_immutable
    ON nexora.investor_consent_events;
CREATE TRIGGER trg_investor_consent_events_immutable
    BEFORE UPDATE OR DELETE ON nexora.investor_consent_events
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_consent_event_mutation();
DROP TRIGGER IF EXISTS trg_investor_consent_events_no_truncate
    ON nexora.investor_consent_events;
CREATE TRIGGER trg_investor_consent_events_no_truncate
    BEFORE TRUNCATE ON nexora.investor_consent_events
    FOR EACH STATEMENT EXECUTE FUNCTION nexora.reject_consent_event_mutation();

COMMENT ON TABLE nexora.investor_consent_events IS
    'Append-only consent evidence. Current consent is the latest event per tenant, subject and purpose.';
