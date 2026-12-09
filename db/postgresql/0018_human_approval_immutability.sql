-- Freeze approval identity, signed subject and target after issuance.
-- Only consumption and revocation lifecycle fields may change after INSERT.
CREATE OR REPLACE FUNCTION nexora.prevent_human_approval_identity_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'human approval records are immutable and cannot be deleted'
            USING ERRCODE = '55000';
    END IF;

    IF ROW(
        NEW.tenant_id, NEW.approval_id, NEW.nonce_hash,
        NEW.initiator_subject, NEW.approver_subject, NEW.decision_hash,
        NEW.action_scope, NEW.authentication_strength, NEW.mfa_verified_at,
        NEW.expires_at, NEW.created_at, NEW.evidence_sha256,
        NEW.portfolio_id, NEW.instrument_id
    ) IS DISTINCT FROM ROW(
        OLD.tenant_id, OLD.approval_id, OLD.nonce_hash,
        OLD.initiator_subject, OLD.approver_subject, OLD.decision_hash,
        OLD.action_scope, OLD.authentication_strength, OLD.mfa_verified_at,
        OLD.expires_at, OLD.created_at, OLD.evidence_sha256,
        OLD.portfolio_id, OLD.instrument_id
    ) THEN
        RAISE EXCEPTION 'human approval identity, signed evidence and target are immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_human_approval_identity_immutable
    ON nexora.human_approvals;
CREATE TRIGGER trg_human_approval_identity_immutable
BEFORE UPDATE OR DELETE ON nexora.human_approvals
FOR EACH ROW
EXECUTE FUNCTION nexora.prevent_human_approval_identity_mutation();
