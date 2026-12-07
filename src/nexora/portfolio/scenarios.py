"""Deterministic portfolio stress scenarios and suitability-linked loss limits."""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class StressScenario:
    scenario_id: str
    description: str
    asset_shocks: Mapping[str, float]

    def __post_init__(self):
        if not self.scenario_id.strip() or not self.description.strip() or not self.asset_shocks:
            raise ValueError("scenario identity, description and shocks are required")
        if any(not isinstance(k, str) or not k.strip() for k in self.asset_shocks):
            raise ValueError("scenario asset identifiers must be non-empty")
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(float(v)) or v <= -1 for v in self.asset_shocks.values()):
            raise ValueError("scenario shocks must be numeric, finite and greater than -100%")


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario_id: str
    portfolio_return: float
    portfolio_loss_pct: float
    breached: bool


@dataclass(frozen=True, slots=True)
class ScenarioAssessment:
    accepted: bool
    results: tuple[ScenarioResult, ...]
    maximum_stress_loss_pct: float
    reasons: tuple[str, ...]


def assess_scenarios(weights: Mapping[str, float], scenarios: Sequence[StressScenario], *,
                     max_stress_loss_pct: float, customer_loss_ceiling_pct: float | None = None) -> ScenarioAssessment:
    if not weights or not scenarios:
        raise ValueError("portfolio weights and at least one scenario are required")
    if (isinstance(max_stress_loss_pct, bool)
            or not isinstance(max_stress_loss_pct, (int, float))
            or not math.isfinite(float(max_stress_loss_pct)) or max_stress_loss_pct < 0):
        raise ValueError("max_stress_loss_pct must be a finite non-negative number")
    if customer_loss_ceiling_pct is not None and (
        isinstance(customer_loss_ceiling_pct, bool)
        or not isinstance(customer_loss_ceiling_pct, (int, float))
        or not math.isfinite(float(customer_loss_ceiling_pct)) or customer_loss_ceiling_pct < 0
    ):
        raise ValueError("customer loss ceiling must be finite and non-negative")
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(float(v)) or v < 0 for v in weights.values()):
        raise ValueError("weights must be numeric, finite and non-negative")
    if not math.isclose(sum(weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("weights must sum to one")
    if len({s.scenario_id for s in scenarios}) != len(scenarios):
        raise ValueError("scenario ids must be unique")
    results = []
    for scenario in scenarios:
        if set(scenario.asset_shocks) != set(weights):
            raise ValueError("each scenario must provide an explicit shock for every portfolio asset")
        portfolio_return = sum(weights[a] * scenario.asset_shocks[a] for a in weights)
        loss_pct = max(0.0, -portfolio_return * 100.0)
        results.append(ScenarioResult(scenario.scenario_id, portfolio_return, loss_pct,
                                      loss_pct > max_stress_loss_pct))
    maximum = max(item.portfolio_loss_pct for item in results)
    reasons = []
    if maximum > max_stress_loss_pct:
        reasons.append("portfolio_stress_loss_exceeds_policy_limit")
    if customer_loss_ceiling_pct is not None and maximum > customer_loss_ceiling_pct:
        reasons.append("portfolio_stress_loss_exceeds_customer_suitability_ceiling")
    return ScenarioAssessment(not reasons, tuple(results), maximum, tuple(reasons))


def validate_group_exposure(weights: Mapping[str, float], groups: Mapping[str, str], *,
                            max_group_weight: float) -> Mapping[str, float]:
    if (isinstance(max_group_weight, bool)
            or not isinstance(max_group_weight, (int, float))
            or not math.isfinite(float(max_group_weight))
            or not 0 < max_group_weight <= 1):
        raise ValueError("max_group_weight must be a number in (0, 1]")
    if set(weights) != set(groups) or not weights:
        raise ValueError("every asset must have exactly one group")
    exposure: dict[str, float] = {}
    for asset, weight in weights.items():
        group = groups[asset]
        if (not isinstance(group, str) or not group.strip()
                or isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight)) or weight < 0):
            raise ValueError("invalid group or asset weight")
        exposure[group] = exposure.get(group, 0.0) + weight
    if any(value > max_group_weight + 1e-12 for value in exposure.values()):
        raise ValueError("group concentration limit exceeded")
    return dict(sorted(exposure.items()))
