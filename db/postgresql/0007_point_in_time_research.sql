-- NEXORA migration 0007: point-in-time datasets, corporate actions and research lineage.
-- Snapshot and experiment records are append-only; raw licensed observations remain in their governed stores.

CREATE TABLE IF NOT EXISTS nexora.dataset_snapshots (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    snapshot_id uuid NOT NULL DEFAULT gen_random_uuid(),
    dataset_id text NOT NULL,
    as_of_ts bigint NOT NULL CHECK (as_of_ts >= 0),
    manifest_sha256 char(64) NOT NULL,
    manifest jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, snapshot_id),
    UNIQUE (tenant_id, dataset_id, as_of_ts, manifest_sha256),
    CHECK (length(trim(dataset_id)) BETWEEN 1 AND 160),
    CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE TABLE IF NOT EXISTS nexora.point_in_time_universe (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    membership_id uuid NOT NULL DEFAULT gen_random_uuid(),
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    valid_from_ts bigint NOT NULL CHECK (valid_from_ts >= 0),
    valid_to_ts bigint,
    known_at_ts bigint NOT NULL CHECK (known_at_ts >= 0),
    source_id text NOT NULL,
    PRIMARY KEY (tenant_id, membership_id),
    CHECK (valid_to_ts IS NULL OR valid_to_ts > valid_from_ts),
    CHECK (length(trim(source_id)) > 0)
);
CREATE INDEX IF NOT EXISTS ix_pit_universe_asof
    ON nexora.point_in_time_universe(tenant_id, valid_from_ts, valid_to_ts, known_at_ts);

CREATE TABLE IF NOT EXISTS nexora.corporate_action_revisions (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    action_revision_id uuid NOT NULL DEFAULT gen_random_uuid(),
    action_id text NOT NULL,
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    action_type text NOT NULL CHECK (action_type IN ('split', 'cash_dividend')),
    announced_ts bigint NOT NULL CHECK (announced_ts >= 0),
    effective_ts bigint NOT NULL CHECK (effective_ts >= 0),
    revision_ts bigint NOT NULL CHECK (revision_ts >= announced_ts),
    revision_id text NOT NULL,
    adjustment_factor numeric(28, 12) NOT NULL CHECK (adjustment_factor > 0),
    source_id text NOT NULL,
    PRIMARY KEY (tenant_id, action_revision_id),
    UNIQUE (tenant_id, action_id, revision_id),
    CHECK (length(trim(action_id)) > 0 AND length(trim(revision_id)) > 0
       AND length(trim(source_id)) > 0)
);
CREATE INDEX IF NOT EXISTS ix_corporate_actions_pit
    ON nexora.corporate_action_revisions(tenant_id, instrument_id, effective_ts, announced_ts, revision_ts);

CREATE TABLE IF NOT EXISTS nexora.research_experiment_registrations (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    experiment_id uuid NOT NULL DEFAULT gen_random_uuid(),
    registration_hash char(64) NOT NULL,
    snapshot_id uuid NOT NULL,
    code_commit_sha char(40) NOT NULL,
    configuration_sha256 char(64) NOT NULL,
    cost_assumptions jsonb NOT NULL,
    registered_by text NOT NULL CHECK (length(trim(registered_by)) > 0),
    registered_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, experiment_id),
    UNIQUE (tenant_id, registration_hash),
    FOREIGN KEY (tenant_id, snapshot_id)
        REFERENCES nexora.dataset_snapshots(tenant_id, snapshot_id),
    CHECK (registration_hash ~ '^[0-9a-f]{64}$'),
    CHECK (configuration_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (code_commit_sha ~ '^[0-9a-f]{40}$')
);

