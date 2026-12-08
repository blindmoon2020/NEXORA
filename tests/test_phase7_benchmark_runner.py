import json
from pathlib import Path

import pytest

from nexora.ai.benchmark_runner import _read_cases, run_benchmark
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
