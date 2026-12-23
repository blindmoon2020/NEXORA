"""Read-only Cloudflare R2 bucket-lock policy verification.

This adapter never creates buckets and never mutates bucket lock rules. R2's
lock configuration is a destructive whole-policy replacement API, so policy
changes remain a separately authorized administrative operation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import re
import ssl
from typing import Any, Mapping
from urllib.parse import urlsplit

from nexora.storage.backup_provider import BackupStorageError


_ACCOUNT_ID = re.compile(r"^[0-9a-f]{32}$")
_BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
_SAFE_PREFIX_PART = re.compile(r"^[A-Za-z0-9._=-]+$")
_LOCK_PATH = re.compile(
    r"^/client/v4/accounts/[0-9a-f]{32}/r2/buckets/"
    r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]/lock$"
)


@dataclass(frozen=True, slots=True)
class R2BucketLockEvidence:
    bucket: str
    object_key: str
    required_prefix: str
    required_retention_seconds: int
    matched_rule_ids: tuple[str, ...]
    policy_sha256: str
    observed_at: datetime
    conservative_retention_until: datetime | None
    indefinite: bool


class R2ControlPlaneTransport:
    """HTTPS-only transport pinned to Cloudflare's public API hostname."""

    _MAX_RESPONSE_BYTES = 1_048_576

    def get_json(
        self, url: str, *, headers: Mapping[str, str], timeout: float
    ) -> Mapping[str, Any]:
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.hostname != "api.cloudflare.com"
                or parsed.username is not None
                or parsed.password is not None
                or parsed.port is not None
                or parsed.query
                or parsed.fragment
                or not _LOCK_PATH.fullmatch(parsed.path)
            ):
                raise BackupStorageError(
                    "Cloudflare R2 control-plane URL is not an approved HTTPS endpoint"
                )
            connection = http.client.HTTPSConnection(
                "api.cloudflare.com",
                timeout=timeout,
                context=ssl.create_default_context(),
            )
            try:
                connection.request("GET", parsed.path, headers=dict(headers))
                response = connection.getresponse()
                if response.status < 200 or response.status >= 300:
                    raise BackupStorageError(
                        "Cloudflare R2 control-plane returned an unsuccessful HTTP status"
                    )
                payload = response.read(self._MAX_RESPONSE_BYTES + 1)
                if len(payload) > self._MAX_RESPONSE_BYTES:
                    raise BackupStorageError(
                        "Cloudflare R2 control-plane response exceeded the size limit"
                    )
            finally:
                connection.close()
        except BackupStorageError:
            raise
        except (OSError, http.client.HTTPException, TimeoutError, ValueError) as exc:
            raise BackupStorageError(
                "Cloudflare R2 control-plane request failed"
            ) from exc
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupStorageError(
                "Cloudflare R2 control-plane returned invalid JSON"
            ) from exc
        if not isinstance(decoded, dict):
            raise BackupStorageError(
                "Cloudflare R2 control-plane response must be an object"
            )
        return decoded