CREATE TABLE IF NOT EXISTS nexora.research_experiment_evaluations (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    evaluation_id uuid NOT NULL DEFAULT gen_random_uuid(),
    experiment_id uuid NOT NULL,
    evaluation_kind text NOT NULL CHECK (evaluation_kind IN ('walk_forward', 'out_of_sample', 'stress', 'replication')),
    split_number integer NOT NULL CHECK (split_number >= 0),
    train_start_ts bigint NOT NULL CHECK (train_start_ts >= 0),
    train_end_ts bigint NOT NULL CHECK (train_end_ts > train_start_ts),
    test_start_ts bigint NOT NULL CHECK (test_start_ts >= train_end_ts),
    test_end_ts bigint NOT NULL CHECK (test_end_ts > test_start_ts),
    embargo_seconds bigint NOT NULL DEFAULT 0 CHECK (embargo_seconds >= 0),
    metrics jsonb NOT NULL,
    result_sha256 char(64) NOT NULL,
    reviewer_subject text,
    independently_reproduced boolean NOT NULL DEFAULT false,
    evaluated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, evaluation_id),
    FOREIGN KEY (tenant_id, experiment_id)
        REFERENCES nexora.research_experiment_registrations(tenant_id, experiment_id),
    CHECK (test_start_ts >= train_end_ts + embargo_seconds),
    CHECK (result_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (evaluation_kind <> 'replication' OR
           (reviewer_subject IS NOT NULL AND length(trim(reviewer_subject)) > 0
            AND independently_reproduced = true))
);
CREATE INDEX IF NOT EXISTS ix_research_evaluations_experiment
    ON nexora.research_experiment_evaluations(tenant_id, experiment_id, evaluated_at DESC);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable research evidence cannot be updated or deleted';
END;
$$;

DROP TRIGGER IF EXISTS dataset_snapshots_immutable ON nexora.dataset_snapshots;
CREATE TRIGGER dataset_snapshots_immutable
    BEFORE UPDATE OR DELETE ON nexora.dataset_snapshots
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_registrations_immutable ON nexora.research_experiment_registrations;
CREATE TRIGGER experiment_registrations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_registrations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_evaluations_immutable ON nexora.research_experiment_evaluations;
CREATE TRIGGER experiment_evaluations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_evaluations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS point_in_time_universe_immutable ON nexora.point_in_time_universe;
CREATE TRIGGER point_in_time_universe_immutable
    BEFORE UPDATE OR DELETE ON nexora.point_in_time_universe
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS corporate_action_revisions_immutable ON nexora.corporate_action_revisions;
CREATE TRIGGER corporate_action_revisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.corporate_action_revisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'dataset_snapshots', 'point_in_time_universe',
        'corporate_action_revisions', 'research_experiment_registrations',
        'research_experiment_evaluations'
    ] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON nexora.%I',
                       table_name || '_tenant_isolation', table_name);
        EXECUTE format(
            'CREATE POLICY %I ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name || '_tenant_isolation', table_name
        );
    END LOOP;
END $$;

-- Runtime grants are provisioned separately to a dedicated non-owner NOBYPASSRLS role.
),
    CHECK (evaluation_kind <> 'replication' OR
           (reviewer_subject IS NOT NULL AND length(trim(reviewer_subject)) > 0
            AND independently_reproduced = true))
);
CREATE INDEX IF NOT EXISTS ix_research_evaluations_experiment
    ON nexora.research_experiment_evaluations(tenant_id, experiment_id, evaluated_at DESC);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable research evidence cannot be updated or deleted';
END;
$$;

DROP TRIGGER IF EXISTS dataset_snapshots_immutable ON nexora.dataset_snapshots;
CREATE TRIGGER dataset_snapshots_immutable
    BEFORE UPDATE OR DELETE ON nexora.dataset_snapshots
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_registrations_immutable ON nexora.research_experiment_registrations;
CREATE TRIGGER experiment_registrations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_registrations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_evaluations_immutable ON nexora.research_experiment_evaluations;
CREATE TRIGGER experiment_evaluations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_evaluations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS corporate_action_revisions_immutable ON nexora.corporate_action_revisions;
CREATE TRIGGER corporate_action_revisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.corporate_action_revisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'dataset_snapshots', 'point_in_time_universe',
        'corporate_action_revisions', 'research_experiment_registrations',
        'research_experiment_evaluations'
    ] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON nexora.%I',
                       table_name || '_tenant_isolation', table_name);
        EXECUTE format(
            'CREATE POLICY %I ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name || '_tenant_isolation', table_name
        );
    END LOOP;
