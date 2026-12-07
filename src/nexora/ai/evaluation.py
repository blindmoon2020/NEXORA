"""Deterministic, privacy-preserving evaluation gates for specialist AI models.

Only hashes, case identifiers, metrics and evidence identifiers are retained here;
raw prompts, customer payloads and model output text are deliberately excluded.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Sequence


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

    def __post_init__(self) -> None:
        for name, value in (
            ("case_id", self.case_id),
            ("provider_id", self.provider_id),
            ("category", self.category),
        ):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a non-empty normalized string")
        if type(self.passed) is not bool:
            raise TypeError("passed must be a strict boolean")
        if isinstance(self.latency_ms, bool) or not isinstance(self.latency_ms, int) or self.latency_ms < 0:
            raise ValueError("latency_ms must be a non-negative integer")
        if isinstance(self.cost_usd, bool) or not isinstance(self.cost_usd, (int, float)):
            raise TypeError("cost_usd must be numeric")
        if not math.isfinite(float(self.cost_usd)) or self.cost_usd < 0:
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
    maximum_shared_evidence_ratio: float = 1.0
    required_categories: frozenset[str] = frozenset()
    require_evidence: bool = True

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
            not isinstance(item, str) or not item.strip() for item in self.required_categories
        ):
            raise ValueError("required_categories must be a frozenset of non-empty strings")
        if type(self.require_evidence) is not bool:
            raise TypeError("require_evidence must be a strict boolean")


@dataclass(frozen=True, slots=True)
class ModelEvaluationReport:
    provider_id: str
    case_count: int
    pass_rate: float
    p95_latency_ms: int
    average_cost_usd: float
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
    if len(providers) != 1:
        raise ValueError("one evaluation report must contain exactly one provider")
    case_keys = [(row.case_id, row.provider_id) for row in rows]
    if len(set(case_keys)) != len(case_keys):
        raise ValueError("duplicate evaluation case/provider observations are not allowed")

    provider_id = rows[0].provider_id
    case_count = len(rows)
    pass_rate = sum(1 for row in rows if row.passed) / case_count
    latencies = sorted(row.latency_ms for row in rows)
    p95_index = max(0, math.ceil(0.95 * case_count) - 1)
    p95_latency = latencies[p95_index]
    average_cost = sum(float(row.cost_usd) for row in rows) / case_count
    all_evidence = [item for row in rows for item in row.evidence_ids]
    unique_evidence = set(all_evidence)
    shared_ratio = 0.0 if not all_evidence else 1.0 - len(unique_evidence) / len(all_evidence)
    categories = frozenset(row.category for row in rows)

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
    if policy.require_evidence and not all_evidence:
        reasons.append("evidence_lineage_missing")
    if shared_ratio > policy.maximum_shared_evidence_ratio:
        reasons.append("shared_evidence_ratio_exceeded")

    return ModelEvaluationReport(
        provider_id=provider_id,
        case_count=case_count,
        pass_rate=pass_rate,
        p95_latency_ms=p95_latency,
        average_cost_usd=average_cost,
        shared_evidence_ratio=shared_ratio,
        categories_covered=categories,
        passed_gate=not reasons,
        reasons=tuple(reasons),
    )
