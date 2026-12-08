"""Deterministic, privacy-preserving evaluation gates for specialist AI models.

Only hashes, case identifiers, version metadata, metrics and evidence identifiers
are retained; raw prompts, customer payloads and model output text are excluded.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Sequence


_UNVERSIONED = "unspecified"


def _normalized_identifier(name: str, value: object) -> None:
    if (not isinstance(value, str) or not value.strip()
            or value != value.strip()):
        raise ValueError(f"{name} must be a non-empty normalized string")


@dataclass(frozen=True, slots=True)
class ModelEvaluationObservation:
    case_id: str
    provider_id: str
    category: str
    passed: bool
    latency_ms: int
    cost_usd: float
    output_hash: str
    evidence_ids: tuple[str, ...] = ()
    model_id: str = _UNVERSIONED
    model_version: str = _UNVERSIONED
    evaluation_set_version: str = _UNVERSIONED

    def __post_init__(self) -> None:
        for name in (
            "case_id", "provider_id", "category", "model_id",
            "model_version", "evaluation_set_version",
        ):
            _normalized_identifier(name, getattr(self, name))
        if type(self.passed) is not bool:
            raise TypeError("passed must be a strict boolean")
        if isinstance(self.latency_ms, bool) or not isinstance(self.latency_ms, int) or self.latency_ms < 0:
            raise ValueError("latency_ms must be a non-negative integer")
        if isinstance(self.cost_usd, bool) or not isinstance(self.cost_usd, (int, float)):
            raise TypeError("cost_usd must be numeric")
        try:
            cost = float(self.cost_usd)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError("cost_usd must be finite and non-negative") from exc
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("cost_usd must be finite and non-negative")
        if not isinstance(self.output_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", self.output_hash):
            raise ValueError("output_hash must be a lowercase SHA-256 digest")
        if not isinstance(self.evidence_ids, tuple):
            raise TypeError("evidence_ids must be a tuple")
        if any(not isinstance(item, str) or not item.strip() or item != item.strip()
               for item in self.evidence_ids):
            raise ValueError("evidence identifiers must be normalized strings")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("evidence identifiers must be unique within one observation")


@dataclass(frozen=True, slots=True)
class ModelEvaluationPolicy:
    minimum_cases: int = 20
    minimum_pass_rate: float = 0.95
    maximum_p95_latency_ms: int = 8000
    maximum_average_cost_usd: float = 0.05
    maximum_shared_evidence_ratio: float = 0.5
    required_categories: frozenset[str] = frozenset()
    require_evidence: bool = True
    minimum_category_pass_rate: float = 0.95
    minimum_cases_per_category: int = 5
    policy_version: str = "1.0.0"

    def __post_init__(self) -> None:
        if isinstance(self.minimum_cases, bool) or not isinstance(self.minimum_cases, int) or self.minimum_cases < 1:
            raise ValueError("minimum_cases must be a positive integer")
        if (isinstance(self.minimum_pass_rate, bool)
                or not isinstance(self.minimum_pass_rate, (int, float))
                or not math.isfinite(float(self.minimum_pass_rate))
                or not 0 <= self.minimum_pass_rate <= 1):
            raise ValueError("minimum_pass_rate must be finite and between zero and one")
        if isinstance(self.maximum_p95_latency_ms, bool) or not isinstance(self.maximum_p95_latency_ms, int) or self.maximum_p95_latency_ms < 0:
            raise ValueError("maximum_p95_latency_ms must be a non-negative integer")
        if (isinstance(self.maximum_average_cost_usd, bool)
                or not isinstance(self.maximum_average_cost_usd, (int, float))
                or not math.isfinite(float(self.maximum_average_cost_usd))
                or self.maximum_average_cost_usd < 0):
            raise ValueError("maximum_average_cost_usd must be finite and non-negative")
        if (isinstance(self.maximum_shared_evidence_ratio, bool)
                or not isinstance(self.maximum_shared_evidence_ratio, (int, float))
                or not math.isfinite(float(self.maximum_shared_evidence_ratio))
                or not 0 <= self.maximum_shared_evidence_ratio <= 1):
            raise ValueError("maximum_shared_evidence_ratio must be finite and between zero and one")
        if not isinstance(self.required_categories, frozenset) or any(
            not isinstance(item, str) or not item.strip() or item != item.strip()
            for item in self.required_categories
        ):
            raise ValueError("required_categories must be a frozenset of normalized non-empty strings")
        if type(self.require_evidence) is not bool:
            raise TypeError("require_evidence must be a strict boolean")
        if (isinstance(self.minimum_category_pass_rate, bool)
                or not isinstance(self.minimum_category_pass_rate, (int, float))
                or not math.isfinite(float(self.minimum_category_pass_rate))
                or not 0 <= self.minimum_category_pass_rate <= 1):
            raise ValueError("minimum_category_pass_rate must be finite and between zero and one")
        if (isinstance(self.minimum_cases_per_category, bool)
                or not isinstance(self.minimum_cases_per_category, int)
                or self.minimum_cases_per_category < 1):
            raise ValueError("minimum_cases_per_category must be a positive integer")
        _normalized_identifier("policy_version", self.policy_version)


@dataclass(frozen=True, slots=True)
class ModelEvaluationReport:
    provider_id: str
    model_id: str
    model_version: str
    evaluation_set_version: str
    policy_version: str
    case_count: int
    pass_rate: float
    category_pass_rates: tuple[tuple[str, float], ...]
    p95_latency_ms: int
    average_cost_usd: float
    evidence_coverage_ratio: float
    shared_evidence_ratio: float
    categories_covered: frozenset[str]
    passed_gate: bool
    reasons: tuple[str, ...]


def evaluate_model_observations(
    observations: Sequence[ModelEvaluationObservation],
    policy: ModelEvaluationPolicy,
) -> ModelEvaluationReport:
    if not isinstance(policy, ModelEvaluationPolicy):
        raise TypeError("policy must be ModelEvaluationPolicy")
    rows = tuple(observations)
    if not rows or any(not isinstance(row, ModelEvaluationObservation) for row in rows):
        raise ValueError("at least one valid evaluation observation is required")

    providers = {row.provider_id for row in rows}
    model_ids = {row.model_id for row in rows}
    model_versions = {row.model_version for row in rows}
    dataset_versions = {row.evaluation_set_version for row in rows}
    if any(len(values) != 1 for values in (providers, model_ids, model_versions, dataset_versions)):
        raise ValueError("one evaluation report must contain exactly one provider, model, model version and evaluation-set version")

    case_keys = [(row.case_id, row.provider_id) for row in rows]
    if len(set(case_keys)) != len(case_keys):
        raise ValueError("duplicate evaluation case/provider observations are not allowed")

    provider_id = rows[0].provider_id
    model_id = rows[0].model_id
    model_version = rows[0].model_version
    dataset_version = rows[0].evaluation_set_version
    case_count = len(rows)
    pass_rate = sum(1 for row in rows if row.passed) / case_count
    latencies = sorted(row.latency_ms for row in rows)
    p95_index = max(0, math.ceil(0.95 * case_count) - 1)
    p95_latency = latencies[p95_index]
    # Divide before summing so a valid set of very large finite costs cannot
    # overflow merely because the intermediate total exceeds float range.
    average_cost = math.fsum(float(row.cost_usd) / case_count for row in rows)

    all_evidence = [item for row in rows for item in row.evidence_ids]
    unique_evidence = set(all_evidence)
    shared_ratio = 0.0 if not all_evidence else 1.0 - len(unique_evidence) / len(all_evidence)
    evidence_coverage = sum(bool(row.evidence_ids) for row in rows) / case_count
    categories = frozenset(row.category for row in rows)

    category_groups: dict[str, list[ModelEvaluationObservation]] = {}
    for row in rows:
        category_groups.setdefault(row.category, []).append(row)
    category_rates = tuple(
        (category, sum(row.passed for row in category_rows) / len(category_rows))
        for category, category_rows in sorted(category_groups.items())
    )

    reasons: list[str] = []
    if case_count < policy.minimum_cases:
        reasons.append("insufficient_evaluation_cases")
    if pass_rate < policy.minimum_pass_rate:
        reasons.append("pass_rate_below_threshold")
    if p95_latency > policy.maximum_p95_latency_ms:
        reasons.append("p95_latency_exceeded")
    if average_cost > policy.maximum_average_cost_usd:
        reasons.append("average_cost_exceeded")
    if not policy.required_categories.issubset(categories):
        reasons.append("required_evaluation_categories_missing")
    if policy.require_evidence and any(not row.evidence_ids for row in rows):
        reasons.append("evidence_lineage_missing")
    if shared_ratio > policy.maximum_shared_evidence_ratio:
        reasons.append("shared_evidence_ratio_exceeded")
    if any(rate < policy.minimum_category_pass_rate for _, rate in category_rates):
        reasons.append("category_pass_rate_below_threshold")
    if any(len(category_groups[name]) < policy.minimum_cases_per_category for name in category_groups):
        reasons.append("insufficient_category_cases")
    if _UNVERSIONED in (model_id, model_version, dataset_version):
        reasons.append("evaluation_version_metadata_missing")

    return ModelEvaluationReport(
        provider_id=provider_id,
        model_id=model_id,
        model_version=model_version,
        evaluation_set_version=dataset_version,
        policy_version=policy.policy_version,
        case_count=case_count,
        pass_rate=pass_rate,
        category_pass_rates=category_rates,
        p95_latency_ms=p95_latency,
        average_cost_usd=average_cost,
        evidence_coverage_ratio=evidence_coverage,
        shared_evidence_ratio=shared_ratio,
        categories_covered=categories,
        passed_gate=not reasons,
        reasons=tuple(reasons),
    )
