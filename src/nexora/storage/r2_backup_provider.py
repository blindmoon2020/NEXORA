"""Cloudflare R2 S3-compatible data-plane adapter.

This adapter uses create-only object writes and verifies downloaded bytes.
R2 bucket-lock policy is prefix-scoped: its observation is recorded as
PREFIX_POLICY_OBSERVED, never promoted to OBJECT_ENFORCED. Consequently the
v2 immutable-backup validator intentionally rejects this evidence until a
provider capability can prove object-level enforcement.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from .backup_provider import BackupStorageError
from .backup_receipt_v2 import (
    BackupObjectReceiptV2,
    BackupRetentionEvidence,
    LegalHoldState,
    RetentionEvidenceKind,
    RetentionEvidenceScope,
    new_object_id,
)
from .r2_control_plane import R2BucketLockPolicyVerifier

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ACCOUNT_ID = re.compile(r"^[0-9a-f]{32}$")


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value) or value in {".", ".."}:
        raise ValueError(f"{field} must be a safe 1-128 character identifier")
    return value


def _endpoint(value: str, *, account_id: str, allow_local_http: bool) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("endpoint_url is required")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("R2 endpoint has an invalid port") from exc
    if (parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        raise ValueError("R2 endpoint must not contain credentials, query or fragment")
    production_host = f"{account_id}.r2.cloudflarestorage.com"
    local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    if (parsed.scheme == "https" and parsed.hostname == production_host
            and parsed.path in {"", "/"} and port in (None, 443)):
        return value.rstrip("/")
    if (allow_local_http and parsed.scheme == "http" and local and port == 8787
            and parsed.path == "/cdn-cgi/local/r2/s3"):
        return value.rstrip("/")
    raise ValueError("R2 endpoint must be the account HTTPS endpoint or explicitly enabled Local R2 loopback endpoint")



def _etag(value: Any) -> str:
    if (not isinstance(value, str) or not value or len(value) > 512
            or not value.isascii()
            or any(ord(char) < 33 or ord(char) > 126 for char in value)
            or ";object-id:" in value):
        raise BackupStorageError("R2 returned an invalid ETag conditional validator")
    return value


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _snapshot(path: Path) -> tuple[Path, str, int]:
    fd, name = tempfile.mkstemp(prefix="nexora-r2-", suffix=".snapshot")
    target = Path(name)
    digest = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(fd, "wb") as output:
            os.chmod(target, 0o600)
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            output.flush()
            os.fsync(output.fileno())
        return target, digest.hexdigest(), size
    except Exception:
        target.unlink(missing_ok=True)
        raise


@dataclass(frozen=True, slots=True)
class R2BackupConfig:
    account_id: str
    bucket: str
    endpoint_url: str
    prefix: str = "nexora/backups"
    allow_local_http: bool = False
    region: str = "auto"

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, str) or not _ACCOUNT_ID.fullmatch(self.account_id):
            raise ValueError("account_id must be a 32-character lowercase hex ID")
        if not isinstance(self.bucket, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", self.bucket):
            raise ValueError("bucket must be a normalized R2 bucket name")
        if (not isinstance(self.prefix, str) or not self.prefix or self.prefix.startswith("/")
                or any(part in {"", ".", ".."} or not re.fullmatch(r"[A-Za-z0-9._=-]+", part)
                       for part in self.prefix.split("/"))):
            raise ValueError("prefix must be a normalized relative object prefix")
        if type(self.allow_local_http) is not bool:
            raise TypeError("allow_local_http must be a strict boolean")
        if self.region != "auto":
            raise ValueError("R2 S3 region must be 'auto'")
        _endpoint(self.endpoint_url, account_id=self.account_id, allow_local_http=self.allow_local_http)

    def validated_endpoint(self) -> str:
        return _endpoint(self.endpoint_url, account_id=self.account_id, allow_local_http=self.allow_local_http)


class CloudflareR2BackupProvider:
    """R2 data-plane adapter returning truthful provider-neutral v2 receipts."""

    provider_id = "cloudflare-r2"

    def __init__(
        self,
        config: R2BackupConfig,
        *,
        client: Any | None = None,
        lock_verifier: R2BucketLockPolicyVerifier | None = None,
    ) -> None:
        if not isinstance(config, R2BackupConfig):
            raise TypeError("R2BackupConfig is required")
        self.config = config
        if lock_verifier is not None:
            if (getattr(lock_verifier, "account_id", None) != config.account_id
                    or getattr(lock_verifier, "bucket", None) != config.bucket):
                raise ValueError("R2 lock verifier account and bucket must match the Data Plane configuration")
        self._lock_verifier = lock_verifier
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise RuntimeError("install nexora[backup-s3] to use the R2 S3-compatible adapter") from exc
            access = os.getenv("NEXORA_R2_ACCESS_KEY_ID")
            secret = os.getenv("NEXORA_R2_SECRET_ACCESS_KEY")
            if not access or not secret:
                raise ValueError("NEXORA_R2_ACCESS_KEY_ID and NEXORA_R2_SECRET_ACCESS_KEY are required")
            client = boto3.client(
                "s3", endpoint_url=config.validated_endpoint(), region_name=config.region,
                aws_access_key_id=access, aws_secret_access_key=secret,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        self._client = client

    def _key(self, tenant_id: str, backup_id: str) -> str:
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        return f"{self.config.prefix}/{tenant}/{backup}.nxenc"

    def put_backup(
        self,
        *,
        tenant_id: str,
        backup_id: str,
        source_path: Path,
        sha256: str,
        retention_seconds: int,
        now: datetime | None = None,
    ) -> BackupObjectReceiptV2:
        """Create an object once; report prefix-policy observation separately from object WORM."""
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("sha256 must be a lowercase SHA-256 digest")
        if isinstance(retention_seconds, bool) or not isinstance(retention_seconds, int) or retention_seconds <= 0:
            raise ValueError("retention_seconds must be a positive integer")
        observed = datetime.now(timezone.utc) if now is None else now
        if not isinstance(observed, datetime) or observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        observed = observed.astimezone(timezone.utc)
        source = Path(source_path)
        if not source.is_file():
            raise FileNotFoundError(source)
        snapshot, actual_digest, actual_size = _snapshot(source)
        if actual_digest != sha256 or actual_size < 1:
            snapshot.unlink(missing_ok=True)
            raise BackupStorageError("source snapshot does not match supplied SHA-256 or is empty")

        key = self._key(tenant, backup)
        object_id = new_object_id()
        try:
            with snapshot.open("rb") as stream:
                response = self._client.put_object(
                    Bucket=self.config.bucket,
                    Key=key,
                    Body=stream,
                    ContentLength=actual_size,
                    Metadata={
                        "nexora-tenant-id": tenant,
                        "nexora-backup-id": backup,
                        "nexora-sha256": actual_digest,
                        "nexora-object-id": object_id,
                    },
                    IfNoneMatch="*",
                )
            head = self._client.head_object(Bucket=self.config.bucket, Key=key)
            metadata = head.get("Metadata", {})
            if (metadata.get("nexora-tenant-id") != tenant
                    or metadata.get("nexora-backup-id") != backup
                    or metadata.get("nexora-sha256") != actual_digest
                    or metadata.get("nexora-object-id") != object_id
                    or int(head.get("ContentLength", -1)) != actual_size):
                raise BackupStorageError("R2 object metadata identity, digest or size mismatch")
            put_etag = response.get("ETag") if isinstance(response, Mapping) else None
            head_etag = _etag(head.get("ETag"))
            if put_etag is not None and _etag(put_etag) != head_etag:
                raise BackupStorageError("R2 PUT and HEAD ETag validators disagree")
            etag = head_etag
            # ETags may repeat for identical content. Bind the validator to this
            # unique NEXORA object identity so the receipt token is generation-specific.
            generation = f"r2-etag:{etag};object-id:{object_id}"

            evidence = BackupRetentionEvidence(
                kind=RetentionEvidenceKind.UNKNOWN,
                scope=RetentionEvidenceScope.NONE,
                observed_at=observed,
                legal_hold=LegalHoldState.UNSUPPORTED,
                source_reference="R2 S3 Data Plane; no object-level retention proof",
            )
            created = head.get("LastModified")
            if self._lock_verifier is not None and isinstance(created, datetime):
                try:
                    lock = self._lock_verifier.verify_object_retention(
                        object_key=key, retention_seconds=retention_seconds,
                        now=observed, object_created_at=created,
                    )
                    evidence = BackupRetentionEvidence(
                        kind=RetentionEvidenceKind.PREFIX_POLICY_OBSERVED,
                        scope=RetentionEvidenceScope.PREFIX,
                        observed_at=lock.observed_at,
                        retention_until=lock.conservative_retention_until,
                        policy_sha256=lock.policy_sha256,
                        legal_hold=LegalHoldState.UNSUPPORTED,
                        source_reference="R2 bucket-lock prefix rules: " + ",".join(lock.matched_rule_ids),
                    )
                except BackupStorageError:
                    # Preserve the successful data write but never claim retention.
                    pass
            return BackupObjectReceiptV2(
                tenant_id=tenant, backup_id=backup, object_id=object_id,
                object_locator=key, provider_id=self.provider_id,
                provider_version_id=None, generation_token=generation,
                content_sha256=actual_digest, size_bytes=actual_size, retention=evidence,
            )
        except BackupStorageError:
            raise
        except Exception as exc:
            raise BackupStorageError("R2 create-only upload or evidence verification failed") from exc
        finally:
            snapshot.unlink(missing_ok=True)

    def download(
        self,
        *,
        tenant_id: str,
        receipt: BackupObjectReceiptV2,
        destination_path: Path,
    ) -> BackupObjectReceiptV2:
        tenant = _safe_id(tenant_id, "tenant_id")
        if not isinstance(receipt, BackupObjectReceiptV2):
            raise TypeError("BackupObjectReceiptV2 is required")
        if receipt.provider_id != self.provider_id or receipt.tenant_id != tenant:
            raise BackupStorageError("R2 receipt provider or tenant identity mismatch")
        expected_key = self._key(tenant, receipt.backup_id)
        if receipt.object_locator != expected_key or receipt.provider_version_id is not None:
            raise BackupStorageError("R2 receipt locator or provider-version semantics are invalid")
        token_prefix = "r2-etag:"
        token_separator = ";object-id:"
        if not isinstance(receipt.generation_token, str) or not receipt.generation_token.startswith(token_prefix) or token_separator not in receipt.generation_token:
            raise BackupStorageError("R2 receipt lacks a valid bound generation token")
        etag, token_object_id = receipt.generation_token[len(token_prefix):].split(token_separator, 1)
        if token_object_id != receipt.object_id:
            raise BackupStorageError("R2 generation token is not bound to the receipt object identity")
        _etag(etag)
        destination = Path(destination_path)
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".part", dir=destination.parent)
        temporary = Path(name)
        linked = False
        try:
            with os.fdopen(fd, "wb") as stream:
                os.chmod(temporary, 0o600)
                response = self._client.get_object(
                    Bucket=self.config.bucket, Key=expected_key, IfMatch=etag,
                )
                body = response["Body"]
                while chunk := body.read(1024 * 1024):
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            digest, size = _hash_file(temporary)
            if digest != receipt.content_sha256 or size != receipt.size_bytes:
                raise BackupStorageError("downloaded R2 bytes failed SHA-256 or size verification")
            head = self._client.head_object(Bucket=self.config.bucket, Key=expected_key)
            metadata = head.get("Metadata", {})
            head_etag = _etag(head.get("ETag"))
            head_generation = f"r2-etag:{head_etag};object-id:{receipt.object_id}"
            if (metadata.get("nexora-tenant-id") != tenant
                    or metadata.get("nexora-backup-id") != receipt.backup_id
                    or metadata.get("nexora-sha256") != digest
                    or metadata.get("nexora-object-id") != receipt.object_id
                    or int(head.get("ContentLength", -1)) != size
                    or head_generation != receipt.generation_token):
                raise BackupStorageError("downloaded R2 object identity or generation changed")
            os.link(temporary, destination)
            linked = True
            temporary.unlink()
            return receipt
        except BackupStorageError:
            temporary.unlink(missing_ok=True)
            if linked:
                destination.unlink(missing_ok=True)
            raise
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            if linked:
                destination.unlink(missing_ok=True)
            raise BackupStorageError("R2 download or identity verification failed") from exc
