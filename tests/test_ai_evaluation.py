import pytest

from nexora.ai.evaluation import (
    ModelEvaluationObservation,
    ModelEvaluationPolicy,
    evaluate_model_observations,
)


def observations(count=20, *, failed=0, latency=100, cost=0.01, duplicate_evidence=False):
    rows = []
    for index in range(count):
        evidence = ("shared-source",) if duplicate_evidence else (f"source-{index}",)
        rows.append(ModelEvaluationObservation(
            case_id=f"case-{index}",
            provider_id="model-a",
            category="risk" if index % 2 == 0 else "data_quality",
            passed=index >= failed,
            latency_ms=latency,
            cost_usd=cost,
            output_hash=f"{index:064x}",
            evidence_ids=evidence,
        ))
    return tuple(rows)


def test_model_evaluation_passes_only_when_all_promotion_gates_are_met():
    policy = ModelEvaluationPolicy(
        minimum_cases=20,
        minimum_pass_rate=0.95,
        maximum_p95_latency_ms=500,
        maximum_average_cost_usd=0.02,
        maximum_shared_evidence_ratio=0.1,
        required_categories=frozenset({"risk", "data_quality"}),
    )
    report = evaluate_model_observations(observations(), policy)
    assert report.passed_gate
    assert report.case_count == 20
    assert report.pass_rate == 1.0
    assert report.p95_latency_ms == 100
    assert report.average_cost_usd == 0.01
    assert report.shared_evidence_ratio == 0.0


def test_model_evaluation_rejects_quality_latency_cost_and_evidence_failures():
    policy = ModelEvaluationPolicy(
        minimum_cases=20,
        minimum_pass_rate=0.95,
        maximum_p95_latency_ms=500,
        maximum_average_cost_usd=0.02,
        maximum_shared_evidence_ratio=0.2,
        required_categories=frozenset({"risk", "data_quality", "security"}),
    )
    rows = list(observations(failed=3, latency=1000, cost=0.1, duplicate_evidence=True))
    report = evaluate_model_observations(rows, policy)
    assert not report.passed_gate
    assert {
        "pass_rate_below_threshold",
        "p95_latency_exceeded",
        "average_cost_exceeded",
        "required_evaluation_categories_missing",
        "shared_evidence_ratio_exceeded",
    }.issubset(set(report.reasons))


def test_model_evaluation_rejects_small_samples_and_missing_evidence():
    policy = ModelEvaluationPolicy(minimum_cases=20, require_evidence=True)
    rows = observations(count=3)
    rows = tuple(
        ModelEvaluationObservation(
            case_id=row.case_id, provider_id=row.provider_id, category=row.category,
            passed=row.passed, latency_ms=row.latency_ms, cost_usd=row.cost_usd,
            output_hash=row.output_hash, evidence_ids=(),
        )
        for row in rows
    )
    report = evaluate_model_observations(rows, policy)
    assert not report.passed_gate
    assert "insufficient_evaluation_cases" in report.reasons
    assert "evidence_lineage_missing" in report.reasons


def test_model_evaluation_rejects_duplicate_case_provider_pairs():
    row = observations(count=1)[0]
    with pytest.raises(ValueError):
        evaluate_model_observations((row, row), ModelEvaluationPolicy())


def test_model_evaluation_observation_rejects_invalid_cost_and_hash():
    with pytest.raises(ValueError):
        ModelEvaluationObservation(
            "case", "provider", "risk", True, 10, float("nan"), "a" * 64, ("source",)
        )
    with pytest.raises(ValueError):
        ModelEvaluationObservation(
            "case", "provider", "risk", True, 10, 0.01, "not-a-hash", ("source",)
        )
