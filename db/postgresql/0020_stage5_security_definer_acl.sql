-- Stage 5: close the default PUBLIC EXECUTE exposure for SECURITY DEFINER routines.
-- Trigger invocation does not require callers to hold EXECUTE on the trigger function.
-- Any application-facing SECURITY DEFINER routine must receive an explicit grant
-- to a narrowly scoped runtime role in reviewed deployment SQL.
DO $stage5$
DECLARE
    routine record;
BEGIN
    FOR routine IN
        SELECT n.nspname, p.proname,
               pg_get_function_identity_arguments(p.oid) AS identity_arguments
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'nexora'
           AND p.prosecdef
    LOOP
        EXECUTE format(
            'REVOKE ALL PRIVILEGES ON FUNCTION %I.%I(%s) FROM PUBLIC',
            routine.nspname, routine.proname, routine.identity_arguments
        );
    END LOOP;
END
$stage5$;

-- Runtime application roles must never own tenant tables or bypass RLS.
-- This migration deliberately does not create LOGIN identities or grant table access.
