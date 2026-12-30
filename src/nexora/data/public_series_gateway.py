"""Rights-manifest gate in front of tenant-entitlement-aware market data."""
from __future__ import annotations

from nexora.data.entitlements import DataUsePurpose, EntitlementAwareDataGateway
from nexora.data.gateway import GatewayResult
from nexora.data.public_series_rights import (
    PublicSeriesRightsError,
    PublicSeriesRightsManifest,
    authorize_authenticated_public_series_use,
)


class PublicSeriesDataGateway:
    """Require series-level rights approval before tenant entitlement/provider access."""

    def __init__(
        self,
        gateway: EntitlementAwareDataGateway,
        manifest: PublicSeriesRightsManifest,
        *,
        attestation: object,
        trust_registry: object,
    ) -> None:
        if not isinstance(gateway, EntitlementAwareDataGateway):
            raise TypeError("EntitlementAwareDataGateway is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("PublicSeriesRightsManifest is required")
        self.gateway = gateway
        self.manifest = manifest
        self.attestation = attestation
        self.trust_registry = trust_registry

    def fetch(
        self,
        instrument: str,
        timeframe: str,
        start_ts: int,
        end_ts: int,
        *,
        dataset_id: str,
        series_key: str,
        territory: str,
        bearer_token: str,
        tenant_id: str,
        purpose: DataUsePurpose,
        will_store: bool,
        now_ts: int,
        expected_interval_seconds: int,
    ) -> GatewayResult:
        decision = authorize_authenticated_public_series_use(
            self.manifest,
            attestation=self.attestation,
            trust_registry=self.trust_registry,
            provider_id=self.gateway.gateway.source,
            dataset_id=dataset_id,
            series_key=series_key,
            territory=territory,
            purpose=purpose,
            will_store=will_store,
            now_ts=now_ts,
        )
        if not decision.allowed:
            raise PublicSeriesRightsError(decision.reason)
        return self.gateway.fetch(
            instrument, timeframe, start_ts, end_ts,
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            purpose=purpose,
            will_store=will_store,
            now_ts=now_ts,
            expected_interval_seconds=expected_interval_seconds,
            territory=territory,
            series_id=f"{dataset_id}:{series_key}",
            require_temporal_provenance=True,
        )