class CloudflareR2ControlPlaneClient:
    """Read-only client for the R2 bucket-lock rules endpoint."""

    def __init__(
        self,
        *,
        account_id: str,
        bucket: str,
        api_token: str,
        transport: Any | None = None,
        timeout: float = 5.0,
        jurisdiction: str = "default",
    ) -> None:
        if not isinstance(account_id, str) or not _ACCOUNT_ID.fullmatch(account_id):
            raise ValueError("account_id must be a 32-character lowercase hex ID")
        if not isinstance(bucket, str) or not _BUCKET_NAME.fullmatch(bucket):
            raise ValueError("bucket must be a valid normalized R2 bucket name")
        if (
            not isinstance(api_token, str)
            or not api_token
            or not api_token.isascii()
            or any(ord(char) < 33 or ord(char) > 126 for char in api_token)
        ):
            raise ValueError("api_token must be a non-empty printable ASCII secret")
        if not isinstance(jurisdiction, str) or jurisdiction not in {
            "default", "eu", "us", "fedramp", "fedramp-high"
        }:
            raise ValueError("jurisdiction is not a supported R2 jurisdiction")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 30:
            raise ValueError("timeout must be greater than zero and at most 30 seconds")
        self._account_id = account_id
        self._bucket = bucket
        self._api_token = api_token
        self._transport = transport or R2ControlPlaneTransport()
        self._timeout = float(timeout)
        self._jurisdiction = jurisdiction

    @property
    def account_id(self) -> str:
        return self._account_id

    @property
    def bucket(self) -> str:
        return self._bucket

    def get_bucket_lock_rules(self) -> list[Mapping[str, Any]]:
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self._account_id}/r2/buckets/{self._bucket}/lock"
        )
        try:
            response = self._transport.get_json(
                url,
                headers={
                    "Authorization": f"Bearer {self._api_token}",
                    "Accept": "application/json",
                    **(
                        {"cf-r2-jurisdiction": self._jurisdiction}
                        if self._jurisdiction != "default"
                        else {}
                    ),
                },
                timeout=self._timeout,
            )
        except BackupStorageError:
            raise
        except Exception as exc:
            raise BackupStorageError(
                "Cloudflare R2 control-plane transport failed"
            ) from exc
        if not isinstance(response, Mapping) or response.get("success") is not True:
            raise BackupStorageError("Cloudflare R2 lock-policy read was not successful")
        result = response.get("result")
        if not isinstance(result, Mapping):
            raise BackupStorageError("Cloudflare R2 lock-policy result is missing")
        rules = result.get("rules")
        if not isinstance(rules, list):
            raise BackupStorageError("Cloudflare R2 lock-policy rules are missing or invalid")
        if any(not isinstance(rule, Mapping) for rule in rules):
            raise BackupStorageError("Cloudflare R2 lock-policy contains an invalid rule")
        return list(rules)


