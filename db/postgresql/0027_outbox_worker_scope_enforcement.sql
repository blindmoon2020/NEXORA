-- NEXORA migration 0027: bind outbox mutations to an authenticated worker scope.
-- Tenant isolation alone is not sufficient for claiming, acknowledging or consuming
-- transactional outbox events. Domain services may enqueue events; only a signed
-- worker context may mutate delivery state or write inbox/quarantine evidence.

CREATE OR REPLACE FUNCTION nexora_private.require_outbox_worker_scope()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_tenant text;
    v_subject text;
BEGIN
    v_tenant := nexora_private.current_tenant_id();
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR v_tenant IS DISTINCT FROM NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for outbox mutation'
            USING ERRCODE='42501';
    END IF;
    IF NOT nexora_private.current_has_scope('outbox:worker') THEN
        IF TG_OP='UPDATE' THEN
            IF TG_TABLE_NAME='transactional_outbox' THEN
                IF OLD.state='dead' AND NEW.state='pending'
                   AND nexora_private.current_has_scope('outbox:quarantine:release') THEN
                    RETURN NEW;
                END IF;
            END IF;
        END IF;
        RAISE EXCEPTION 'authenticated tenant outbox:worker scope is required'
            USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.require_outbox_worker_scope() FROM PUBLIC;

DROP TRIGGER IF EXISTS transactional_outbox_worker_scope
    ON nexora.transactional_outbox;
CREATE TRIGGER transactional_outbox_worker_scope
BEFORE UPDATE ON nexora.transactional_outbox
FOR EACH ROW EXECUTE FUNCTION nexora_private.require_outbox_worker_scope();

DROP TRIGGER IF EXISTS outbox_inbox_worker_scope
    ON nexora.outbox_inbox;
CREATE TRIGGER outbox_inbox_worker_scope
BEFORE INSERT ON nexora.outbox_inbox
FOR EACH ROW EXECUTE FUNCTION nexora_private.require_outbox_worker_scope();

DROP TRIGGER IF EXISTS outbox_quarantine_worker_scope
    ON nexora.outbox_quarantine;
CREATE TRIGGER outbox_quarantine_worker_scope
BEFORE INSERT ON nexora.outbox_quarantine
FOR EACH ROW EXECUTE FUNCTION nexora_private.require_outbox_worker_scope();
