"""Mandate-aware comparison of five portfolio profiles.

Adapted from AURORA-CEO's profile catalogue. Thresholds are provisional
product-policy inputs, not validated risk advice or automatic allocations.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math


class ProfileSuitabilityStatus(str, Enum):
    ELIGIBLE_FOR_HUMAN_REVIEW = "eligible_for_human_review"
    NOT_ELIGIBLE = "not_eligible"
    UNASSESSED = "unassessed"


SUITABILITY_POLICY_VERSION = "2026-12-14-draft-1"
SUITABILITY_POLICY_APPROVED = False


@dataclass(frozen=True, slots=True)
class PortfolioProfile:
    profile_id: str
    name: str
    objective: str
    required_drawdown_budget_pct: float
    minimum_horizon_months: int
    liquidity_emphasis: str
    principal_cautions: tuple[str, ...]
    policy_status: str = "PROVISIONAL_NOT_APPROVED"


PROFILES: tuple[PortfolioProfile, ...] = (
    PortfolioProfile("capital_preservation", "Capital Preservation & Liquidity",
                     "Prioritize capital preservation and liquidity within the mandate.",
                     5.0, 3, "high",
                     ("Capital loss remains possible.", "Inflation and counterparty risks remain.")),
    PortfolioProfile("defensive_income", "Defensive Income",
                     "Seek income within a comparatively constrained risk budget.",
                     8.0, 6, "high_to_moderate",
                     ("Income is not guaranteed.", "Credit and interest-rate risks remain.")),
    PortfolioProfile("balanced", "Balanced",
                     "Balance growth and income within a moderate risk budget.",
                     15.0, 12, "moderate",
                     ("Diversification does not eliminate losses.", "Correlations may rise under stress.")),
    PortfolioProfile("growth", "Growth",
                     "Prioritize long-term capital appreciation within a higher risk budget.",
                     25.0, 24, "horizon_dependent",
                     ("Large drawdowns and long recovery periods are possible.",)),
    PortfolioProfile("opportunistic", "Opportunistic / Higher-Risk",
                     "Evaluate selective higher-risk opportunities under explicit constraints.",
                     35.0, 12, "instrument_and_mandate_dependent",
                     ("Losses can be substantial.", "No leverage or execution is implied or authorized.")),
)


@dataclass(frozen=True, slots=True)
class ClientMandate:
    jurisdiction_approved: bool | None
    data_complete: bool | None
    capacity_drawdown_pct: float | None
    tolerance_drawdown_pct: float | None
    horizon_months: int | None
    liquidity_need_days: int | None = None
    allowed_profile_ids: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class ProfileAssessment:
    profile: PortfolioProfile
    status: ProfileSuitabilityStatus
    reasons: tuple[str, ...]
    effective_drawdown_budget_pct: float | None


def _optional_nonnegative(value: float | None, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite non-negative number or None")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field} must be a finite non-negative number or None") from exc
    if not math.isfinite(numeric) or numeric < 0:
        raise ValueError(f"{field} must be a finite non-negative number or None")
    return numeric


def assess_profiles(mandate: ClientMandate | None) -> tuple[ProfileAssessment, ...]:
    """Return all profile rows; unknown mandatory facts never become approval."""
    if mandate is None:
        return tuple(ProfileAssessment(
            profile, ProfileSuitabilityStatus.UNASSESSED,
            ("client_mandate_not_supplied",), None
        ) for profile in PROFILES)

    if not isinstance(mandate, ClientMandate):
        raise TypeError("mandate must be a ClientMandate instance or None")

    for name, value in (("jurisdiction_approved", mandate.jurisdiction_approved),
                        ("data_complete", mandate.data_complete)):
        if value is not None and type(value) is not bool:
            raise ValueError(f"{name} must be true, false or None")

    capacity = _optional_nonnegative(mandate.capacity_drawdown_pct, "capacity_drawdown_pct")
    tolerance = _optional_nonnegative(mandate.tolerance_drawdown_pct, "tolerance_drawdown_pct")
    if mandate.horizon_months is not None and (
        isinstance(mandate.horizon_months, bool)
        or not isinstance(mandate.horizon_months, int)
        or mandate.horizon_months < 0
    ):
        raise ValueError("horizon_months must be a non-negative integer or None")
    if mandate.liquidity_need_days is not None and (
        isinstance(mandate.liquidity_need_days, bool)
        or not isinstance(mandate.liquidity_need_days, int)
        or mandate.liquidity_need_days < 0
    ):
        raise ValueError("liquidity_need_days must be a non-negative integer or None")
    if mandate.allowed_profile_ids is not None:
        if not isinstance(mandate.allowed_profile_ids, tuple) or any(
            not isinstance(profile_id, str) or not profile_id.strip()
            for profile_id in mandate.allowed_profile_ids
        ):
            raise ValueError("allowed_profile_ids must be an immutable tuple of profile identifiers")
        if len(set(mandate.allowed_profile_ids)) != len(mandate.allowed_profile_ids):
            raise ValueError("allowed_profile_ids must be unique")
        known = {profile.profile_id for profile in PROFILES}
        if not set(mandate.allowed_profile_ids).issubset(known):
            raise ValueError("allowed_profile_ids contains an unknown profile")

    missing = tuple(name for name, value in (
        ("jurisdiction_approval", mandate.jurisdiction_approved),
        ("data_completeness", mandate.data_complete),
        ("risk_capacity", capacity),
        ("risk_tolerance", tolerance),
        ("investment_horizon", mandate.horizon_months),
        ("liquidity_need", mandate.liquidity_need_days),
    ) if value is None)
    effective = min(capacity, tolerance) if capacity is not None and tolerance is not None else None
    allowed = None if mandate.allowed_profile_ids is None else set(mandate.allowed_profile_ids)

    results = []
    for profile in PROFILES:
        reasons: list[str] = []
        if mandate.jurisdiction_approved is False:
            reasons.append("jurisdiction_not_approved")
        if mandate.data_complete is False:
            reasons.append("required_data_incomplete")
        if allowed is not None and profile.profile_id not in allowed:
            reasons.append("profile_outside_client_mandate")
        if SUITABILITY_POLICY_APPROVED:
            if effective is not None and effective < profile.required_drawdown_budget_pct:
                reasons.append("required_drawdown_budget_exceeds_client_capacity_or_tolerance")
            if mandate.horizon_months is not None and mandate.horizon_months < profile.minimum_horizon_months:
                reasons.append("investment_horizon_below_profile_minimum")
        if reasons:
            status = ProfileSuitabilityStatus.NOT_ELIGIBLE
        elif missing:
            status = ProfileSuitabilityStatus.UNASSESSED
            reasons.append("missing_mandatory_facts:" + ",".join(missing))
        elif not SUITABILITY_POLICY_APPROVED:
            status = ProfileSuitabilityStatus.UNASSESSED
            reasons.append("suitability_policy_not_approved")
            reasons.append("provisional_profile_thresholds_not_applied")
        else:
            status = ProfileSuitabilityStatus.ELIGIBLE_FOR_HUMAN_REVIEW
            reasons.append("hard_gates_passed_human_review_still_required")
        if mandate.liquidity_need_days is not None:
            # No numeric profile liquidity thresholds have approved governance
            # evidence. Do not invent a cutoff: preserve the client input and
            # force explicit human liquidity review for every profile.
            reasons.append("liquidity_requirement_requires_approved_policy_and_human_review")
        results.append(ProfileAssessment(profile, status, tuple(reasons), effective))
    return tuple(results)


def build_profile_comparison_payload(mandate: ClientMandate | None) -> dict:
    """Return all five profile rows, including unsuitable and unassessed rows."""
    assessments = assess_profiles(mandate)
    return {
        "profiles": [{
            "profile_id": item.profile.profile_id,
            "name": item.profile.name,
            "objective": item.profile.objective,
            "status": item.status.value,
            "reasons": list(item.reasons),
            "required_drawdown_budget_pct": item.profile.required_drawdown_budget_pct,
            "effective_client_drawdown_budget_pct": item.effective_drawdown_budget_pct,
            "minimum_horizon_months": item.profile.minimum_horizon_months,
            "liquidity_emphasis": item.profile.liquidity_emphasis,
            "principal_cautions": list(item.profile.principal_cautions),
            "policy_status": item.profile.policy_status,
            "visible": True,
        } for item in assessments],
        "profile_count": len(assessments),
        "suitability_policy_version": SUITABILITY_POLICY_VERSION,
        "suitability_policy_approved": SUITABILITY_POLICY_APPROVED,
        "provisional_profile_thresholds_applied": SUITABILITY_POLICY_APPROVED,
        "client_liquidity_need_days": (
            None if mandate is None else mandate.liquidity_need_days
        ),
        "assessment_scope": "portfolio_profile_comparison_only",
        "psychometric_assessment_validated": False,
        "suitability_approved": False,
        "is_investment_recommendation": False,
        "requires_authorized_human_decision": True,
        "execution_authorized": False,
    }
