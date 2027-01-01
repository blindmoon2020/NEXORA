-- Stage 7 Paper Event Contract v1: persist explicit schema version in producer payloads.
-- Forward-only replacement of the two existing producer functions; no table rewrite.
BEGIN;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-fill outbox';
    END IF;

    v_payload := jsonb_build_object(
        'schema_version', 1,
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');

    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    )
    ON CONFLICT (tenant_id,event_id) DO NOTHING;

    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'outbox event identity conflicts with existing paper-fill payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;
ALTER FUNCTION nexora.enqueue_paper_fill_outbox() OWNER TO nexora_paper_execution_owner;
REVOKE ALL ON FUNCTION nexora.enqueue_paper_fill_outbox() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-order lifecycle outbox'
            USING ERRCODE='42501';
    END IF;
    IF nexora_private.current_subject_id() IS DISTINCT FROM NEW.actor_subject THEN
        RAISE EXCEPTION 'paper-order lifecycle actor must match signed tenant subject'
            USING ERRCODE='42501';
    END IF;
    v_payload := jsonb_build_object(
        'schema_version', 1,
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    )
    ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'outbox event identity conflicts with existing paper-order payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;
ALTER FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
    OWNER TO nexora_paper_execution_owner;
REVOKE ALL ON FUNCTION nexora.enqueue_paper_order_lifecycle_outbox() FROM PUBLIC;

COMMIT;
