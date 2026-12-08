from dataclasses import replace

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
            model_id="nexora-risk-specialist",
            model_version="2026.12.08",
            evaluation_set_version="institutional-core-v1",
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
    assert report.category_pass_rates == (("data_quality", 1.0), ("risk", 1.0))
    assert report.p95_latency_ms == 100
    assert report.average_cost_usd == pytest.approx(0.01)
    assert report.evidence_coverage_ratio == 1.0
    assert report.shared_evidence_ratio == 0.0
    assert report.model_id == "nexora-risk-specialist"
    assert report.model_version == "2026.12.08"
    assert report.evaluation_set_version == "institutional-core-v1"
    assert report.policy_version == "1.0.0"


def test_model_evaluation_rejects_quality_latency_cost_and_evidence_failures():
    policy = ModelEvaluationPolicy(
        minimum_cases=20,
        minimum_pass_rate=0.95,
        maximum_p95_latency_ms=500,
        maximum_average_cost_usd=0.02,
        maximum_shared_evidence_ratio=0.2,
        required_categories=frozenset({"risk", "data_quality", "security"}),
    )
    report = evaluate_model_observations(
        observations(failed=3, latency=1000, cost=0.1, duplicate_evidence=True), policy
    )
    assert not report.passed_gate
    assert {
        "pass_rate_below_threshold",
        "p95_latency_exceeded",
        "average_cost_exceeded",
        "required_evaluation_categories_missing",
        "shared_evidence_ratio_exceeded",
        "category_pass_rate_below_threshold",
    }.issubset(set(report.reasons))


def test_model_evaluation_rejects_small_samples_and_missing_evidence():
    policy = ModelEvaluationPolicy(minimum_cases=20, require_evidence=True)
    rows = tuple(replace(row, evidence_ids=()) for row in observations(count=3))
    report = evaluate_model_observations(rows, policy)
    assert not report.passed_gate
    assert "insufficient_evaluation_cases" in report.reasons
    assert "insufficient_category_cases" in report.reasons
    assert "evidence_lineage_missing" in report.reasons
    assert report.evidence_coverage_ratio == 0.0


def test_evidence_requirement_applies_to_every_case_not_just_the_whole_dataset():
    rows = observations()
    rows = (replace(rows[0], evidence_ids=()), *rows[1:])
    report = evaluate_model_observations(rows, ModelEvaluationPolicy())
    assert not report.passed_gate
    assert "evidence_lineage_missing" in report.reasons
    assert report.evidence_coverage_ratio == pytest.approx(0.95)


def test_category_quality_gate_catches_failures_hidden_by_aggregate_pass_rate():
    rows = observations(failed=1)
    report = evaluate_model_observations(
        rows,
        ModelEvaluationPolicy(
            minimum_cases=20,
            minimum_pass_rate=0.95,
            minimum_category_pass_rate=0.95,
        ),
    )
    assert report.pass_rate == pytest.approx(0.95)
    assert dict(report.category_pass_rates)["risk"] == pytest.approx(0.90)
    assert not report.passed_gate
    assert "category_pass_rate_below_threshold" in report.reasons


def test_category_quality_threshold_is_inclusive():
    rows = observations(failed=1)
    report = evaluate_model_observations(
        rows,
        ModelEvaluationPolicy(
            minimum_cases=20,
            minimum_pass_rate=0.95,
            minimum_category_pass_rate=0.90,
        ),
    )
    assert report.passed_gate


def test_model_evaluation_rejects_duplicate_case_provider_pairs():
    row = observations(count=1)[0]
    with pytest.raises(ValueError):
        evaluate_model_observations((row, row), ModelEvaluationPolicy())


def test_model_evaluation_rejects_mixed_model_or_evaluation_set_versions():
    rows = list(observations())
    rows[-1] = replace(rows[-1], model_version="2026.12.09")
    with pytest.raises(ValueError, match="exactly one provider, model"):
        evaluate_model_observations(rows, ModelEvaluationPolicy())

    rows = list(observations())
    rows[-1] = replace(rows[-1], evaluation_set_version="institutional-core-v2")
    with pytest.raises(ValueError, match="exactly one provider, model"):
        evaluate_model_observations(rows, ModelEvaluationPolicy())


def test_model_evaluation_does_not_promote_unversioned_observations():
    rows = tuple(
        replace(row, model_version="unspecified", evaluation_set_version="unspecified")
        for row in observations()
    )
    report = evaluate_model_observations(rows, ModelEvaluationPolicy())
    assert not report.passed_gate
    assert "evaluation_version_metadata_missing" in report.reasons


