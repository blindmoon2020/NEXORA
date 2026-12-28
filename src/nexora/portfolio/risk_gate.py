"""Independent, fail-closed portfolio-level risk policy gate.

This module evaluates already-computed risk evidence. It does not construct
portfolios, generate investment advice, approve orders or execute transactions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Mapping, Sequence

from .multi_asset_risk import BaseCurrencyReturnPanel, MultiAssetRiskResult
from .risk_budget import PortfolioRiskReport, validate_covariance_matrix
from .factor_model import FactorRiskReport


@dataclass(frozen=True, slots=True)
class PortfolioRiskPolicy:
    policy_id: str
    version: str
    max_portfolio_volatility: float
    max_data_age_seconds: int
    minimum_observations: int
    required_exposure_dimensions: tuple[str, ...]
    max_concentration_by_dimension: Mapping[str, float]
    max_abs_factor_exposure: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.policy_id, str) or not self.policy_id.strip():
            raise ValueError("policy_id must be non-empty")
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("policy version must be non-empty")
        if (isinstance(self.max_portfolio_volatility, bool)
                or not isinstance(self.max_portfolio_volatility, (int, float))
                or not math.isfinite(float(self.max_portfolio_volatility))
                or self.max_portfolio_volatility <= 0):
            raise ValueError("max_portfolio_volatility must be finite and positive")
        if (isinstance(self.max_data_age_seconds, bool)
                or not isinstance(self.max_data_age_seconds, int)
                or self.max_data_age_seconds < 1):
            raise ValueError("max_data_age_seconds must be a positive integer")
        if (isinstance(self.minimum_observations, bool)
                or not isinstance(self.minimum_observations, int)
                or self.minimum_observations < 3):
            raise ValueError("minimum_observations must be at least three")
        if not isinstance(self.required_exposure_dimensions, tuple):
            raise ValueError("required_exposure_dimensions must be an immutable tuple")
        if (len(set(self.required_exposure_dimensions)) != len(self.required_exposure_dimensions)
                or any(not isinstance(item, str) or not item.strip()
                       for item in self.required_exposure_dimensions)):
            raise ValueError("required exposure dimensions must be unique non-empty strings")
        if not isinstance(self.max_concentration_by_dimension, Mapping):
            raise ValueError("concentration limits must be a mapping")
        for dimension, limit in self.max_concentration_by_dimension.items():
            if (not isinstance(dimension, str) or not dimension.strip()
                    or isinstance(limit, bool) or not isinstance(limit, (int, float))
                    or not math.isfinite(float(limit)) or not 0 < limit <= 1):
                raise ValueError("concentration limits must be finite values in (0, 1]")
        if not isinstance(self.max_abs_factor_exposure, Mapping):
            raise ValueError("factor exposure limits must be a mapping")
        for factor, limit in self.max_abs_factor_exposure.items():
            if (not isinstance(factor, str) or not factor.strip()
                    or isinstance(limit, bool) or not isinstance(limit, (int, float))
                    or not math.isfinite(float(limit)) or limit < 0):
                raise ValueError("absolute factor exposure limits must be finite and non-negative")
        # A frozen dataclass does not freeze nested dicts. Copy and expose
        # read-only mappings so policy limits cannot change after validation.
        object.__setattr__(
            self, "max_concentration_by_dimension",
            MappingProxyType(dict(self.max_concentration_by_dimension)),
        )
        object.__setattr__(
            self, "max_abs_factor_exposure",
            MappingProxyType(dict(self.max_abs_factor_exposure)),
        )


@dataclass(frozen=True, slots=True)
class PortfolioRiskDecision:
    accepted: bool
    reasons: tuple[str, ...]
    policy_id: str
    policy_version: str
    portfolio_volatility: float | None
    observation_count: int
    latest_observation_ts: int | None
    base_currency: str | None
    requires_authorized_human_decision: bool = True
    execution_authorized: bool = False
    factor_exposure: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.factor_exposure, Mapping):
            raise TypeError("factor_exposure must be a mapping")
        object.__setattr__(self, "factor_exposure", MappingProxyType(dict(self.factor_exposure)))


class PortfolioRiskGate:
    """Independent policy gate for a computed multi-asset risk result."""

    def evaluate(
        self,
        *,
        result: MultiAssetRiskResult,
        exposures: Mapping[str, Mapping[str, float]],
        policy: PortfolioRiskPolicy,
        now_ts: int,
        factor_risk: FactorRiskReport | None = None,
    ) -> PortfolioRiskDecision:
        if not isinstance(policy, PortfolioRiskPolicy):
            raise TypeError("policy must be a validated PortfolioRiskPolicy")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(result, MultiAssetRiskResult):
            return self._reject(policy, ("portfolio_risk_result_missing_or_invalid",))
        if not isinstance(exposures, Mapping):
            return self._reject(policy, ("portfolio_exposures_missing_or_invalid",))

        panel = result.panel
        risk = result.risk
        if not isinstance(panel, BaseCurrencyReturnPanel):
            return self._reject(policy, ("portfolio_return_panel_missing_or_invalid",))
        reasons: list[str] = []
        timestamps = panel.timestamps
        observation_count = len(timestamps) if isinstance(timestamps, tuple) else 0
        latest_ts = timestamps[-1] if observation_count else None
        base_currency = panel.base_currency

        if observation_count < policy.minimum_observations:
            reasons.append("insufficient_portfolio_risk_observations")
        if not isinstance(timestamps, tuple) or not timestamps or any(
            isinstance(ts, bool) or not isinstance(ts, int) or ts < 0 for ts in timestamps
        ):
            reasons.append("portfolio_risk_timestamps_missing_or_invalid")
        elif tuple(sorted(set(timestamps))) != timestamps:
            reasons.append("portfolio_risk_timestamps_not_strictly_increasing")
        elif latest_ts is not None and latest_ts > now_ts:
            reasons.append("portfolio_risk_data_is_future_dated")
        elif latest_ts is not None and now_ts - latest_ts > policy.max_data_age_seconds:
            reasons.append("portfolio_risk_data_is_stale")

        if (not isinstance(base_currency, str) or len(base_currency) != 3
                or not base_currency.isascii() or not base_currency.isalpha()
                or base_currency.upper() != base_currency):
            reasons.append("portfolio_base_currency_invalid")

        if not isinstance(risk, PortfolioRiskReport):
            return self._reject(policy, ("portfolio_risk_metrics_missing_or_invalid",))
        try:
            validate_covariance_matrix(risk.covariance)
            covariance_assets = set(risk.covariance)
            if set(panel.returns) != covariance_assets:
                raise ValueError("return panel and covariance asset sets differ")
            if set(risk.marginal_risk) != covariance_assets or set(risk.risk_contribution) != covariance_assets:
                raise ValueError("risk metric asset sets differ")
            for asset, series in panel.returns.items():
                if (not isinstance(series, tuple) or len(series) != observation_count
                        or any(isinstance(value, bool) or not isinstance(value, (int, float))
                               or not math.isfinite(float(value)) or value <= -1.0
                               for value in series)):
                    raise ValueError("return series is invalid")
            for metrics in (risk.marginal_risk, risk.risk_contribution):
                if any(isinstance(value, bool) or not isinstance(value, (int, float))
                       or not math.isfinite(float(value)) for value in metrics.values()):
                    raise ValueError("risk metrics contain invalid values")
            if (isinstance(risk.volatility, (int, float))
                    and not isinstance(risk.volatility, bool)
                    and math.isfinite(float(risk.volatility))):
                contribution_values = tuple(float(value) for value in risk.risk_contribution.values())
                marginal_values = tuple(float(value) for value in risk.marginal_risk.values())
                if risk.volatility > 0:
                    if not math.isclose(
                        sum(contribution_values), 1.0, rel_tol=1e-8, abs_tol=1e-8
                    ):
                        raise ValueError("portfolio risk contributions do not reconcile to one")
                elif (any(abs(value) > 1e-12 for value in contribution_values)
                      or any(abs(value) > 1e-12 for value in marginal_values)):
                    raise ValueError("zero-volatility portfolio must have zero marginal risk and contributions")
            if not isinstance(risk.covariance, Mapping) or not covariance_assets:
                raise ValueError("covariance matrix is empty")
        except (TypeError, ValueError, KeyError):
            reasons.append("portfolio_risk_evidence_integrity_invalid")

        volatility = risk.volatility
        if (isinstance(volatility, bool) or not isinstance(volatility, (int, float))
                or not math.isfinite(float(volatility)) or volatility < 0):
            reasons.append("portfolio_volatility_invalid")
            volatility_value = None
        else:
            volatility_value = float(volatility)
            if volatility_value > policy.max_portfolio_volatility:
                reasons.append("portfolio_volatility_exceeds_policy_limit")

        for dimension in policy.required_exposure_dimensions:
            buckets = exposures.get(dimension)
            if not isinstance(buckets, Mapping) or not buckets:
                reasons.append(f"required_exposure_dimension_missing:{dimension}")
                continue
            dimension_values = []
            valid_dimension = True
            for category, weight in buckets.items():
                if (not isinstance(category, str) or not category.strip()
                        or isinstance(weight, bool) or not isinstance(weight, (int, float))
                        or not math.isfinite(float(weight)) or weight < 0):
                    valid_dimension = False
                    break
                dimension_values.append(float(weight))
            if not valid_dimension or not math.isclose(
                sum(dimension_values), 1.0, rel_tol=1e-9, abs_tol=1e-9
            ):
                reasons.append(f"required_exposure_dimension_invalid:{dimension}")

        for dimension, limit in policy.max_concentration_by_dimension.items():
            buckets = exposures.get(dimension)
            if not isinstance(buckets, Mapping) or not buckets:
                reasons.append(f"concentration_exposure_missing:{dimension}")
                continue
            values: list[float] = []
            valid = True
            for category, weight in buckets.items():
                if (not isinstance(category, str) or not category.strip()
                        or isinstance(weight, bool) or not isinstance(weight, (int, float))
                        or not math.isfinite(float(weight)) or weight < 0):
                    valid = False
                    break
                values.append(float(weight))
            if not valid or not math.isclose(sum(values), 1.0, rel_tol=1e-9, abs_tol=1e-9):
                reasons.append(f"concentration_exposure_invalid:{dimension}")
            elif any(value > float(limit) + 1e-12 for value in values):
                reasons.append(f"concentration_limit_exceeded:{dimension}")

        factor_exposure: Mapping[str, float] = {}
        if policy.max_abs_factor_exposure:
            if not isinstance(factor_risk, FactorRiskReport):
                reasons.append("factor_risk_evidence_missing_or_invalid")
            else:
                try:
                    validate_covariance_matrix(factor_risk.factor_covariance)
                    factors = set(factor_risk.factor_covariance)
                    if (set(factor_risk.factor_exposure) != factors
                            or set(factor_risk.factor_risk_contribution) != factors):
                        raise ValueError("factor report keys do not match covariance")
                    if not set(policy.max_abs_factor_exposure).issubset(factors):
                        raise ValueError("policy references an unknown factor")
                    if any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(float(value))
                           for value in factor_risk.factor_exposure.values()):
                        raise ValueError("factor exposure is invalid")
                    variance_values = (
                        factor_risk.factor_variance,
                        factor_risk.specific_variance,
                        factor_risk.total_variance,
                    )
                    if any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(float(value)) or value < 0
                           for value in variance_values):
                        raise ValueError("factor variances are invalid")
                    contributions = (
                        *factor_risk.factor_risk_contribution.values(),
                        *factor_risk.specific_risk_contribution.values(),
                    )
                    if set(factor_risk.specific_risk_contribution) != set(panel.returns):
                        raise ValueError("specific-risk contribution assets do not match portfolio assets")
                    if any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(float(value)) or value < 0
                           for value in contributions):
                        raise ValueError("factor contributions are invalid")
                    variance_scale = max(
                        abs(float(factor_risk.factor_variance)),
                        abs(float(factor_risk.specific_variance)),
                        abs(float(factor_risk.total_variance)),
                    )
                    variance_tolerance = max(variance_scale * 1e-10, math.ulp(variance_scale) * 8)
                    if not math.isclose(
                        float(factor_risk.factor_variance) + float(factor_risk.specific_variance),
                        float(factor_risk.total_variance),
                        rel_tol=1e-8, abs_tol=variance_tolerance,
                    ):
                        raise ValueError("factor and specific variance do not reconcile to total variance")
                    volatility_components = (
                        ("factor_volatility", factor_risk.factor_volatility, factor_risk.factor_variance),
                        ("specific_volatility", factor_risk.specific_volatility, factor_risk.specific_variance),
                        ("total_volatility", factor_risk.total_volatility, factor_risk.total_variance),
                    )
                    for component_name, component_volatility, component_variance in volatility_components:
                        if (isinstance(component_volatility, bool)
                                or not isinstance(component_volatility, (int, float))
                                or not math.isfinite(float(component_volatility))
                                or component_volatility < 0
                                or not math.isclose(
                                    float(component_volatility) ** 2,
                                    float(component_variance),
                                    rel_tol=1e-8, abs_tol=variance_tolerance,
                                )):
                            raise ValueError(f"{component_name} does not reconcile to its variance")
                    factor_share = sum(float(v) for v in factor_risk.factor_risk_contribution.values())
                    specific_share = sum(float(v) for v in factor_risk.specific_risk_contribution.values())
                    if factor_risk.total_variance > 0:
                        expected_factor_share = float(factor_risk.factor_variance) / float(factor_risk.total_variance)
                        expected_specific_share = float(factor_risk.specific_variance) / float(factor_risk.total_variance)
                        if (not math.isclose(factor_share, expected_factor_share, rel_tol=1e-8, abs_tol=1e-8)
                                or not math.isclose(specific_share, expected_specific_share,
                                                    rel_tol=1e-8, abs_tol=1e-8)
                                or not math.isclose(factor_share + specific_share, 1.0,
                                                    rel_tol=1e-8, abs_tol=1e-8)):
                            raise ValueError("factor and specific risk contributions do not reconcile")
                    elif (any(abs(float(value)) > 1e-12 for value in (
                              *factor_risk.factor_risk_contribution.values(),
                              *factor_risk.specific_risk_contribution.values()
                          ))):
                        raise ValueError("zero-variance factor model must have zero risk contributions")
                    factor_exposure = dict(factor_risk.factor_exposure)
                except (TypeError, ValueError, KeyError):
                    reasons.append("factor_risk_evidence_integrity_invalid")
                else:
                    for factor, limit in policy.max_abs_factor_exposure.items():
                        if abs(float(factor_exposure[factor])) > float(limit) + 1e-12:
                            reasons.append(f"factor_exposure_exceeds_policy_limit:{factor}")

        return PortfolioRiskDecision(
            accepted=not reasons,
            reasons=tuple(reasons),
            policy_id=policy.policy_id,
            policy_version=policy.version,
            portfolio_volatility=volatility_value,
            observation_count=observation_count,
            latest_observation_ts=latest_ts,
            base_currency=base_currency,
            factor_exposure=factor_exposure,
        )

    @staticmethod
    def _reject(policy: PortfolioRiskPolicy, reasons: Sequence[str]) -> PortfolioRiskDecision:
        return PortfolioRiskDecision(
            accepted=False,
            reasons=tuple(reasons),
            policy_id=policy.policy_id,
            policy_version=policy.version,
            portfolio_volatility=None,
            observation_count=0,
            latest_observation_ts=None,
            base_currency=None,
        )
