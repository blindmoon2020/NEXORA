-- NEXORA migration 0032: avoid deadlocks while reclaiming stale tenant contexts.
--
-- Concurrent authenticated transactions used to select the same completed context
-- rows and race while deleting them. Lock candidate rows in a deterministic order
-- and skip rows already being reclaimed by another transaction. This preserves
-- concurrent context establishment without a global advisory-lock bottleneck.

DO $serialize_reclamation$
DECLARE
    v_definition text;
    v_old text := $old$
DELETE FROM nexora_private.tenant_contexts AS stale
     WHERE stale.ctid IN (
         SELECT candidate.ctid
           FROM nexora_private.tenant_contexts AS candidate
          WHERE pg_xact_status(candidate.transaction_id) IS DISTINCT FROM 'in progress'
          ORDER BY candidate.created_at
          LIMIT 256
     );
$old$;
    v_new text := $new$
WITH stale_candidates AS (
    SELECT candidate.ctid
      FROM nexora_private.tenant_contexts AS candidate
     WHERE pg_xact_status(candidate.transaction_id) IS DISTINCT FROM 'in progress'
     ORDER BY candidate.created_at,candidate.backend_pid,candidate.transaction_id
     LIMIT 256
     FOR UPDATE SKIP LOCKED
)
DELETE FROM nexora_private.tenant_contexts AS stale
USING stale_candidates
WHERE stale.ctid=stale_candidates.ctid;
$new$;
BEGIN
    IF to_regprocedure(
        'nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'
    ) IS NULL THEN
        RAISE EXCEPTION 'TENANT-CONTEXT-RECLAIM-001: authenticated context verifier is missing';
    END IF;

    SELECT pg_get_functiondef(
        'nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'::regprocedure
    ) INTO v_definition;

    IF position(v_old IN v_definition)>0 THEN
        v_definition := replace(v_definition,v_old,v_new);
    ELSIF position('FOR UPDATE SKIP LOCKED' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-CONTEXT-RECLAIM-001: cannot safely patch stale context reclamation';
    END IF;

    EXECUTE v_definition;
END;
$serialize_reclamation$;

COMMENT ON FUNCTION nexora_private.establish_tenant_context_legacy(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) IS 'Tenant-bound signed context verifier; stale context reclamation uses ordered row locks with SKIP LOCKED to avoid concurrent cleanup deadlocks.';
