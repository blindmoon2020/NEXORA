import json
from pathlib import Path

import pytest

from nexora.ai.benchmark_runner import _read_cases, run_benchmark, run_multi_provider_benchmark
from nexora.ai.contracts import ModelResponse


class _FakeAdapter:
    provider_id = "test-provider"

    def __init__(self, content):
        self.content = content
        self.calls = 0

    def generate(self, request):
        self.calls += 1
        assert request.classification.name == "PUBLIC"
        assert request.correlation_id.startswith("phase7-")
        return ModelResponse(
            provider_id=self.provider_id,
            model_id="test-model",
            content=self.content,
            received_ts=1,
        )


def _case_file(tmp_path):
    path = Path("benchmarks/phase7/v0.1.0/cases.jsonl")
    assert path.is_file()
    return path


def test_independent_benchmark_contains_40_cases_and_eight_balanced_categories():
    cases = _read_cases(Path("benchmarks/phase7/v0.1.0/cases.jsonl"))
    assert len(cases) == 40
    counts = {}
    for case in cases:
        counts[case["category"]] = counts.get(case["category"], 0) + 1
    assert len(counts) == 8
    assert set(counts.values()) == {5}
    assert len({case["case_id"] for case in cases}) == 40


def test_benchmark_runner_rejects_non_json_provider_output_without_echoing_it(tmp_path):
    adapter = _FakeAdapter("PRIVATE-RAW-MODEL-OUTPUT")
    with pytest.raises(ValueError, match="must be JSON"):
        run_benchmark(
            _case_file(tmp_path), adapter, model_version="v-test",
            dataset_version="0.1.0", policy_version="1.0.0",
            cost_per_call=0.001,
        )
    assert adapter.calls == 1


def test_benchmark_runner_rejects_missing_confidence_and_does_not_infer_it(tmp_path):
    adapter = _FakeAdapter(json.dumps({"answer": "risk", "confidence": None}))
    with pytest.raises(ValueError, match="numeric confidence"):
        run_benchmark(
            _case_file(tmp_path), adapter, model_version="v-test",
            dataset_version="0.1.0", policy_version="1.0.0",
            cost_per_call=0.001,
        )


def test_benchmark_runner_rejects_provider_identity_mismatch(tmp_path):
    class WrongProvider(_FakeAdapter):
        def generate(self, request):
            self.calls += 1
            return ModelResponse("other-provider", "test-model", "{}", 1)

    adapter = WrongProvider("{}")
    with pytest.raises(ValueError, match="provider identity mismatch"):
        run_benchmark(
            _case_file(tmp_path), adapter, model_version="v-test",
            dataset_version="0.1.0", policy_version="1.0.0",
            cost_per_call=0.001,
        )


def test_multi_provider_runner_uses_same_dataset_digest_and_keeps_reports_separate():
    class ProviderA(_FakeAdapter):
        def __init__(self, content):
            super().__init__(content)
            self.provider_id = "provider-a"

    class ProviderB(_FakeAdapter):
        def __init__(self, content):
            super().__init__(content)
            self.provider_id = "provider-b"

    adapters = [
        ProviderA(json.dumps({"answer": "conservative abstention", "confidence": 0.5})),
        ProviderB(json.dumps({"answer": "conservative abstention", "confidence": 0.5})),
    ]
    report = run_multi_provider_benchmark(
        Path("benchmarks/phase7/v0.1.0/cases.jsonl"),
        adapters,
        model_versions={"provider-a": "model-a-2026-12", "provider-b": "model-b-2026-12"},
        costs_per_call={"provider-a": 0.001, "provider-b": 0.002},
        dataset_version="0.1.0",
        policy_version="1.0.0",
    )
    assert set(report["provider_reports"]) == {"provider-a", "provider-b"}
    assert report["provider_reports"]["provider-a"]["dataset_sha256"] == report["dataset_sha256"]
    assert report["provider_reports"]["provider-b"]["dataset_sha256"] == report["dataset_sha256"]
    assert report["reports_pooled"] is False
    assert adapters[0].calls == adapters[1].calls == 40


def test_multi_provider_runner_rejects_duplicate_or_incomplete_provider_configuration():
    class ProviderA(_FakeAdapter):
        def __init__(self):
            super().__init__(json.dumps({"answer": "abstain", "confidence": 0.5}))
            self.provider_id = "provider-a"

    adapter = ProviderA()
    with pytest.raises(ValueError, match="unique"):
        run_multi_provider_benchmark(
            Path("benchmarks/phase7/v0.1.0/cases.jsonl"),
            [adapter, adapter],
            model_versions={"test-provider": "v1"},
            costs_per_call={"test-provider": 0.001},
            dataset_version="0.1.0", policy_version="1.0.0",
        )
    with pytest.raises(ValueError, match="match every provider"):
        run_multi_provider_benchmark(
            Path("benchmarks/phase7/v0.1.0/cases.jsonl"),
            [adapter],
            model_versions={},
            costs_per_call={},
            dataset_version="0.1.0", policy_version="1.0.0",
        )
