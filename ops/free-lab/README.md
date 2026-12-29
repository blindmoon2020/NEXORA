# NEXORA Free Linux + PostgreSQL 16 Engineering Lab

**Purpose:** a disposable, synthetic-data-only engineering host for validating NEXORA migrations, tenant isolation, worker recovery and restore procedures before any funded environment is provisioned.

This is an installation kit, not evidence that a cloud host or persistent staging environment exists.

## Recommended free-first layout

1. **Compute:** Oracle Cloud Infrastructure (OCI) Always Free Ubuntu 24.04 VM, if an eligible shape is available in the account's home region. Prefer Ampere A1 (ARM64) within the Always Free allowance; verify architecture compatibility of all Python dependencies before use. The AMD E2.1.Micro option is smaller and may be insufficient for PostgreSQL integration workloads.
2. **Database:** PostgreSQL 16 installed on that VM. This gives a persistent self-managed database while the VM remains available.
3. **CI:** keep PostgreSQL 16 integration tests on GitHub Actions ephemeral service containers. They are repeatable CI environments, not persistent staging.
4. **Optional managed DB fallback:** Supabase Free or Neon Free can provide a hosted PostgreSQL endpoint, but they are not a Linux host, may sleep/scale to zero, have quotas, and must not be treated as reliable persistent staging.

Free-tier availability, eligibility, capacity, regional placement and provider terms can change. Oracle may return an out-of-capacity error; retry later or use GitHub Actions until capacity is available. Do not enter a payment method or upgrade solely to complete this lab without reviewing the provider's current terms and spending controls.

## Scope and safety boundary

- Synthetic data only. No customer PII, production credentials, real investor records, live broker credentials or live trading.
- No public PostgreSQL port. PostgreSQL listens on loopback only; use an SSH tunnel for remote administration.
- SSH must use a key. Disable password authentication after confirming key-based access in a second session.
- Do not store passwords, DSNs, HMAC roots, TLS private keys or cloud credentials in Git.
- Use a separate disposable database and LOGIN role for each test environment. Never use a PostgreSQL superuser from the application.
- Do not run a persistent Worker until migrations, least-privilege grants, tenant-bound key provisioning, TLS, monitoring and independent Security/Database review are complete.
- This VM is single-node and single-region. It is not HA, production backup, DR or an RPO/RTO guarantee.

## Provider links

- Oracle Always Free resources: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
- OCI sign-up / console: https://www.oracle.com/cloud/free/
- OCI console: https://cloud.oracle.com/
- GitHub Actions runner pricing and limits: https://docs.github.com/en/actions/concepts/billing-and-usage
- Supabase Free Postgres: https://supabase.com/pricing
- Neon pricing: https://neon.com/pricing

## OCI VM creation checklist

1. Create/sign in to an OCI Free Tier account. The home region is fixed at tenancy creation; choose a region you can actually use, preferably Frankfurt if offered and appropriate.
2. Create a Compute Instance in the **home region**, using Ubuntu 24.04 LTS and an Always Free eligible shape. For A1, stay within the documented free monthly OCPU/RAM allowance. Capacity is not guaranteed.
3. Assign a public IPv4 only if required for SSH; configure the OCI network security list/security group to allow TCP 22 only from your current public IP. Do not open TCP 5432.
4. Add your own SSH public key at instance creation. Keep the private key only on your computer.
5. Connect with the Ubuntu image's documented default user (commonly `ubuntu`), then copy this repository's `ops/free-lab/bootstrap_postgres16.sh` to the VM and run it as shown below.
6. Confirm SSH key login works before changing SSH settings. Apply OS updates and enable provider MFA.
7. Record the instance OCID, public IP and region in your private operations notes, never in this repository.

## Install on Ubuntu 24.04 LTS

From your workstation, copy the script:

```bash
scp ops/free-lab/bootstrap_postgres16.sh ubuntu@YOUR_VM_IP:/tmp/
ssh ubuntu@YOUR_VM_IP
sudo bash /tmp/bootstrap_postgres16.sh
```

