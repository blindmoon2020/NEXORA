"""S3-compatible immutable object storage adapter.

The adapter is optional and imports boto3 only when a client is not injected.
It fails closed when versioning/Object Lock evidence is missing. Bucket creation,
versioning, Object Lock policy and IAM are provisioned out-of-band.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from .backup_provider import BackupObjectReceipt, BackupStorageError

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value) or value in {".", ".."}:
        raise ValueError(f"{field} must be a safe 1-128 character identifier")
    return value


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).replace(microsecond=0)


def _validate_endpoint(endpoint: str, *, allow_insecure: bool = False) -> str:
    """Require HTTPS for credential-bearing endpoints unless explicitly opted into local HTTP."""
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError("S3 endpoint must be a non-empty URL")
    parsed = urlsplit(endpoint)
    if (parsed.scheme not in {"https", "http"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        raise ValueError("S3 endpoint must be an absolute HTTP(S) URL without userinfo, query or fragment")
    if parsed.scheme != "https" and not (allow_insecure and parsed.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("S3 endpoint must use HTTPS; HTTP is only allowed for loopback with explicit local-test opt-in")
    return endpoint.rstrip("/")


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size

def _snapshot_file(source: Path) -> tuple[Path, str, int]:
    """Copy source bytes into a private snapshot and hash exactly those bytes."""
    fd, name = tempfile.mkstemp(prefix="nexora-s3-upload-", suffix=".snapshot")
    snapshot = Path(name)
    digest = hashlib.sha256()
    size = 0
    try:
        os.chmod(snapshot, 0o600)
        with source.open("rb") as incoming, os.fdopen(fd, "wb") as outgoing:
            while chunk := incoming.read(1024 * 1024):
                outgoing.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        return snapshot, digest.hexdigest(), size
    except Exception:
        snapshot.unlink(missing_ok=True)
        raise


@dataclass(frozen=True, slots=True)
class S3BackupConfig:
    bucket: str
    prefix: str = "nexora/backups"
    require_object_lock: bool = True
    object_lock_mode: str = "COMPLIANCE"

    def __post_init__(self) -> None:
        if not isinstance(self.bucket, str) or not self.bucket.strip() or "/" in self.bucket:
            raise ValueError("bucket must be a non-empty bucket name")
        if not isinstance(self.prefix, str) or not self.prefix or self.prefix.startswith("/") or ".." in self.prefix.split("/"):
            raise ValueError("prefix must be a normalized relative object prefix")
        if self.object_lock_mode not in {"GOVERNANCE", "COMPLIANCE"}:
            raise ValueError("object_lock_mode must be GOVERNANCE or COMPLIANCE")
        if type(self.require_object_lock) is not bool:
            raise TypeError("require_object_lock must be a strict boolean")


class S3BackupProvider:
    """Tenant-prefix isolated S3 adapter; bucket policy and IAM remain external controls."""

    def __init__(self, config: S3BackupConfig, *, client: Any | None = None) -> None:
        self.config = config
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise RuntimeError("install nexora[backup-s3] to use S3BackupProvider") from exc
            raw_endpoint = os.getenv("NEXORA_S3_ENDPOINT")
            allow_insecure = os.getenv("NEXORA_S3_ALLOW_INSECURE_ENDPOINT") == "1"
            region = os.getenv("NEXORA_S3_REGION", "us-east-1")
            access_key = os.getenv("NEXORA_S3_ACCESS_KEY_ID")
            secret_key = os.getenv("NEXORA_S3_SECRET_ACCESS_KEY")
            if not all((raw_endpoint, access_key, secret_key)):
                raise ValueError("NEXORA_S3_ENDPOINT and S3 credentials are required")
            endpoint = _validate_endpoint(raw_endpoint, allow_insecure=allow_insecure)
            client = boto3.client(
                "s3", endpoint_url=endpoint, region_name=region,
                aws_access_key_id=access_key, aws_secret_access_key=secret_key,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        self._client = client

    def _key(self, tenant_id: str, backup_id: str) -> str:
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        return f"{self.config.prefix}/{tenant}/{backup}.nxenc"

    def _object_ref(self, key: str, version_id: str) -> str:
        return f"{quote(key, safe='/._-')}#version={quote(version_id, safe='')}"

    def _parse_ref(self, tenant_id: str, object_ref: str) -> tuple[str, str]:
        if not isinstance(object_ref, str) or "#version=" not in object_ref:
            raise ValueError("object_ref must contain an explicit object version")
        encoded_key, encoded_version = object_ref.rsplit("#version=", 1)
        from urllib.parse import unquote
        key, version = unquote(encoded_key), unquote(encoded_version)
        expected_prefix = f"{self.config.prefix}/{_safe_id(tenant_id, 'tenant_id')}/"
        if not key.startswith(expected_prefix) or not version or "/" in key[len(expected_prefix):]:
            raise BackupStorageError("object reference is outside the authorized tenant prefix")
        return key, version

    def put_immutable(
        self, *, tenant_id: str, backup_id: str, source_path: Path,
        sha256: str, retention_until: datetime, legal_hold: bool = False,
    ) -> BackupObjectReceipt:
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        source = Path(source_path)
        if not source.is_file():
            raise FileNotFoundError(source)
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("sha256 must be a lowercase SHA-256 digest")
        if type(legal_hold) is not bool:
            raise TypeError("legal_hold must be a strict boolean")
        retain = _utc(retention_until, "retention_until")
        if retain <= datetime.now(timezone.utc):
            raise ValueError("retention_until must be in the future")
        snapshot, actual_digest, actual_size = _snapshot_file(source)
        if actual_digest != sha256 or actual_size < 1:
            snapshot.unlink(missing_ok=True)
            raise BackupStorageError("source bytes do not match supplied SHA-256 or are empty")

        key = self._key(tenant, backup)
        try:
            kwargs: dict[str, Any] = {
                "Bucket": self.config.bucket, "Key": key, "Metadata": {
                    "nexora-tenant-id": tenant, "nexora-backup-id": backup,
                    "nexora-sha256": actual_digest,
                },
                "ContentLength": actual_size,
            }
            if self.config.require_object_lock:
                kwargs.update(
                    ObjectLockMode=self.config.object_lock_mode,
                    ObjectLockRetainUntilDate=retain,
                )
            # Conditional creation prevents a retry from silently replacing a backup key.
            kwargs["IfNoneMatch"] = "*"
            with snapshot.open("rb") as stream:
                response = self._client.put_object(Body=stream, **kwargs)
            version = response.get("VersionId")
            if not isinstance(version, str) or not version or version == "null":
                raise BackupStorageError("provider did not return a versioned object identifier")
            if legal_hold:
                self._client.put_object_legal_hold(
                    Bucket=self.config.bucket, Key=key, VersionId=version,
                    LegalHold={"Status": "ON"},
                )
            head = self._client.head_object(Bucket=self.config.bucket, Key=key, VersionId=version)
            metadata = head.get("Metadata", {})
            if metadata.get("nexora-tenant-id") != tenant or metadata.get("nexora-backup-id") != backup:
                raise BackupStorageError("provider metadata identity mismatch")
            if metadata.get("nexora-sha256") != actual_digest or int(head.get("ContentLength", -1)) != actual_size:
                raise BackupStorageError("provider metadata digest or size mismatch")
            mode = head.get("ObjectLockMode")
            provider_retain = head.get("ObjectLockRetainUntilDate")
            if self.config.require_object_lock and (mode != self.config.object_lock_mode or provider_retain is None):
                raise BackupStorageError("provider did not confirm configured immutable retention")
            if provider_retain is None:
                provider_retain = retain
            provider_retain = _utc(provider_retain, "provider retention")
            hold_status = "OFF"
            if legal_hold:
                hold = self._client.get_object_legal_hold(
                    Bucket=self.config.bucket, Key=key, VersionId=version
                )
                hold_status = hold.get("LegalHold", {}).get("Status", "OFF")
                if hold_status != "ON":
                    raise BackupStorageError("provider did not confirm requested legal hold")
            return BackupObjectReceipt(
                tenant_id=tenant, backup_id=backup,
                object_ref=self._object_ref(key, version), version_id=version,
                etag=str(head.get("ETag", "")).strip('"') or "missing-etag",
                sha256=actual_digest, size_bytes=actual_size,
                retention_until=provider_retain,
                immutable=(mode in {"GOVERNANCE", "COMPLIANCE"}) if self.config.require_object_lock else False,
                legal_hold=(hold_status == "ON"),
            )
        except BackupStorageError:
            raise
        except Exception as exc:
            raise BackupStorageError("S3 immutable upload or evidence verification failed") from exc
        finally:
            snapshot.unlink(missing_ok=True)

    def download(
        self, *, tenant_id: str, object_ref: str, destination_path: Path,
    ) -> BackupObjectReceipt:
        tenant = _safe_id(tenant_id, "tenant_id")
        key, version = self._parse_ref(tenant, object_ref)
        destination = Path(destination_path)
        if destination.exists():
            raise FileExistsError(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".part", dir=destination.parent)
        temporary = Path(temporary_name)
        os.chmod(temporary, 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                response = self._client.get_object(
                    Bucket=self.config.bucket, Key=key, VersionId=version
                )
                body = response["Body"]
                while chunk := body.read(1024 * 1024):
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            head = self._client.head_object(Bucket=self.config.bucket, Key=key, VersionId=version)
            metadata = head.get("Metadata", {})
            backup_id = metadata.get("nexora-backup-id")
            if metadata.get("nexora-tenant-id") != tenant or not backup_id:
                raise BackupStorageError("downloaded object is not authorized for this tenant")
            digest, size = _sha256_file(temporary)
            if digest != metadata.get("nexora-sha256") or size != int(head.get("ContentLength", -1)):
                raise BackupStorageError("downloaded S3 object failed SHA-256 or size verification")
            os.link(temporary, destination)
            temporary.unlink()
            retain = head.get("ObjectLockRetainUntilDate")
            immutable = head.get("ObjectLockMode") in {"GOVERNANCE", "COMPLIANCE"}
            if self.config.require_object_lock and (not immutable or retain is None):
                raise BackupStorageError("downloaded object lacks required immutable retention evidence")
            hold_status = "OFF"
            try:
                hold = self._client.get_object_legal_hold(
                    Bucket=self.config.bucket, Key=key, VersionId=version
                )
                hold_status = hold.get("LegalHold", {}).get("Status", "OFF")
            except Exception:
                # Object Lock support does not imply Legal Hold API support.
                # Unknown hold state is never reported as enabled; callers that
                # require Legal Hold must reject this receipt.
                hold_status = "OFF"
            return BackupObjectReceipt(
                tenant_id=tenant, backup_id=backup_id, object_ref=object_ref,
                version_id=version, etag=str(head.get("ETag", "")).strip('"') or "missing-etag",
                sha256=digest, size_bytes=size,
                retention_until=_utc(retain, "provider retention") if retain else datetime.now(timezone.utc),
                immutable=immutable, legal_hold=(hold_status == "ON"),
            )
        except BackupStorageError:
            temporary.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)
            raise
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)
            raise BackupStorageError("S3 download or evidence verification failed") from exc


    def lookup_existing(
        self, *, tenant_id: str, backup_id: str, require_legal_hold: bool = False,
    ) -> BackupObjectReceipt | None:
        """Find a deterministic immutable object without assuming the retry's new ciphertext digest."""
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        if type(require_legal_hold) is not bool:
            raise TypeError("require_legal_hold must be a strict boolean")
        key = self._key(tenant, backup)
        try:
            head = self._client.head_object(Bucket=self.config.bucket, Key=key)
        except Exception as exc:
            response = getattr(exc, "response", {})
            error = response.get("Error", {}) if isinstance(response, dict) else {}
            metadata = response.get("ResponseMetadata", {}) if isinstance(response, dict) else {}
            code = str(error.get("Code", ""))
            status = metadata.get("HTTPStatusCode")
            if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
                return None
            raise BackupStorageError("deterministic S3 destination lookup failed") from exc
        object_metadata = head.get("Metadata", {})
        digest = object_metadata.get("nexora-sha256") if isinstance(object_metadata, dict) else None
        size = head.get("ContentLength")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise BackupStorageError("existing destination has no valid recorded SHA-256")
        if isinstance(size, bool) or not isinstance(size, int) or size < 1:
            raise BackupStorageError("existing destination has an invalid content length")
        return self.get_existing(
            tenant_id=tenant, backup_id=backup, expected_sha256=digest,
            expected_size_bytes=size, require_legal_hold=require_legal_hold,
        )

    def get_existing(
        self, *, tenant_id: str, backup_id: str,
        expected_sha256: str, expected_size_bytes: int,
        require_legal_hold: bool = False,
    ) -> BackupObjectReceipt:
        """Reconcile a prior conditional upload after a worker crash.

        The deterministic tenant/backup key is inspected without creating a new
        version. The returned receipt is accepted only when identity, digest,
        size, versioning and requested retention controls match.
        """
        tenant = _safe_id(tenant_id, "tenant_id")
        backup = _safe_id(backup_id, "backup_id")
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 digest")
        if isinstance(expected_size_bytes, bool) or not isinstance(expected_size_bytes, int) or expected_size_bytes < 1:
            raise ValueError("expected_size_bytes must be a positive integer")
        if type(require_legal_hold) is not bool:
            raise TypeError("require_legal_hold must be a strict boolean")
        key = self._key(tenant, backup)
        try:
            head = self._client.head_object(Bucket=self.config.bucket, Key=key)
            version = head.get("VersionId")
            metadata = head.get("Metadata", {})
            if not isinstance(version, str) or not version or version == "null":
                raise BackupStorageError("existing backup object is not versioned")
            if (
                metadata.get("nexora-tenant-id") != tenant
                or metadata.get("nexora-backup-id") != backup
                or metadata.get("nexora-sha256") != expected_sha256
                or int(head.get("ContentLength", -1)) != expected_size_bytes
            ):
                raise BackupStorageError("existing object does not match the reserved rewrap identity")
            mode = head.get("ObjectLockMode")
            retain = head.get("ObjectLockRetainUntilDate")
            immutable = mode in {"GOVERNANCE", "COMPLIANCE"} and retain is not None
            if self.config.require_object_lock and (mode != self.config.object_lock_mode or not immutable):
                raise BackupStorageError("existing object lacks configured immutable retention")
            legal_hold = False
            if require_legal_hold:
                hold = self._client.get_object_legal_hold(
                    Bucket=self.config.bucket, Key=key, VersionId=version
                )
                legal_hold = hold.get("LegalHold", {}).get("Status") == "ON"
                if not legal_hold:
                    raise BackupStorageError("existing object lacks required legal hold")
            elif self.config.require_object_lock:
                try:
                    hold = self._client.get_object_legal_hold(
                        Bucket=self.config.bucket, Key=key, VersionId=version
                    )
                    legal_hold = hold.get("LegalHold", {}).get("Status") == "ON"
                except Exception:
                    legal_hold = False
            if retain is None:
                raise BackupStorageError("existing object has no provider retention timestamp")
            return BackupObjectReceipt(
                tenant_id=tenant,
                backup_id=backup,
                object_ref=self._object_ref(key, version),
                version_id=version,
                etag=str(head.get("ETag", "")).strip('"') or "missing-etag",
                sha256=expected_sha256,
                size_bytes=expected_size_bytes,
                retention_until=_utc(retain, "provider retention"),
                immutable=immutable,
                legal_hold=legal_hold,
            )
        except BackupStorageError:
            raise
        except Exception as exc:
            raise BackupStorageError("existing S3 backup object could not be reconciled") from exc
