ALTER TABLE nexora.outbox_audit
    ADD COLUMN IF NOT EXISTS evidence_sha256 char(64)
    CHECK (evidence_sha256 IS NULL OR evidence_sha256 ~ '^[0-9a-f]{64}$');

-- NEXORA migration 0019: durable tenant-scoped outbox quarantine and audited release.
ALTER TABLE nexora.outbox_audit
    DROP CONSTRAINT IF EXISTS outbox_audit_action_check;
ALTER TABLE nexora.outbox_audit
    ADD CONSTRAINT outbox_audit_action_check
    CHECK (action IN ('renewed','delivered','pending','dead','released'));

CREATE TABLE IF NOT EXISTS nexora.outbox_quarantine (
    quarantine_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    event_id text NOT NULL,
    reason_code text NOT NULL
        CHECK (reason_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    attempts integer NOT NULL CHECK (attempts >= 1),
    payload_sha256 char(64) NOT NULL
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    quarantined_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    released_at timestamptz,
    released_by text,
    release_evidence_sha256 char(64)
        CHECK (release_evidence_sha256 IS NULL OR release_evidence_sha256 ~ '^[0-9a-f]{64}$'),
    FOREIGN KEY (tenant_id,event_id)
        REFERENCES nexora.transactional_outbox(tenant_id,event_id),
    CHECK (
        (released_at IS NULL AND released_by IS NULL AND release_evidence_sha256 IS NULL)
        OR
        (released_at IS NOT NULL AND released_by IS NOT NULL
         AND length(trim(released_by)) > 0 AND release_evidence_sha256 IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS ix_outbox_quarantine_open
    ON nexora.outbox_quarantine (tenant_id,quarantined_at,quarantine_id)
    WHERE released_at IS NULL;

ALTER TABLE nexora.outbox_quarantine ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.outbox_quarantine FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_quarantine_tenant_isolation ON nexora.outbox_quarantine;
CREATE POLICY outbox_quarantine_tenant_isolation ON nexora.outbox_quarantine
USING (tenant_id = NULLIF(current_setting('nexora.tenant_id',true),'')::uuid)
WITH CHECK (tenant_id = NULLIF(current_setting('nexora.tenant_id',true),'')::uuid);

CREATE OR REPLACE FUNCTION nexora.guard_outbox_quarantine_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'outbox quarantine records cannot be deleted';
    END IF;
    IF OLD.quarantine_id IS DISTINCT FROM NEW.quarantine_id
       OR OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
       OR OLD.event_id IS DISTINCT FROM NEW.event_id
       OR OLD.reason_code IS DISTINCT FROM NEW.reason_code
       OR OLD.attempts IS DISTINCT FROM NEW.attempts
       OR OLD.payload_sha256 IS DISTINCT FROM NEW.payload_sha256
       OR OLD.quarantined_at IS DISTINCT FROM NEW.quarantined_at
       OR OLD.released_at IS NOT NULL
       OR NEW.released_at IS NULL
       OR NEW.released_by IS NULL
       OR NEW.release_evidence_sha256 IS NULL THEN
        RAISE EXCEPTION 'quarantine metadata is immutable; only one evidenced release is permitted';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS outbox_quarantine_immutable ON nexora.outbox_quarantine;
CREATE TRIGGER outbox_quarantine_immutable
BEFORE UPDATE OR DELETE ON nexora.outbox_quarantine
FOR EACH ROW EXECUTE FUNCTION nexora.guard_outbox_quarantine_mutation();

-- Runtime grants are provisioned by deployment/IaC. Worker requires INSERT;
-- authorized operations service requires SELECT/UPDATE under its authenticated scope.