The script verifies Ubuntu 24.04, installs PostgreSQL 16 from Ubuntu packages, restricts PostgreSQL to loopback, enforces SCRAM for TCP loopback authentication, enables UFW with SSH-only ingress, and verifies the service. It does not create an application user or set any database password.

## First local database setup

On the VM:

```bash
sudo -u postgres psql
```

Inside psql, create a dedicated disposable lab database and a non-superuser LOGIN role. Replace the placeholder password interactively; do not put a real secret in shell history or Git:

```sql
CREATE ROLE nexora_lab LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
\password nexora_lab
CREATE DATABASE nexora_lab OWNER nexora_lab;
\q
```

For safer secret entry, use psql's interactive `\password` command as shown. Keep the resulting DSN in a local secret file with restrictive permissions (0600), not in this repository. Do not grant this role membership in `nexora_runtime` unless a specific reviewed worker test requires it.

## Lab backup and restore verification

The following scripts create a local custom-format PostgreSQL dump, checksum and manifest, then restore it into a **new** disposable database. They require PostgreSQL 16 client tools and connection settings supplied through standard libpq environment variables or a protected passfile.

```bash
export PGHOST=127.0.0.1
export PGPORT=5432
export PGUSER=nexora_lab
export PGDATABASE=nexora_lab
export BACKUP_DIR="$HOME/nexora-lab-backups"
bash ops/free-lab/backup_lab_db.sh
```

Use the archive path printed by the backup script. Set a target database name that does not already exist; the restore script intentionally refuses to overwrite a database.

```bash
export NEXORA_RESTORE_DATABASE=nexora_restore_check
bash ops/free-lab/restore_verify_lab_db.sh "$BACKUP_DIR/nexora_lab_YYYYMMDDTHHMMSSZ.dump"
```

These lab archives are **not encrypted** and must contain synthetic data only. This is a restore smoke test, not a production backup system: encryption/key custody, offsite immutable storage, scheduled retention, independent restore witness, monitoring and RPO/RTO validation remain later engineering/funding gates.

## SSH tunnel from a workstation

PostgreSQL remains private. Open a tunnel:

```bash
ssh -N -L 55432:127.0.0.1:5432 ubuntu@YOUR_VM_IP
```

Then connect a local PostgreSQL client to `127.0.0.1:55432`. If no local client is installed, continue using GitHub Actions PostgreSQL 16 integration workflows until a client environment is available.

## Verify

```bash
sudo bash ops/free-lab/verify_postgres16_lab.sh
```

Expected checks: Ubuntu 24.04, PostgreSQL major version 16, cluster/service active, readiness succeeds, and listening addresses are loopback only. Keep the output as evidence in the environment's private operations log.

## What remains deliberately unfunded / not provisioned

- Persistent Linux VM if OCI Always Free capacity/account eligibility is unavailable.
- Managed PostgreSQL, separate database host, private network/VPN, managed TLS, KMS/HSM, immutable offsite backup, monitoring/alerting, WAF/proxy, independent restore witness, multi-zone HA and production support.
- Persistent Staging acceptance and independent Security, Risk and Database approvals.

These are explicit later funding gates. Until then, implement and test everything possible in repository CI and the disposable free lab.


## PostgreSQL 16 acceptance drills

The CI kit also runs:
- `ops/free-lab/crash_recovery_lab.sh`: a disposable PostgreSQL 16 cluster with durable-commit settings, `pg_ctl -m immediate` crash-stop, restart, committed-row verification and post-recovery write verification.
- `ops/free-lab/tenant_worker_acceptance.sh`: PostgreSQL Row-Level Security (RLS) tenant separation, cross-tenant read/write rejection, and Worker least-privilege checks.

See [POSTGRES16_ACCEPTANCE.md](POSTGRES16_ACCEPTANCE.md) for the exact evidence boundary. These tests are synthetic and do not certify production RPO/RTO, hardware-failure tolerance, or the complete NEXORA application tenant context path.
