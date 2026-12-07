-- NEXORA migration 0006: security key metadata, emergency controls, recovery evidence.
-- No key material or credentials are stored in PostgreSQL.
CREATE TABLE IF NOT EXISTS nexora.managed_keys (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    key_id text NOT NULL,
    purpose text NOT NULL,
    provider text NOT NULL,
    algorithm text NOT NULL,
    key_version integer NOT NULL CHECK (key_version > 0),
    status text NOT NULL CHECK (status IN ('active', 'rotating', 'retired', 'revoked')),
    transition_reason text NOT NULL DEFAULT 'initial',
    created_at timestamptz NOT NULL DEFAULT now(),
    rotated_at timestamptz,
    revoked_at timestamptz,
    PRIMARY KEY (tenant_id, key_id),
    CHECK (length(trim(key_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(purpose)) BETWEEN 1 AND 100),
    CHECK (length(trim(provider)) BETWEEN 1 AND 100),
    CHECK (length(trim(algorithm)) BETWEEN 1 AND 100),
    CHECK ((status <> 'revoked') OR revoked_at IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_managed_keys_active_purpose
    ON nexora.managed_keys(tenant_id, purpose) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS nexora.tenant_control_state (
    tenant_id uuid PRIMARY KEY REFERENCES nexora.tenants(tenant_id),
    halted boolean NOT NULL DEFAULT false,
    halt_reason text,
    generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
    changed_by text,
    changed_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((halted AND length(trim(COALESCE(halt_reason, ''))) > 0)
        OR (NOT halted AND halt_reason IS NULL))
);

CREATE TABLE IF NOT EXISTS nexora.reconciliation_breaks (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    break_id uuid NOT NULL DEFAULT gen_random_uuid(),
    source_system text NOT NULL,
    entity_type text NOT NULL,
    entity_key text NOT NULL,
    expected_hash char(64) NOT NULL,
    observed_hash char(64) NOT NULL,
    severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'investigating', 'resolved', 'accepted_risk')),
    detected_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolution_evidence_hash char(64),
    PRIMARY KEY (tenant_id, break_id),
    CHECK (expected_hash ~ '^[0-9a-f]{64}$'),
    CHECK (observed_hash ~ '^[0-9a-f]{64}$'),
    CHECK (resolution_evidence_hash IS NULL OR resolution_evidence_hash ~ '^[0-9a-f]{64}$'),
    CHECK (length(trim(source_system)) > 0 AND length(trim(entity_type)) > 0
        AND length(trim(entity_key)) > 0),
    CHECK ((status IN ('resolved', 'accepted_risk')) = (resolved_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS ix_reconciliation_open
    ON nexora.reconciliation_breaks(tenant_id, severity, detected_at DESC)
    WHERE status IN ('open', 'investigating');

CREATE TABLE IF NOT EXISTS nexora.backup_restore_evidence (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    evidence_id uuid NOT NULL DEFAULT gen_random_uuid(),
    operation text NOT NULL CHECK (operation IN ('backup', 'restore', 'restore_drill')),
    provider text NOT NULL,
    immutable_reference text NOT NULL,
    manifest_sha256 char(64) NOT NULL,
    encryption_key_id text NOT NULL,
    source_watermark timestamptz NOT NULL,
    completed_at timestamptz NOT NULL DEFAULT now(),
    duration_seconds numeric(18,3) NOT NULL CHECK (duration_seconds >= 0),
    integrity_verified boolean NOT NULL,
    tenant_scope_verified boolean NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('success', 'failed')),
    PRIMARY KEY (tenant_id, evidence_id),
    FOREIGN KEY (tenant_id, encryption_key_id)
        REFERENCES nexora.managed_keys(tenant_id, key_id),
    CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (length(trim(immutable_reference)) > 0 AND length(trim(provider)) > 0),
    CHECK ((outcome = 'success') = (integrity_verified AND tenant_scope_verified))
);
CREATE INDEX IF NOT EXISTS ix_backup_evidence_time
    ON nexora.backup_restore_evidence(tenant_id, completed_at DESC);

-- Atomically consumes an approval and creates one paper order in the same transaction.
-- SECURITY INVOKER preserves tenant RLS; callers must set nexora.tenant_id transaction-locally.
CREATE OR REPLACE FUNCTION nexora.create_approved_paper_order(
    p_approval_id uuid,
    p_initiator_subject text,
    p_decision_hash char(64),
    p_action_scope text,
    p_idempotency_key text,
    p_portfolio_id uuid,
    p_instrument_id uuid,
    p_side text,
    p_quantity numeric
) RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_tenant uuid := NULLIF(current_setting('nexora.tenant_id', true), '')::uuid;
    v_approval nexora.human_approvals%ROWTYPE;
    v_order_id uuid;
    v_existing nexora.paper_orders%ROWTYPE;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'tenant context is required';
    END IF;
    IF p_decision_hash !~ '^[0-9a-f]{64}$' OR p_quantity <= 0
       OR p_side NOT IN ('buy', 'sell')
       OR length(trim(p_idempotency_key)) NOT BETWEEN 8 AND 200 THEN
        RAISE EXCEPTION 'invalid paper order parameters';
    END IF;
    SELECT * INTO v_approval
      FROM nexora.human_approvals
     WHERE tenant_id = v_tenant AND approval_id = p_approval_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'approval missing';
    END IF;
    SELECT * INTO v_existing
      FROM nexora.paper_orders
     WHERE tenant_id = v_tenant AND idempotency_key = p_idempotency_key;
    IF FOUND THEN
        IF v_existing.approval_id = p_approval_id
           AND v_existing.portfolio_id = p_portfolio_id
           AND v_existing.instrument_id = p_instrument_id
           AND v_existing.decision_hash = p_decision_hash
           AND v_existing.side = p_side
           AND v_existing.quantity = p_quantity THEN
            RETURN v_existing.order_id;
        END IF;
        RAISE EXCEPTION 'idempotency key conflicts with an existing order';
    END IF;
    IF v_approval.consumed_at IS NOT NULL THEN
        RAISE EXCEPTION 'approval already consumed';
    END IF;
    IF v_approval.initiator_subject <> p_initiator_subject
       OR v_approval.decision_hash <> p_decision_hash
       OR v_approval.action_scope <> p_action_scope
       OR v_approval.expires_at <= v_now
       OR v_approval.mfa_verified_at > v_now
       OR v_now - v_approval.mfa_verified_at > interval '5 minutes'
       OR v_approval.approver_subject = p_initiator_subject THEN
        RAISE EXCEPTION 'approval scope, identity, expiry or MFA check failed';
    END IF;
    UPDATE nexora.human_approvals
       SET consumed_at = v_now
     WHERE tenant_id = v_tenant AND approval_id = p_approval_id;
    INSERT INTO nexora.paper_orders (
        tenant_id, portfolio_id, instrument_id, approval_id, idempotency_key,
        decision_hash, side, quantity, order_status
    ) VALUES (
        v_tenant, p_portfolio_id, p_instrument_id, p_approval_id, p_idempotency_key,
        p_decision_hash, p_side, p_quantity, 'pending'
    ) RETURNING order_id INTO v_order_id;
    RETURN v_order_id;
END;
$$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'managed_keys', 'tenant_control_state', 'reconciliation_breaks',
    'backup_restore_evidence'
  ] LOOP
    EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
      t
    );
  END LOOP;
END $$;

-- Provision EXECUTE and table grants explicitly for the deployment runtime role.
-- Never grant BYPASSRLS. No live broker/execution permissions are introduced.
