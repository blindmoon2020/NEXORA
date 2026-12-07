from __future__ import annotations

import pytest

from nexora.research.experiment import ResearchRunManifest


def manifest(**overrides):
    values = dict(
        experiment_id="exp-1",
        registration_sha256="a" * 64,
        dataset_snapshot_sha256="b" * 64,
        code_commit_sha="c" * 40,
        configuration={"strategy": "trend", "lookback": 20},
        cost_assumptions={"spread_bps": 1.2, "slippage_bps": 0.8, "borrow_bps": 0.2},
    )
    values.update(overrides)
    return ResearchRunManifest.build(**values)


def test_manifest_is_deterministic_and_binds_all_material_inputs():
    base = manifest()
    assert base.verify()
    assert base.manifest_sha256 == manifest().manifest_sha256
    assert base.manifest_sha256 != manifest(code_commit_sha="d" * 40).manifest_sha256
    assert base.manifest_sha256 != manifest(dataset_snapshot_sha256="e" * 64).manifest_sha256
    assert base.manifest_sha256 != manifest(configuration={"strategy": "mean-reversion"}).manifest_sha256


def test_manifest_costs_are_sorted_and_cost_change_changes_hash():
    assert manifest().cost_assumptions == (
        ("borrow_bps", 0.2), ("slippage_bps", 0.8), ("spread_bps", 1.2)
    )
    assert manifest().manifest_sha256 != manifest(
        cost_assumptions={"spread_bps": 2, "slippage_bps": .8, "borrow_bps": .2}
    ).manifest_sha256


@pytest.mark.parametrize("kwargs", [
    {"registration_sha256": "bad"},
    {"dataset_snapshot_sha256": "G" * 64},
    {"code_commit_sha": "1" * 39},
    {"configuration": {}},
    {"configuration": {"bad": float("nan")}},
    {"cost_assumptions": {}},
    {"cost_assumptions": {"borrow": True}},
    {"cost_assumptions": {"borrow": -1}},
])
def test_manifest_rejects_missing_or_invalid_evidence(kwargs):
    with pytest.raises(ValueError):
        manifest(**kwargs)


def test_manifest_tampering_is_detected():
    original = manifest()
    tampered = ResearchRunManifest(
        original.experiment_id, original.registration_sha256,
        "f" * 64, original.code_commit_sha, original.configuration_sha256,
        original.cost_assumptions, original.manifest_sha256,
    )
    assert not tampered.verify()