END $$;

-- Runtime grants are provisioned separately to a dedicated non-owner NOBYPASSRLS role.
),
    CHECK (evaluation_kind <> 'replication' OR
           (reviewer_subject IS NOT NULL AND length(trim(reviewer_subject)) > 0
            AND independently_reproduced = true))
);
CREATE INDEX IF NOT EXISTS ix_research_evaluations_experiment
    ON nexora.research_experiment_evaluations(tenant_id, experiment_id, evaluated_at DESC);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable research evidence cannot be updated or deleted';
END;
$$;

DROP TRIGGER IF EXISTS dataset_snapshots_immutable ON nexora.dataset_snapshots;
CREATE TRIGGER dataset_snapshots_immutable
    BEFORE UPDATE OR DELETE ON nexora.dataset_snapshots
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_registrations_immutable ON nexora.research_experiment_registrations;
CREATE TRIGGER experiment_registrations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_registrations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_evaluations_immutable ON nexora.research_experiment_evaluations;
CREATE TRIGGER experiment_evaluations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_evaluations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS point_in_time_universe_immutable ON nexora.point_in_time_universe;
CREATE TRIGGER point_in_time_universe_immutable
    BEFORE UPDATE OR DELETE ON nexora.point_in_time_universe
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS corporate_action_revisions_immutable ON nexora.corporate_action_revisions;
CREATE TRIGGER corporate_action_revisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.corporate_action_revisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'dataset_snapshots', 'point_in_time_universe',
        'corporate_action_revisions', 'research_experiment_registrations',
        'research_experiment_evaluations'
    ] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON nexora.%I',
                       table_name || '_tenant_isolation', table_name);
        EXECUTE format(
            'CREATE POLICY %I ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name || '_tenant_isolation', table_name
        );
    END LOOP;
END $$;

-- Runtime grants are provisioned separately to a dedicated non-owner NOBYPASSRLS role.
),
    CHECK (evaluation_kind <> 'replication' OR
           (reviewer_subject IS NOT NULL AND length(trim(reviewer_subject)) > 0
            AND independently_reproduced = true))
);
CREATE INDEX IF NOT EXISTS ix_research_evaluations_experiment
    ON nexora.research_experiment_evaluations(tenant_id, experiment_id, evaluated_at DESC);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable research evidence cannot be updated or deleted';
END;
$$;

DROP TRIGGER IF EXISTS dataset_snapshots_immutable ON nexora.dataset_snapshots;
CREATE TRIGGER dataset_snapshots_immutable
    BEFORE UPDATE OR DELETE ON nexora.dataset_snapshots
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_registrations_immutable ON nexora.research_experiment_registrations;
CREATE TRIGGER experiment_registrations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_registrations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS experiment_evaluations_immutable ON nexora.research_experiment_evaluations;
CREATE TRIGGER experiment_evaluations_immutable
    BEFORE UPDATE OR DELETE ON nexora.research_experiment_evaluations
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();
DROP TRIGGER IF EXISTS corporate_action_revisions_immutable ON nexora.corporate_action_revisions;
CREATE TRIGGER corporate_action_revisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.corporate_action_revisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_mutation();

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'dataset_snapshots', 'point_in_time_universe',
        'corporate_action_revisions', 'research_experiment_registrations',
        'research_experiment_evaluations'
    ] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS %I ON nexora.%I',
                       table_name || '_tenant_isolation', table_name);
        EXECUTE format(
            'CREATE POLICY %I ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name || '_tenant_isolation', table_name
        );
    END LOOP;
END $$;

-- Runtime grants are provisioned separately to a dedicated non-owner NOBYPASSRLS role.
