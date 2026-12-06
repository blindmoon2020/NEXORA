"""Governed evidence aggregation inspired by the AURORA-CEO decision engine.

This NEXORA-native implementation preserves source lineage, freshness decisions,
rejected evidence and dependency-aware correlation discounts. It is advisory only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Iterable


class EvidenceDirection(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"


class FreshnessStatus(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    EXPIRED = "EXPIRED"
    FUTURE_DATED = "FUTURE_DATED"


class EvidenceDisposition(str, Enum):
    ACCEPT = "ACCEPT"
    ACCEPT_WITH_WARNING = "ACCEPT_WITH_WARNING"
    REJECT = "REJECT"


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    evidence_id: str
    source_id: str
    capability: str
    subject_id: str
    direction: EvidenceDirection
    confidence: float
    reliability: float
    weight: float
    event_ts: int
    observed_ts: int
    dependency_keys: tuple[str, ...] = ()
    provider_version: str = ""
    artifact_ref: str = ""
    rationale: str = ""

    def __post_init__(self) -> None:
        for name in ("evidence_id", "source_id", "capability", "subject_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.direction, EvidenceDirection):
            raise TypeError("direction must be an EvidenceDirection")
        for name, value in (("confidence", self.confidence), ("reliability", self.reliability), ("weight", self.weight)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite")
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        for name, value in (("event_ts", self.event_ts), ("observed_ts", self.observed_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.event_ts > self.observed_ts:
            raise ValueError("event_ts cannot be later than observed_ts")
        if len(set(self.dependency_keys)) != len(self.dependency_keys):
            raise ValueError("dependency_keys must be unique")
        if any(not isinstance(key, str) or not key.strip() for key in self.dependency_keys):
            raise ValueError("dependency_keys must contain non-empty strings")


@dataclass(frozen=True, slots=True)
class EvidenceFreshnessPolicy:
    fresh_for_seconds: int
    expire_after_seconds: int
    stale_weight_factor: float = 0.5
    future_tolerance_seconds: int = 0

    def __post_init__(self) -> None:
        if self.fresh_for_seconds < 0 or self.expire_after_seconds < self.fresh_for_seconds:
            raise ValueError("expiry must be >= freshness window >= 0")
        if self.future_tolerance_seconds < 0:
            raise ValueError("future_tolerance_seconds must not be negative")
        if not math.isfinite(self.stale_weight_factor) or not 0.0 <= self.stale_weight_factor <= 1.0:
            raise ValueError("stale_weight_factor must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class GovernedEvidence:
    evidence: EvidenceRecord
    freshness: FreshnessStatus
    disposition: EvidenceDisposition
    freshness_factor: float
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if not 0.0 <= self.freshness_factor <= 1.0:
            raise ValueError("freshness_factor must be between 0 and 1")
        if not self.reasons or any(not item.strip() for item in self.reasons):
            raise ValueError("governance reasons are required")
        if self.disposition == EvidenceDisposition.REJECT and self.freshness_factor != 0.0:
            raise ValueError("rejected evidence must have zero factor")
        if self.disposition == EvidenceDisposition.ACCEPT and self.freshness != FreshnessStatus.FRESH:
            raise ValueError("ACCEPT requires FRESH evidence")
        if self.disposition == EvidenceDisposition.ACCEPT_WITH_WARNING and self.freshness != FreshnessStatus.STALE:
            raise ValueError("ACCEPT_WITH_WARNING requires STALE evidence")


@dataclass(frozen=True, slots=True)
class EvidenceCluster:
    evidence_ids: tuple[str, ...]
    dependency_keys: tuple[str, ...]
    correlated: bool


@dataclass(frozen=True, slots=True)
class EvidenceConsensus:
    subject_id: str
    capability: str
    accepted: tuple[GovernedEvidence, ...]
    rejected: tuple[GovernedEvidence, ...]
    clusters: tuple[EvidenceCluster, ...]
    independent_cluster_count: int
    bullish_weight: float
    bearish_weight: float
    neutral_weight: float
    unknown_weight: float
    direction_score: float
    agreement_ratio: float
    conflict_ratio: float
    confidence: float
    raw_effective_weight: float
    adjusted_effective_weight: float

    @property
    def recommendation(self) -> EvidenceDirection:
        if self.direction_score > 0:
            return EvidenceDirection.BULLISH
        if self.direction_score < 0:
            return EvidenceDirection.BEARISH
        return EvidenceDirection.NEUTRAL


class EvidenceGovernanceEngine:
    def __init__(self, policy: EvidenceFreshnessPolicy):
        self.policy = policy

    def evaluate_one(self, evidence: EvidenceRecord, *, now_ts: int) -> GovernedEvidence:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if evidence.event_ts > now_ts + self.policy.future_tolerance_seconds or evidence.observed_ts > now_ts + self.policy.future_tolerance_seconds:
            return GovernedEvidence(evidence, FreshnessStatus.FUTURE_DATED, EvidenceDisposition.REJECT, 0.0, ("future_dated_evidence",))
        age = max(0, now_ts - evidence.event_ts)
        if age <= self.policy.fresh_for_seconds:
            return GovernedEvidence(evidence, FreshnessStatus.FRESH, EvidenceDisposition.ACCEPT, 1.0, ("fresh_evidence",))
        if age <= self.policy.expire_after_seconds:
            return GovernedEvidence(evidence, FreshnessStatus.STALE, EvidenceDisposition.ACCEPT_WITH_WARNING, self.policy.stale_weight_factor, ("stale_evidence", "weight_reduced_by_freshness_policy"))
        return GovernedEvidence(evidence, FreshnessStatus.EXPIRED, EvidenceDisposition.REJECT, 0.0, ("expired_evidence",))

    def evaluate(self, evidence: Iterable[EvidenceRecord], *, now_ts: int) -> tuple[GovernedEvidence, ...]:
        items = tuple(evidence)
        ids = [item.evidence_id for item in items]
        if len(ids) != len(set(ids)):
            raise ValueError("evidence IDs must be unique")
        return tuple(self.evaluate_one(item, now_ts=now_ts) for item in items)


def _cluster_evidence(items: tuple[GovernedEvidence, ...]) -> tuple[EvidenceCluster, ...]:
    accepted = tuple(item for item in items if item.disposition != EvidenceDisposition.REJECT)
    parent = list(range(len(accepted)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    owners: dict[str, int] = {}
    for i, item in enumerate(accepted):
        for key in item.evidence.dependency_keys:
            if key in owners:
                union(i, owners[key])
            else:
                owners[key] = i

    groups: dict[int, list[GovernedEvidence]] = {}
    for i, item in enumerate(accepted):
        groups.setdefault(find(i), []).append(item)

    clusters = []
    for group in groups.values():
        dependencies = tuple(sorted({key for item in group for key in item.evidence.dependency_keys}))
        clusters.append(EvidenceCluster(
            evidence_ids=tuple(item.evidence.evidence_id for item in group),
            dependency_keys=dependencies,
            correlated=len(group) > 1,
        ))
    return tuple(clusters)


def build_consensus(
    governed: Iterable[GovernedEvidence],
    *,
    subject_id: str,
    capability: str,
) -> EvidenceConsensus:
    items = tuple(governed)
    if not subject_id.strip() or not capability.strip():
        raise ValueError("subject_id and capability are required")
    if any(item.evidence.subject_id != subject_id or item.evidence.capability != capability for item in items):
        raise ValueError("all evidence must refer to the same subject and capability")
    ids = [item.evidence.evidence_id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("evidence IDs must be unique")

    accepted = tuple(item for item in items if item.disposition != EvidenceDisposition.REJECT)
    rejected = tuple(item for item in items if item.disposition == EvidenceDisposition.REJECT)
    clusters = _cluster_evidence(items)
    bullish = bearish = neutral = unknown = raw_total = adjusted_total = 0.0

    by_id = {item.evidence.evidence_id: item for item in accepted}
    for cluster in clusters:
        weighted = []
        for evidence_id in cluster.evidence_ids:
            item = by_id[evidence_id]
            ev = item.evidence
            w = ev.confidence * ev.reliability * ev.weight * item.freshness_factor
            raw_total += ev.confidence * ev.reliability * ev.weight
            if w > 0:
                weighted.append((ev.direction, w))
        if not weighted:
            continue
        cluster_cap = max(weight for _, weight in weighted)
        total = sum(weight for _, weight in weighted)
        signed = sum(weight if direction == EvidenceDirection.BULLISH else -weight if direction == EvidenceDirection.BEARISH else 0.0 for direction, weight in weighted)
        directional = abs(signed) / total if total else 0.0
        cluster_weight = cluster_cap
        adjusted_total += cluster_weight
        if signed > 0:
            bullish += cluster_weight * directional
            neutral += cluster_weight * (1.0 - directional)
        elif signed < 0:
            bearish += cluster_weight * directional
            neutral += cluster_weight * (1.0 - directional)
        else:
            neutral += cluster_weight

        # Preserve explicitly neutral/unknown evidence as non-directional weight.
        neutral_share = sum(w for d, w in weighted if d == EvidenceDirection.NEUTRAL) / total if total else 0.0
        unknown_share = sum(w for d, w in weighted if d == EvidenceDirection.UNKNOWN) / total if total else 0.0
        if unknown_share:
            neutral -= cluster_weight * (1.0 - directional) * unknown_share
            unknown += cluster_weight * unknown_share

    directional_total = bullish + bearish
    if directional_total:
        direction_score = (bullish - bearish) / directional_total
        agreement = abs(bullish - bearish) / directional_total
        conflict = 1.0 - agreement
    else:
        direction_score = agreement = 0.0
        conflict = 1.0 if adjusted_total else 0.0
    confidence = agreement * (directional_total / adjusted_total) if adjusted_total else 0.0

    return EvidenceConsensus(
        subject_id=subject_id,
        capability=capability,
        accepted=accepted,
        rejected=rejected,
        clusters=clusters,
        independent_cluster_count=len(clusters),
        bullish_weight=bullish,
        bearish_weight=bearish,
        neutral_weight=neutral,
        unknown_weight=unknown,
        direction_score=direction_score,
        agreement_ratio=agreement,
        conflict_ratio=conflict,
        confidence=max(0.0, min(1.0, confidence)),
        raw_effective_weight=raw_total,
        adjusted_effective_weight=adjusted_total,
    )
