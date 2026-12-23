"""Cloudflare R2 S3 data-plane adapter using provider-neutral v2 receipts.

Bucket-lock rules are observed through the separate read-only control-plane verifier.
A prefix policy observation is deliberately NOT promoted to object-level enforcement.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib, os
from pathlib import Path
import re, tempfile
from typing import Any
from urllib.parse import urlsplit

from nexora.storage.backup_provider import BackupStorageError
from nexora.storage.backup_receipt_v2 import (
    BackupObjectReceiptV2, BackupRetentionEvidence, LegalHoldState,
    RetentionEvidenceKind, RetentionEvidenceScope, new_object_id,
)
from nexora.storage.r2_control_plane import R2BucketLockPolicyVerifier

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")

def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value) or value in {".", ".."}:
        raise ValueError(f"{field} must be a safe 1-128 character identifier")
    return value

def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).replace(microsecond=0)

def _endpoint(value: str, *, allow_insecure_loopback: bool) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("R2 endpoint must be a non-empty URL")
    parsed = urlsplit(value)
    if (parsed.scheme not in {"https", "http"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        raise ValueError("R2 endpoint must be an absolute HTTP(S) URL without credentials, query or fragment")
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (allow_insecure_loopback and loopback):
        raise ValueError("R2 endpoint must use HTTPS; HTTP is allowed only for explicitly enabled loopback tests")
    return value.rstrip("/")

@dataclass(frozen=True, slots=True)
class R2BackupConfig:
    endpoint_url: str
    bucket: str
    prefix: str = "nexora/backups"
    region: str = "auto"
    allow_insecure_loopback: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "endpoint_url", _endpoint(
            self.endpoint_url, allow_insecure_loopback=self.allow_insecure_loopback
        ))
        if not isinstance(self.bucket, str) or not _BUCKET_NAME.fullmatch(self.bucket):
            raise ValueError("bucket must be a valid normalized R2 bucket name")
        if (not isinstance(self.prefix, str) or not self.prefix or self.prefix.startswith("/")
                or any(part in {"", ".", ".."} or not re.fullmatch(r"[A-Za-z0-9._=-]+", part)
                       for part in self.prefix.split("/"))):
            raise ValueError("prefix must be a normalized relative object prefix")
        if not isinstance(self.region, str) or not self.region.strip():
            raise ValueError("region is required")
        if type(self.allow_insecure_loopback) is not bool:
            raise TypeError("allow_insecure_loopback must be a strict boolean")

class R2BackupProvider:
    """R2 S3 data-plane adapter; retention remains prefix-policy evidence only."""
    def __init__(self, config: R2BackupConfig, *,
                 policy_verifier: R2BucketLockPolicyVerifier, client: Any | None = None) -> None:
        if not isinstance(config, R2BackupConfig):
            raise TypeError("R2BackupConfig is required")
        if not isinstance(policy_verifier, R2BucketLockPolicyVerifier):
            raise TypeError("read-only R2BucketLockPolicyVerifier is required")
        self.config, self._policy_verifier = config, policy_verifier
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise RuntimeError("install nexora[backup-s3] to use the R2 S3 adapter") from exc
            access_key, secret_key = os.getenv("NEXORA_R2_ACCESS_KEY_ID"), os.getenv("NEXORA_R2_SECRET_ACCESS_KEY")
            if not access_key or not secret_key:
                raise ValueError("NEXORA_R2_ACCESS_KEY_ID and NEXORA_R2_SECRET_ACCESS_KEY are required")
            client = boto3.client(
                "s3", endpoint_url=config.endpoint_url, region_name=config.region,
                aws_access_key_id=access_key, aws_secret_access_key=secret_key,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        self._client = client

    def _key(self, tenant_id: str, backup_id: str) -> str:
        return f"{self.config.prefix}/{_safe_id(tenant_id, 'tenant_id')}/{_safe_id(backup_id, 'backup_id')}.nxenc"

    def _validate_key(self, tenant_id: str, key: str) -> None:
        expected = f"{self.config.prefix}/{_safe_id(tenant_id, 'tenant_id')}/"
        if (not isinstance(key, str) or not key.startswith(expected) or key.startswith("/")
                or any(part in {"", ".", ".."} for part in key.split("/"))):
            raise BackupStorageError("R2 object locator is outside the authorized tenant prefix")

    def put_immutable(self, *, tenant_id: str, backup_id: str, source_path: Path,
                      sha256: str, retention_until: datetime,
                      now: datetime | None = None) -> BackupObjectReceiptV2:
        tenant, backup = _safe_id(tenant_id, "tenant_id"), _safe_id(backup_id, "backup_id")
        source = Path(source_path)
        if not source.is_file():
            raise FileNotFoundError(source)
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("sha256 must be a lowercase SHA-256 digest")
        observed, retain = _utc(now or datetime.now(timezone.utc), "now"), _utc(retention_until, "retention_until")
        if retain <= observed:
            raise ValueError("retention_until must be in the future")
        seconds = int((retain - observed).total_seconds())
        if seconds <= 0:
            raise ValueError("retention period must be at least one second")
        key = self._key(tenant, backup)
        policy = self._policy_verifier.verify_object_retention(
            object_key=key, retention_seconds=seconds, now=observed,
        )
        if policy.bucket != self.config.bucket:
            raise BackupStorageError("R2 lock policy was observed for a different bucket")
        fd, name = tempfile.mkstemp(prefix="nexora-r2-", suffix=".snapshot")
        snapshot = Path(name)
        digest, size = hashlib.sha256(), 0
        try:
            with source.open("rb") as incoming, os.fdopen(fd, "wb") as outgoing:
                while chunk := incoming.read(1024 * 1024):
                    outgoing.write(chunk); digest.update(chunk); size += len(chunk)
                outgoing.flush(); os.fsync(outgoing.fileno())
            if size < 1 or digest.hexdigest() != sha256:
                raise BackupStorageError("source snapshot does not match the supplied SHA-256 or is empty")
            object_id = new_object_id()
            metadata = {"nexora-tenant-id": tenant, "nexora-backup-id": backup,
                        "nexora-sha256": sha256, "nexora-object-id": object_id}
            with snapshot.open("rb") as stream:
                response = self._client.put_object(
                    Bucket=self.config.bucket, Key=key, Body=stream,
                    ContentLength=size, Metadata=metadata, IfNoneMatch="*",
                )
            head = self._client.head_object(Bucket=self.config.bucket, Key=key)
            actual = head.get("Metadata", {})
            if (actual.get("nexora-tenant-id") != tenant or actual.get("nexora-backup-id") != backup
                    or actual.get("nexora-sha256") != sha256 or actual.get("nexora-object-id") != object_id
                    or int(head.get("ContentLength", -1)) != size):
                raise BackupStorageError("R2 object metadata or size verification failed")
            post_policy = self._policy_verifier.verify_object_retention(
                object_key=key, retention_seconds=seconds, now=datetime.now(timezone.utc),
            )
            if post_policy.bucket != self.config.bucket or post_policy.policy_sha256 != policy.policy_sha256:
                raise BackupStorageError("R2 bucket-lock policy changed during the upload")
            etag = response.get("ETag") or head.get("ETag")
            if isinstance(etag, str):
                etag = etag.strip('"') or None
            evidence = BackupRetentionEvidence(
                kind=RetentionEvidenceKind.PREFIX_POLICY_OBSERVED,
                scope=RetentionEvidenceScope.PREFIX, observed_at=observed,
                policy_sha256=policy.policy_sha256, legal_hold=LegalHoldState.UNKNOWN,
                source_reference="cloudflare-r2-bucket-lock-prefix-policy",
            )
            # Never fabricate a provider version or object-level enforcement proof.
            return BackupObjectReceiptV2(
                tenant_id=tenant, backup_id=backup, object_id=object_id,
                object_locator=key, provider_id="cloudflare-r2",
                provider_version_id=None, generation_token=etag,
                content_sha256=sha256, size_bytes=size, retention=evidence,
            )
        except BackupStorageError:
            raise
        except Exception as exc:
            raise BackupStorageError("R2 upload or post-upload verification failed") from exc
        finally:
            snapshot.unlink(missing_ok=True)

    def download(self, *, tenant_id: str, receipt: BackupObjectReceiptV2,
                 destination_path: Path) -> BackupObjectReceiptV2:
        if not isinstance(receipt, BackupObjectReceiptV2):
            raise TypeError("BackupObjectReceiptV2 is required")
        if receipt.provider_id != "cloudflare-r2" or receipt.tenant_id != tenant_id:
            raise BackupStorageError("R2 receipt provider or tenant identity mismatch")
        if receipt.provider_version_id is not None:
            raise BackupStorageError("R2 receipt must not invent a provider version identifier")
        self._validate_key(tenant_id, receipt.object_locator)
        if receipt.object_locator != self._key(tenant_id, receipt.backup_id):
            raise BackupStorageError("R2 object locator does not match the receipt backup identity")
        destination = Path(destination_path)
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".part", dir=destination.parent)
        temporary, digest, size = Path(name), hashlib.sha256(), 0
        try:
            response = self._client.get_object(Bucket=self.config.bucket, Key=receipt.object_locator)
            with os.fdopen(fd, "wb") as stream:
                body = response["Body"]
                while chunk := body.read(1024 * 1024):
                    stream.write(chunk); digest.update(chunk); size += len(chunk)
                stream.flush(); os.fsync(stream.fileno())
            if digest.hexdigest() != receipt.content_sha256 or size != receipt.size_bytes:
                raise BackupStorageError("downloaded R2 bytes failed SHA-256 or size verification")
            metadata = response.get("Metadata")
            if (not isinstance(metadata, dict)
                    or metadata.get("nexora-tenant-id") != receipt.tenant_id
                    or metadata.get("nexora-backup-id") != receipt.backup_id
                    or metadata.get("nexora-sha256") != receipt.content_sha256
                    or metadata.get("nexora-object-id") != receipt.object_id):
                raise BackupStorageError("downloaded R2 object identity or metadata mismatch")
            os.replace(temporary, destination)
            return receipt
        except BackupStorageError:
            temporary.unlink(missing_ok=True); raise
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            raise BackupStorageError("R2 download or verification failed") from exc
