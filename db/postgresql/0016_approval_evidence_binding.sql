-- Bind PostgreSQL approvals to verified signed evidence and support one-time revocation.
ALTER TABLE nexora.human_approvals
    ADD COLUMN IF NOT EXISTS evidence_sha256 char(64),
    ADD COLUMN IF NOT EXISTS revoked_at timestamptz,
    ADD COLUMN IF NOT EXISTS revoked_by text,
    ADD COLUMN IF NOT EXISTS revocation_reason text;

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_evidence_sha256_format;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_evidence_sha256_format
        CHECK (evidence_sha256 IS NULL OR evidence_sha256 ~ '^[0-9a-f]{64}

CREATE INDEX IF NOT EXISTS ix_human_approvals_active
    ON nexora.human_approvals(tenant_id, approval_id, expires_at)
    WHERE consumed_at IS NULL AND revoked_at IS NULL;

CREATE OR REPLACE FUNCTION nexora.guard_approval_consumption()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    old_immutable jsonb;
    new_immutable jsonb;
    consumed_changed boolean;
    revoked_changed boolean;
BEGIN
    old_immutable := to_jsonb(OLD) - ARRAY['consumed_at', 'revoked_at', 'revoked_by', 'revocation_reason'];
    new_immutable := to_jsonb(NEW) - ARRAY['consumed_at', 'revoked_at', 'revoked_by', 'revocation_reason'];
    consumed_changed := OLD.consumed_at IS DISTINCT FROM NEW.consumed_at;
    revoked_changed := OLD.revoked_at IS DISTINCT FROM NEW.revoked_at
        OR OLD.revoked_by IS DISTINCT FROM NEW.revoked_by
        OR OLD.revocation_reason IS DISTINCT FROM NEW.revocation_reason;

    IF old_immutable <> new_immutable
       OR (consumed_changed AND (
            OLD.consumed_at IS NOT NULL OR NEW.consumed_at IS NULL OR revoked_changed
       ))
       OR (revoked_changed AND (
            OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR consumed_changed
            OR OLD.consumed_at IS NOT NULL
       ))
       OR (NOT consumed_changed AND NOT revoked_changed) THEN
        RAISE EXCEPTION 'approval evidence is immutable except for one-time consumption or revocation';
    END IF;
    RETURN NEW;
END;
$$;
);

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_revocation_fields_consistent;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_revocation_fields_consistent
        CHECK (
            (revoked_at IS NULL AND revoked_by IS NULL AND revocation_reason IS NULL)
            OR
            (revoked_at IS NOT NULL AND length(trim(revoked_by)) > 0
             AND length(trim(revocation_reason)) BETWEEN 1 AND 500)
        );

CREATE INDEX IF NOT EXISTS ix_human_approvals_active
    ON nexora.human_approvals(tenant_id, approval_id, expires_at)
    WHERE consumed_at IS NULL AND revoked_at IS NULL;

CREATE OR REPLACE FUNCTION nexora.guard_approval_consumption()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    old_immutable jsonb;
    new_immutable jsonb;
    consumed_changed boolean;
    revoked_changed boolean;
BEGIN
    old_immutable := to_jsonb(OLD) - ARRAY['consumed_at', 'revoked_at', 'revoked_by', 'revocation_reason'];
    new_immutable := to_jsonb(NEW) - ARRAY['consumed_at', 'revoked_at', 'revoked_by', 'revocation_reason'];
    consumed_changed := OLD.consumed_at IS DISTINCT FROM NEW.consumed_at;
    revoked_changed := OLD.revoked_at IS DISTINCT FROM NEW.revoked_at
        OR OLD.revoked_by IS DISTINCT FROM NEW.revoked_by
        OR OLD.revocation_reason IS DISTINCT FROM NEW.revocation_reason;

    IF old_immutable <> new_immutable
       OR (consumed_changed AND (
            OLD.consumed_at IS NOT NULL OR NEW.consumed_at IS NULL OR revoked_changed
       ))
       OR (revoked_changed AND (
            OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR consumed_changed
            OR OLD.consumed_at IS NOT NULL
       ))
       OR (NOT consumed_changed AND NOT revoked_changed) THEN
        RAISE EXCEPTION 'approval evidence is immutable except for one-time consumption or revocation';
    END IF;
    RETURN NEW;
END;
$$;
