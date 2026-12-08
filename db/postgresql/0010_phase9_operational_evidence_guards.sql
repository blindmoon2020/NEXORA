-- NEXORA migration 0010: harden Phase 9 operational state and evidence transitions.
-- Tenant RLS remains enforced by migrations 0001 and 0006.

CREATE OR REPLACE FUNCTION nexora.guard_tenant_control_state_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'tenant kill-switch state cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.generation <> OLD.generation + 1
       OR NEW.changed_by IS NULL
       OR length(trim(NEW.changed_by)) = 0 THEN
        RAISE EXCEPTION 'kill-switch transition requires immutable tenant identity, next generation and actor';
    END IF;
    IF NEW.halted THEN
        IF NEW.halt_reason IS NULL OR length(trim(NEW.halt_reason)) = 0 THEN
            RAISE EXCEPTION 'halt transition requires a reason';
        END IF;
    ELSE
        IF OLD.halted IS NOT TRUE
           OR NEW.halt_reason IS NOT NULL
           OR NEW.changed_by !~ '[|]clearance:[0-9a-f]{64}
            RAISE EXCEPTION 'resume requires an active halt and independent clearance digest';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tenant_control_state_transition_guard ON nexora.tenant_control_state;
CREATE TRIGGER tenant_control_state_transition_guard
BEFORE UPDATE OR DELETE ON nexora.tenant_control_state
FOR EACH ROW EXECUTE FUNCTION nexora.guard_tenant_control_state_transition();


