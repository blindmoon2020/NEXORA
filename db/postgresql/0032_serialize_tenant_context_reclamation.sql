-- NEXORA migration 0032: avoid deadlocks while reclaiming stale tenant contexts.
--
-- Concurrent authenticated transactions used to select the same completed context
-- rows and race while deleting them. Lock candidate rows in deterministic order
-- and skip rows already being reclaimed by another transaction. This preserves
-- concurrent context establishment without a global advisory-lock bottleneck.

DO $serialize_reclamation$
DECLARE
    v_definition text;
BEGIN
    IF to_regprocedure(
        'nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'
    ) IS NULL THEN
        RAISE EXCEPTION 'TENANT-CONTEXT-RECLAIM-001: authenticated context verifier is missing';
    END IF;

    SELECT pg_get_functiondef(
        'nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'::regprocedure
    ) INTO v_definition;

    IF position('FOR UPDATE SKIP LOCKED' IN v_definition)=0 THEN
        IF position('ORDER BY candidate.created_at' IN v_definition)=0
           OR position('LIMIT 256' IN v_definition)=0 THEN
            RAISE EXCEPTION 'TENANT-CONTEXT-RECLAIM-001: stale context cleanup markers are missing';
        END IF;

        v_definition := replace(
            v_definition,
            'ORDER BY candidate.created_at',
            'ORDER BY candidate.created_at,candidate.backend_pid,candidate.transaction_id'
        );
        v_definition := replace(
            v_definition,
            'LIMIT 256',
            'LIMIT 256 FOR UPDATE SKIP LOCKED'
        );
    END IF;

    IF position('FOR UPDATE SKIP LOCKED' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-CONTEXT-RECLAIM-001: stale context cleanup patch did not apply';
    END IF;

    EXECUTE v_definition;
END;
$serialize_reclamation$;

COMMENT ON FUNCTION nexora_private.establish_tenant_context_legacy(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) IS 'Tenant-bound signed context verifier; stale context reclamation uses ordered row locks with SKIP LOCKED to avoid concurrent cleanup deadlocks.';
