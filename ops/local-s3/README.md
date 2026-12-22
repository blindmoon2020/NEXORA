# NEXORA Local S3-Compatible Test Environment

This profile runs the existing S3 backup integration tests against a local SeaweedFS S3 endpoint. It does not require Docker. It is intended for synthetic test data only.

## Prerequisites

- Windows 10/11 with Command Prompt.
- Python 3.12 available as `python`.
- A local NEXORA checkout with dependencies installed:
  ```cmd
  python -m pip install -e ".[dev,backup-s3,security]"
  ```
- SeaweedFS **4.51** Windows x64 binary (`weed.exe`), matching the disposable CI image used by the S3 integration workflow. Download the [pinned official Windows release archive](https://github.com/seaweedfs/seaweedfs/releases/download/4.51/windows_amd64.zip), extract it, and verify its SHA-256 with Command Prompt:
  ```cmd
  certutil -hashfile windows_amd64.zip SHA256
  ```
  Expected SHA-256:
  ```
  08866a53e1bdd5378ee9880f8ee30d981d1bbb6ae22ee1897deb17ff87f8d2fb
  ```
  Add the directory containing `weed.exe` to `PATH`, or set `NEXORA_SEAWEEDFS_BIN` to its full executable path.

## Start the local object store

Open Command Prompt in the repository and run:

```cmd
ops\local-s3\start-seaweedfs.cmd
```

Keep this window open. The S3 API listens on `http://127.0.0.1:8333`. The test data directory is `ops\local-s3\data`.

Open a **second** Command Prompt in the repository and run:

```cmd
ops\local-s3\run-s3-tests.cmd
```

The runner executes:
- `tests/integration/test_s3_object_lock.py`
- `tests/integration/test_s3_encrypted_backup_roundtrip.py`
- `tests/test_s3_backup_provider.py`

It writes a JUnit report to `ops\local-s3\artifacts\s3-integration.xml`. Exit code 0 means the selected tests passed; any skip must still be reviewed in the pytest output and must not be counted as a pass.

Stop SeaweedFS with Ctrl+C in the first window.

## Security boundary

- Credentials in these scripts are fixed disposable local test values. They are not production credentials and must never be reused.
- HTTP is permitted only for the loopback address `127.0.0.1` with the explicit local-test opt-in. Do not copy this setting into shared, staging, or production environments.
- Use only generated synthetic files. Never use customer backups, real account data, private keys, or production database dumps.
- Do not expose port 8333 to the LAN or public internet.
- Test-created buckets and retained object versions remain under `ops\local-s3\data`. After stopping the server, delete that directory only when you are certain it contains disposable test data and no evidence you need to preserve.

## What this proves — and what it does not

A successful run proves that the selected NEXORA S3 adapter tests work against this local SeaweedFS version and configuration. It does **not** prove Cloudflare R2 behavior, remote-provider IAM separation, independent off-site recovery, cross-region durability, or production RPO/RTO. Those require a separately approved external test target and independent restore evidence.

## External-provider portability

The application continues to use the existing `S3BackupProvider` interface. Moving to an external S3-compatible endpoint should require environment configuration and provider-specific acceptance tests, not a second application-level backup implementation. R2 Bucket Lock is a separate Cloudflare control-plane concern and must be configured and read back independently; generic S3 Object Lock success is not sufficient evidence for R2 retention.