def test_model_evaluation_observation_rejects_invalid_cost_and_hash():
    with pytest.raises(ValueError):
        ModelEvaluationObservation(
            "case", "provider", "risk", True, 10, float("nan"), "a" * 64, ("source",)
        )
    with pytest.raises(ValueError):
        ModelEvaluationObservation(
            "case", "provider", "risk", True, 10, 0.01, "not-a-hash", ("source",)
        )


@pytest.mark.parametrize("kwargs", [
    {"case_id": ""}, {"provider_id": " model "}, {"category": None},
    {"model_id": ""}, {"model_version": " v1 "}, {"evaluation_set_version": ""},
    {"passed": 1}, {"latency_ms": True}, {"latency_ms": -1},
    {"cost_usd": True}, {"cost_usd": float("inf")}, {"cost_usd": -0.01},
    {"output_hash": "A" * 64}, {"output_hash": "x" * 64},
    {"evidence_ids": ["source"]}, {"evidence_ids": ("source", "source")},
])
def test_model_observation_rejects_malformed_metadata(kwargs):
    values = dict(
        case_id="case", provider_id="provider", category="risk", passed=True,
        latency_ms=10, cost_usd=0.01, output_hash="a" * 64, evidence_ids=("source",),
        model_id="model", model_version="v1", evaluation_set_version="set-v1",
    )
    values.update(kwargs)
    with pytest.raises((ValueError, TypeError)):
        ModelEvaluationObservation(**values)


@pytest.mark.parametrize("kwargs", [
    {"minimum_cases": True}, {"minimum_cases": 0},
    {"minimum_pass_rate": True}, {"minimum_pass_rate": 1.1},
    {"maximum_p95_latency_ms": True}, {"maximum_p95_latency_ms": -1},
    {"maximum_average_cost_usd": True}, {"maximum_average_cost_usd": -0.01},
    {"maximum_shared_evidence_ratio": 1.1},
    {"required_categories": {"risk"}}, {"required_categories": frozenset({" risk "})},
    {"require_evidence": 1}, {"minimum_category_pass_rate": 1.1},
    {"minimum_category_pass_rate": True}, {"minimum_cases_per_category": 0},
    {"minimum_cases_per_category": True}, {"policy_version": " v1 "},
])
def test_model_evaluation_policy_rejects_malformed_thresholds(kwargs):
    with pytest.raises((ValueError, TypeError)):
        ModelEvaluationPolicy(**kwargs)


def test_model_evaluation_rejects_empty_mixed_provider_and_invalid_rows():
    policy = ModelEvaluationPolicy()
    with pytest.raises(ValueError):
        evaluate_model_observations((), policy)
    with pytest.raises(ValueError):
        evaluate_model_observations((object(),), policy)
    rows = list(observations(count=2))
    rows[1] = replace(rows[1], provider_id="model-b")
    with pytest.raises(ValueError):
        evaluate_model_observations(rows, policy)


def test_model_evaluation_uses_inclusive_threshold_boundaries():
    rows = observations(count=20, latency=500, cost=0.02)
    policy = ModelEvaluationPolicy(
        minimum_cases=20, minimum_pass_rate=1.0, maximum_p95_latency_ms=500,
        maximum_average_cost_usd=0.02, maximum_shared_evidence_ratio=0.0,
        required_categories=frozenset({"risk", "data_quality"}),
    )
    report = evaluate_model_observations(rows, policy)
    assert report.passed_gate
    assert report.p95_latency_ms == 500
    assert report.average_cost_usd == pytest.approx(0.02)


def test_model_evaluation_can_explicitly_disable_evidence_requirement():
    rows = tuple(replace(row, evidence_ids=()) for row in observations())
    report = evaluate_model_observations(
        rows, ModelEvaluationPolicy(minimum_cases=20, require_evidence=False)
    )
    assert report.passed_gate
    assert report.evidence_coverage_ratio == 0.0
    assert report.shared_evidence_ratio == 0.0


def test_model_evaluation_shared_evidence_ratio_is_deterministic():
    rows = observations(duplicate_evidence=True)
    strict = evaluate_model_observations(
        rows, ModelEvaluationPolicy(minimum_cases=20, maximum_shared_evidence_ratio=0.0)
    )
    permissive = evaluate_model_observations(
        rows, ModelEvaluationPolicy(minimum_cases=20, maximum_shared_evidence_ratio=0.95)
    )
    assert strict.shared_evidence_ratio == pytest.approx(0.95)
    assert not strict.passed_gate
    assert permissive.passed_gate


def test_average_cost_aggregation_does_not_overflow_for_large_finite_costs():
    rows = observations(cost=1e308)
    report = evaluate_model_observations(
        rows, ModelEvaluationPolicy(maximum_average_cost_usd=1e308)
    )
    assert report.passed_gate
    assert report.average_cost_usd == pytest.approx(1e308)