class R2BucketLockPolicyVerifier:
    """Fail-closed verifier for a prefix's effective minimum retention policy."""

    def __init__(
        self,
        client: CloudflareR2ControlPlaneClient,
        *,
        required_prefix: str = "nexora/backups/",
    ) -> None:
        if not isinstance(required_prefix, str) or not required_prefix:
            raise ValueError("required_prefix must be a non-empty relative prefix")
        if required_prefix.startswith("/") or not required_prefix.endswith("/"):
            raise ValueError("required_prefix must be relative and end with '/'")
        parts = required_prefix[:-1].split("/")
        if any(
            part in {"", ".", ".."} or not _SAFE_PREFIX_PART.fullmatch(part)
            for part in parts
        ):
            raise ValueError("required_prefix contains an unsafe path segment")
        self._client = client
        self._required_prefix = required_prefix

    @property
    def account_id(self) -> str:
        return self._client.account_id

    @property
    def bucket(self) -> str:
        return self._client.bucket

    @staticmethod
    def _parse_date(value: Any) -> datetime:
        if not isinstance(value, str) or not value:
            raise BackupStorageError("R2 lock rule has an invalid Date condition")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise BackupStorageError("R2 lock rule has an invalid Date condition") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise BackupStorageError("R2 lock rule Date condition must include a timezone")
        return parsed.astimezone(timezone.utc)

    def verify_object_retention(
        self,
        *,
        object_key: str,
        retention_seconds: int,
        now: datetime | None = None,
        object_created_at: datetime | None = None,
    ) -> R2BucketLockEvidence:
        if not isinstance(object_key, str) or not object_key.startswith(self._required_prefix):
            raise BackupStorageError("R2 object key is outside the configured backup prefix")
        key_parts = object_key.split("/")
        if object_key.startswith("/") or any(
            segment in {"", ".", ".."} or not _SAFE_PREFIX_PART.fullmatch(segment)
            for segment in key_parts
        ):
            raise BackupStorageError("R2 object key is not a normalized safe relative key")
        if isinstance(retention_seconds, bool) or not isinstance(retention_seconds, int) or retention_seconds <= 0:
            raise ValueError("retention_seconds must be a positive integer")
        observed_at = now or datetime.now(timezone.utc)
        if not isinstance(observed_at, datetime) or observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        observed_at = observed_at.astimezone(timezone.utc)
        if object_created_at is not None:
            if (
                not isinstance(object_created_at, datetime)
                or object_created_at.tzinfo is None
                or object_created_at.utcoffset() is None
            ):
                raise ValueError("object_created_at must be timezone-aware")
            object_created_at = object_created_at.astimezone(timezone.utc)
            if object_created_at > observed_at:
                raise ValueError("object_created_at cannot be later than now")

        rules = self._client.get_bucket_lock_rules()
        matching: list[tuple[str, datetime | None, bool]] = []
        canonical = json.dumps(
            rules, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()

        for rule in rules:
            rule_id = rule.get("id")
            enabled = rule.get("enabled")
            prefix = rule.get("prefix", "")
            if not isinstance(rule_id, str) or not rule_id.strip():
                raise BackupStorageError("R2 lock-policy contains a rule without an ID")
            if type(enabled) is not bool:
                raise BackupStorageError("R2 lock-policy contains an invalid enabled flag")
            if (
                not isinstance(prefix, str)
                or prefix.startswith("/")
                or (prefix and not prefix.endswith("/"))
            ):
                raise BackupStorageError(
                    "R2 lock-policy prefix must be empty or end at a path boundary"
                )
            if prefix:
                prefix_parts = prefix.split("/")
                if prefix_parts[-1] == "":
                    prefix_parts = prefix_parts[:-1]
                if any(
                    segment in {"", ".", ".."} or not _SAFE_PREFIX_PART.fullmatch(segment)
                    for segment in prefix_parts
                ):
                    raise BackupStorageError("R2 lock-policy contains an unsafe prefix")
            if not enabled or not object_key.startswith(prefix):
                continue

            condition = rule.get("condition")
            if not isinstance(condition, Mapping):
                raise BackupStorageError("matching R2 lock rule has no valid condition")
            condition_type = condition.get("type")
            if condition_type == "Indefinite":
                matching.append((rule_id, None, True))
            elif condition_type == "Age":
                age = condition.get("maxAgeSeconds")
                if isinstance(age, bool) or not isinstance(age, int) or age <= 0:
                    raise BackupStorageError("matching R2 Age lock rule is invalid")
                # R2 Age is measured from object creation, not policy-read time.
                # Without the provider's actual LastModified timestamp, an absolute
                # retention-until value cannot be established.
                if object_created_at is not None:
                    retain_until = object_created_at + timedelta(seconds=age)
                    if retain_until >= observed_at + timedelta(seconds=retention_seconds):
                        matching.append((rule_id, retain_until, False))
            elif condition_type == "Date":
                # A fixed Date rule cannot prove retention for a not-yet-created
                # object. Require the provider's actual object creation time and
                # re-run verification after upload.
                if object_created_at is None:
                    continue
                retain_until = self._parse_date(condition.get("date"))
                if retain_until >= observed_at + timedelta(seconds=retention_seconds):
                    matching.append((rule_id, retain_until, False))
            else:
                raise BackupStorageError("matching R2 lock rule has an unsupported condition")

        if not matching:
            raise BackupStorageError(
                "no enabled R2 bucket-lock rule guarantees the requested prefix retention"
            )

        indefinite = any(item[2] for item in matching)
        finite_until = [item[1] for item in matching if item[1] is not None]
        conservative_until = (
            None if indefinite else max(finite_until) if finite_until else None
        )
        return R2BucketLockEvidence(
            bucket=self._client.bucket,
            object_key=object_key,
            required_prefix=self._required_prefix,
            required_retention_seconds=retention_seconds,
            matched_rule_ids=tuple(sorted(item[0] for item in matching)),
            policy_sha256=digest,
            observed_at=observed_at,
            conservative_retention_until=conservative_until,
            indefinite=indefinite,
        )
