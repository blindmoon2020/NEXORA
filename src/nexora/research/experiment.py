"""Reproducible research run manifests bound to immutable inputs and code."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Mapping


def _digest(name: str, value: str, length: int) -> None:
    if not isinstance(value, str) or len(value) != length or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{name} must be a lowercase hexadecimal digest of length {length}")


@dataclass(frozen=True, slots=True)
class ResearchRunManifest:
    experiment_id: str
    registration_sha256: str
    dataset_snapshot_sha256: str
    code_commit_sha: str
    configuration_sha256: str
    cost_assumptions: tuple[tuple[str, float], ...]
    manifest_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.experiment_id, str) or not self.experiment_id.strip():
            raise ValueError("experiment_id is required")
        _digest("registration_sha256", self.registration_sha256, 64)
        _digest("dataset_snapshot_sha256", self.dataset_snapshot_sha256, 64)
        _digest("code_commit_sha", self.code_commit_sha, 40)
        _digest("configuration_sha256", self.configuration_sha256, 64)
        _digest("manifest_sha256", self.manifest_sha256, 64)
        if not isinstance(self.cost_assumptions, tuple) or not self.cost_assumptions:
            raise ValueError("cost assumptions must be a non-empty immutable tuple")
        names = []
        for name, value in self.cost_assumptions:
            if not isinstance(name, str) or not name.strip():
                raise ValueError("cost assumption names are required")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
                raise ValueError("cost assumptions must be finite and non-negative")
            names.append(name)
        if names != sorted(set(names)):
            raise ValueError("cost assumption names must be unique and sorted")

    @classmethod
    def build(cls, *, experiment_id: str, registration_sha256: str,
              dataset_snapshot_sha256: str, code_commit_sha: str,
              configuration: Mapping[str, object],
              cost_assumptions: Mapping[str, float]) -> "ResearchRunManifest":
        if not isinstance(experiment_id, str) or not experiment_id.strip():
            raise ValueError("experiment_id is required")
        _digest("registration_sha256", registration_sha256, 64)
        _digest("dataset_snapshot_sha256", dataset_snapshot_sha256, 64)
        _digest("code_commit_sha", code_commit_sha, 40)
        if not isinstance(configuration, Mapping) or not configuration:
            raise ValueError("configuration must be a non-empty mapping")
        try:
            config_payload = json.dumps(configuration, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("configuration must be canonical JSON data") from exc
        config_hash = hashlib.sha256(config_payload.encode("utf-8")).hexdigest()
        if not isinstance(cost_assumptions, Mapping) or not cost_assumptions:
            raise ValueError("cost assumptions must be explicit")
        costs = []
        for name, value in cost_assumptions.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("cost assumption names are required")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
                raise ValueError("cost assumptions must be finite non-negative numbers")
            costs.append((name, float(value)))
        costs_tuple = tuple(sorted(costs))
        payload = {
            "experiment_id": experiment_id,
            "registration_sha256": registration_sha256,
            "dataset_snapshot_sha256": dataset_snapshot_sha256,
            "code_commit_sha": code_commit_sha,
            "configuration_sha256": config_hash,
            "cost_assumptions": costs_tuple,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return cls(experiment_id, registration_sha256, dataset_snapshot_sha256,
                   code_commit_sha, config_hash, costs_tuple, digest)

    def verify(self) -> bool:
        # The stored configuration hash is itself bound in the canonical manifest.
        payload = {
            "experiment_id": self.experiment_id,
            "registration_sha256": self.registration_sha256,
            "dataset_snapshot_sha256": self.dataset_snapshot_sha256,
            "code_commit_sha": self.code_commit_sha,
            "configuration_sha256": self.configuration_sha256,
            "cost_assumptions": self.cost_assumptions,
        }
        expected = hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
        return expected == self.manifest_sha256
