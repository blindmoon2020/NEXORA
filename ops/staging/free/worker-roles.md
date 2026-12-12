# Free local PostgreSQL worker role provisioning

This is a local engineering/Staging template, not a deployed service or production credential setup.

1. Start the existing PostgreSQL 16 Compose service from this directory after copying `.env.example` to an untracked `.env` and setting a unique disposable local password.
2. Apply all reviewed migrations using the repository migration runner.
3. Apply `worker-roles.sql` as the local bootstrap administrator. It creates two NOLOGIN, non-superuser, NOBYPASSRLS, NOINHERIT roles:
   - `nexora_runtime`: SELECT/INSERT on outbox and inbox, INSERT on quarantine, UPDATE only on outbox state/lease/retry/delivery columns, and EXECUTE on the validated audit-append routine. It has no direct INSERT or sequence privilege on the audit table.
   - `nexora_operations_runtime`: SELECT on outbox/quarantine, UPDATE only on outbox state/lease/retry/delivery columns and quarantine release-attestation columns, and EXECUTE on the validated audit-append routine. It has no direct INSERT or sequence privilege on the audit table.
4. Provision separate LOGIN identities outside GitHub and outside the repository. Grant each login only membership in its corresponding NOLOGIN role. Never share the worker login with the operations service.
5. Apply only the additional per-handler table grants that have been reviewed for tenant RLS and business-effect idempotency.

The worker must connect with `current_user=nexora_runtime`; the operations service must connect with `current_user=nexora_operations_runtime`. The code checks worker privilege flags and role memberships at startup. The operations service additionally enforces the authenticated `outbox:quarantine:release` scope and a release-evidence digest.

The SQL file contains no passwords, login users, cloud credentials or customer data. It does not configure TLS certificates, network ingress, a process manager, backups, KMS/HSM or monitoring. Those remain separate deployment gates. Do not expose this local PostgreSQL port to the public internet.