CREATE OR REPLACE FUNCTION nexora.guard_managed_key_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'managed key history cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.key_id <> OLD.key_id
       OR NEW.purpose <> OLD.purpose
       OR NEW.provider <> OLD.provider
       OR NEW.algorithm <> OLD.algorithm
       OR NEW.key_version <> OLD.key_version
       OR NEW.created_at <> OLD.created_at
       OR OLD.status <> 'active'
       OR NEW.status NOT IN ('retired','revoked')
       OR NEW.rotated_at IS NULL
       OR NEW.transition_reason IS NULL
       OR length(trim(NEW.transition_reason)) = 0
       OR (NEW.status = 'revoked' AND NEW.revoked_at IS NULL)
       OR (NEW.status = 'retired' AND NEW.revoked_at IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid or non-monotonic managed-key transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS managed_key_transition_guard ON nexora.managed_keys;
CREATE TRIGGER managed_key_transition_guard
BEFORE UPDATE OR DELETE ON nexora.managed_keys
FOR EACH ROW EXECUTE FUNCTION nexora.guard_managed_key_transition();


CREATE OR REPLACE FUNCTION nexora.guard_reconciliation_break_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reconciliation break evidence cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.break_id <> OLD.break_id
       OR NEW.source_system <> OLD.source_system
       OR NEW.entity_type <> OLD.entity_type
       OR NEW.entity_key <> OLD.entity_key
       OR NEW.expected_hash <> OLD.expected_hash
       OR NEW.observed_hash <> OLD.observed_hash
       OR NEW.severity <> OLD.severity
       OR NEW.detected_at <> OLD.detected_at
       OR OLD.status NOT IN ('open','investigating')
       OR NEW.status NOT IN ('resolved','accepted_risk')
       OR NEW.resolved_at IS NULL
       OR NEW.resolution_evidence_hash IS NULL
       OR NEW.resolution_evidence_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'reconciliation resolution requires immutable identity and evidence-backed terminal transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reconciliation_break_transition_guard ON nexora.reconciliation_breaks;
CREATE TRIGGER reconciliation_break_transition_guard
BEFORE UPDATE OR DELETE ON nexora.reconciliation_breaks
FOR EACH ROW EXECUTE FUNCTION nexora.guard_reconciliation_break_transition();


DROP TRIGGER IF EXISTS backup_restore_evidence_immutable ON nexora.backup_restore_evidence;
CREATE TRIGGER backup_restore_evidence_immutable
BEFORE UPDATE OR DELETE ON nexora.backup_restore_evidence
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();
 THEN
            RAISE EXCEPTION 'resume requires an active halt and independent clearance digest';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tenant_control_state_transition_guard ON nexora.tenant_control_state;
CREATE TRIGGER tenant_control_state_transition_guard
BEFORE UPDATE OR DELETE ON nexora.tenant_control_state
FOR EACH ROW EXECUTE FUNCTION nexora.guard_tenant_control_state_transition();


CREATE OR REPLACE FUNCTION nexora.guard_managed_key_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'managed key history cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.key_id <> OLD.key_id
       OR NEW.purpose <> OLD.purpose
       OR NEW.provider <> OLD.provider
       OR NEW.algorithm <> OLD.algorithm
       OR NEW.key_version <> OLD.key_version
       OR NEW.created_at <> OLD.created_at
       OR OLD.status <> 'active'
       OR NEW.status NOT IN ('retired','revoked')
       OR NEW.rotated_at IS NULL
       OR NEW.transition_reason IS NULL
       OR length(trim(NEW.transition_reason)) = 0
       OR (NEW.status = 'revoked' AND NEW.revoked_at IS NULL)
       OR (NEW.status = 'retired' AND NEW.revoked_at IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid or non-monotonic managed-key transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS managed_key_transition_guard ON nexora.managed_keys;
CREATE TRIGGER managed_key_transition_guard
BEFORE UPDATE OR DELETE ON nexora.managed_keys
FOR EACH ROW EXECUTE FUNCTION nexora.guard_managed_key_transition();


CREATE OR REPLACE FUNCTION nexora.guard_reconciliation_break_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reconciliation break evidence cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.break_id <> OLD.break_id
       OR NEW.source_system <> OLD.source_system
       OR NEW.entity_type <> OLD.entity_type
       OR NEW.entity_key <> OLD.entity_key
       OR NEW.expected_hash <> OLD.expected_hash
       OR NEW.observed_hash <> OLD.observed_hash
       OR NEW.severity <> OLD.severity
       OR NEW.detected_at <> OLD.detected_at
       OR OLD.status NOT IN ('open','investigating')
       OR NEW.status NOT IN ('resolved','accepted_risk')
       OR NEW.resolved_at IS NULL
       OR NEW.resolution_evidence_hash IS NULL
       OR NEW.resolution_evidence_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'reconciliation resolution requires immutable identity and evidence-backed terminal transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reconciliation_break_transition_guard ON nexora.reconciliation_breaks;
CREATE TRIGGER reconciliation_break_transition_guard
BEFORE UPDATE OR DELETE ON nexora.reconciliation_breaks
FOR EACH ROW EXECUTE FUNCTION nexora.guard_reconciliation_break_transition();


DROP TRIGGER IF EXISTS backup_restore_evidence_immutable ON nexora.backup_restore_evidence;
CREATE TRIGGER backup_restore_evidence_immutable
BEFORE UPDATE OR DELETE ON nexora.backup_restore_evidence
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();
 THEN
            RAISE EXCEPTION 'resume requires an active halt and independent clearance digest';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tenant_control_state_transition_guard ON nexora.tenant_control_state;
CREATE TRIGGER tenant_control_state_transition_guard
BEFORE UPDATE OR DELETE ON nexora.tenant_control_state
FOR EACH ROW EXECUTE FUNCTION nexora.guard_tenant_control_state_transition();


CREATE OR REPLACE FUNCTION nexora.guard_managed_key_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'managed key history cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.key_id <> OLD.key_id
       OR NEW.purpose <> OLD.purpose
       OR NEW.provider <> OLD.provider
       OR NEW.algorithm <> OLD.algorithm
       OR NEW.key_version <> OLD.key_version
       OR NEW.created_at <> OLD.created_at
       OR OLD.status <> 'active'
       OR NEW.status NOT IN ('retired','revoked')
       OR NEW.rotated_at IS NULL
       OR NEW.transition_reason IS NULL
       OR length(trim(NEW.transition_reason)) = 0
       OR (NEW.status = 'revoked' AND NEW.revoked_at IS NULL)
       OR (NEW.status = 'retired' AND NEW.revoked_at IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid or non-monotonic managed-key transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS managed_key_transition_guard ON nexora.managed_keys;
CREATE TRIGGER managed_key_transition_guard
BEFORE UPDATE OR DELETE ON nexora.managed_keys
FOR EACH ROW EXECUTE FUNCTION nexora.guard_managed_key_transition();


CREATE OR REPLACE FUNCTION nexora.guard_reconciliation_break_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reconciliation break evidence cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.break_id <> OLD.break_id
       OR NEW.source_system <> OLD.source_system
       OR NEW.entity_type <> OLD.entity_type
       OR NEW.entity_key <> OLD.entity_key
       OR NEW.expected_hash <> OLD.expected_hash
       OR NEW.observed_hash <> OLD.observed_hash
       OR NEW.severity <> OLD.severity
       OR NEW.detected_at <> OLD.detected_at
       OR OLD.status NOT IN ('open','investigating')
       OR NEW.status NOT IN ('resolved','accepted_risk')
       OR NEW.resolved_at IS NULL
       OR NEW.resolution_evidence_hash IS NULL
       OR NEW.resolution_evidence_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'reconciliation resolution requires immutable identity and evidence-backed terminal transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reconciliation_break_transition_guard ON nexora.reconciliation_breaks;
CREATE TRIGGER reconciliation_break_transition_guard
BEFORE UPDATE OR DELETE ON nexora.reconciliation_breaks
FOR EACH ROW EXECUTE FUNCTION nexora.guard_reconciliation_break_transition();


DROP TRIGGER IF EXISTS backup_restore_evidence_immutable ON nexora.backup_restore_evidence;
CREATE TRIGGER backup_restore_evidence_immutable
BEFORE UPDATE OR DELETE ON nexora.backup_restore_evidence
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();
 THEN
            RAISE EXCEPTION 'resume requires an active halt and independent clearance digest';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tenant_control_state_transition_guard ON nexora.tenant_control_state;
CREATE TRIGGER tenant_control_state_transition_guard
BEFORE UPDATE OR DELETE ON nexora.tenant_control_state
FOR EACH ROW EXECUTE FUNCTION nexora.guard_tenant_control_state_transition();


CREATE OR REPLACE FUNCTION nexora.guard_managed_key_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'managed key history cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.key_id <> OLD.key_id
       OR NEW.purpose <> OLD.purpose
       OR NEW.provider <> OLD.provider
       OR NEW.algorithm <> OLD.algorithm
       OR NEW.key_version <> OLD.key_version
       OR NEW.created_at <> OLD.created_at
       OR OLD.status <> 'active'
       OR NEW.status NOT IN ('retired','revoked')
       OR NEW.rotated_at IS NULL
       OR NEW.transition_reason IS NULL
       OR length(trim(NEW.transition_reason)) = 0
       OR (NEW.status = 'revoked' AND NEW.revoked_at IS NULL)
       OR (NEW.status = 'retired' AND NEW.revoked_at IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid or non-monotonic managed-key transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS managed_key_transition_guard ON nexora.managed_keys;
CREATE TRIGGER managed_key_transition_guard
BEFORE UPDATE OR DELETE ON nexora.managed_keys
FOR EACH ROW EXECUTE FUNCTION nexora.guard_managed_key_transition();


CREATE OR REPLACE FUNCTION nexora.guard_reconciliation_break_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, nexora
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reconciliation break evidence cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.break_id <> OLD.break_id
       OR NEW.source_system <> OLD.source_system
       OR NEW.entity_type <> OLD.entity_type
       OR NEW.entity_key <> OLD.entity_key
       OR NEW.expected_hash <> OLD.expected_hash
       OR NEW.observed_hash <> OLD.observed_hash
       OR NEW.severity <> OLD.severity
       OR NEW.detected_at <> OLD.detected_at
       OR OLD.status NOT IN ('open','investigating')
       OR NEW.status NOT IN ('resolved','accepted_risk')
       OR NEW.resolved_at IS NULL
       OR NEW.resolution_evidence_hash IS NULL
       OR NEW.resolution_evidence_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'reconciliation resolution requires immutable identity and evidence-backed terminal transition';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reconciliation_break_transition_guard ON nexora.reconciliation_breaks;
CREATE TRIGGER reconciliation_break_transition_guard
BEFORE UPDATE OR DELETE ON nexora.reconciliation_breaks
FOR EACH ROW EXECUTE FUNCTION nexora.guard_reconciliation_break_transition();


DROP TRIGGER IF EXISTS backup_restore_evidence_immutable ON nexora.backup_restore_evidence;
CREATE TRIGGER backup_restore_evidence_immutable
BEFORE UPDATE OR DELETE ON nexora.backup_restore_evidence
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();
