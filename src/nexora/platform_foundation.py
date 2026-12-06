"""Eight-stage NEXORA platform control foundation.

These dependency-light primitives are not production identity/KYC integrations,
licensed data adapters, deployed APIs, or live execution services.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import math
from threading import Lock
from typing import Generic, TypeVar

# 1. Security / tenant isolation
class AccessDenied(PermissionError):
    pass

@dataclass(frozen=True, slots=True)
class Principal:
    subject_id: str
    tenant_id: str
    roles: frozenset[str]
    scopes: frozenset[str]
    authenticated: bool
    mfa_verified: bool
    session_expires_at: int

@dataclass(frozen=True, slots=True)
class Resource:
    tenant_id: str
    required_roles: frozenset[str]
    required_scopes: frozenset[str]
    sensitive: bool = False

class AccessPolicy:
    def authorize(self, principal: Principal, resource: Resource, *, now_ts: int) -> None:
        if not principal.subject_id or not principal.tenant_id or not resource.tenant_id:
            raise AccessDenied("missing identity or tenant context")
        if not principal.authenticated or principal.session_expires_at <= now_ts:
            raise AccessDenied("authentication required or session expired")
        if principal.tenant_id != resource.tenant_id:
            raise AccessDenied("cross-tenant access denied")
        if not resource.required_roles.issubset(principal.roles):
            raise AccessDenied("required role missing")
        if not resource.required_scopes.issubset(principal.scopes):
            raise AccessDenied("required scope missing")
        if resource.sensitive and not principal.mfa_verified:
            raise AccessDenied("MFA required for sensitive resource")

# 2. Identity / KYC workflow boundary
class OnboardingStatus(str, Enum):
    PENDING = "pending"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    REJECTED = "rejected"

@dataclass(frozen=True, slots=True)
class OnboardingCase:
    case_id: str
    customer_id: str
    jurisdiction: str
    consent_recorded: bool = False
    identity_verified: bool = False
    sanctions_screened: bool = False
    source_of_funds_reviewed: bool = False
    status: OnboardingStatus = OnboardingStatus.PENDING
    reviewer_id: str = ""

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (self.case_id, self.customer_id, self.jurisdiction)):
            raise ValueError("case, customer and jurisdiction are required")
        if self.status == OnboardingStatus.APPROVED and not (
            self.consent_recorded and self.identity_verified and self.sanctions_screened
            and self.source_of_funds_reviewed and self.reviewer_id.strip()
        ):
            raise ValueError("approval requires all checks and named human reviewer")

    def readiness(self) -> OnboardingStatus:
        return OnboardingStatus.READY_FOR_REVIEW if all((
            self.consent_recorded, self.identity_verified, self.sanctions_screened,
            self.source_of_funds_reviewed)) else OnboardingStatus.PENDING

    def approve(self, *, reviewer_id: str) -> "OnboardingCase":
        if self.readiness() != OnboardingStatus.READY_FOR_REVIEW or not reviewer_id.strip():
            raise ValueError("case is not ready for human approval")
        return OnboardingCase(self.case_id, self.customer_id, self.jurisdiction,
            self.consent_recorded, self.identity_verified, self.sanctions_screened,
            self.source_of_funds_reviewed, OnboardingStatus.APPROVED, reviewer_id)

# 3. Investor suitability
class SuitabilityStatus(str, Enum):
    SUITABLE = "suitable"
    RESTRICTED = "restricted"
    INSUFFICIENT_DATA = "insufficient_data"

@dataclass(frozen=True, slots=True)
class InvestorProfile:
    customer_id: str
    questionnaire_version: str
    risk_capacity_pct: float
    risk_tolerance_pct: float
    investment_horizon_months: int
    knowledge_level: int
    experience_years: float
    objectives: tuple[str, ...]
    liquidity_need_within_12m: bool
    answers_confirmed: bool

    def __post_init__(self):
        if not self.customer_id.strip() or not self.questionnaire_version.strip():
            raise ValueError("customer and questionnaire version are required")
        for name, value in (("risk_capacity_pct", self.risk_capacity_pct),
                            ("risk_tolerance_pct", self.risk_tolerance_pct),
                            ("experience_years", self.experience_years)):
            if isinstance(value, bool) or not math.isfinite(float(value)) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.risk_capacity_pct > 100 or self.risk_tolerance_pct > 100:
            raise ValueError("risk percentages cannot exceed 100")
        if self.investment_horizon_months < 0 or not 0 <= self.knowledge_level <= 5:
            raise ValueError("invalid horizon or knowledge level")
        if not self.objectives or any(not x.strip() for x in self.objectives):
            raise ValueError("at least one objective is required")

@dataclass(frozen=True, slots=True)
class SuitabilityAssessment:
    customer_id: str
    status: SuitabilityStatus
    maximum_portfolio_loss_pct: float
    reasons: tuple[str, ...]
    questionnaire_version: str

def assess_suitability(profile: InvestorProfile, *, proposed_stress_loss_pct: float) -> SuitabilityAssessment:
    if isinstance(proposed_stress_loss_pct, bool) or not math.isfinite(float(proposed_stress_loss_pct)) or proposed_stress_loss_pct < 0:
        raise ValueError("proposed stress loss must be finite and non-negative")
    if not profile.answers_confirmed:
        return SuitabilityAssessment(profile.customer_id, SuitabilityStatus.INSUFFICIENT_DATA,
                                      0.0, ("answers_not_confirmed",), profile.questionnaire_version)
    ceiling = min(profile.risk_capacity_pct, profile.risk_tolerance_pct)
    reasons = []
    if profile.liquidity_need_within_12m: reasons.append("near_term_liquidity_need")
    if profile.investment_horizon_months < 12: reasons.append("short_investment_horizon")
    if profile.knowledge_level <= 1: reasons.append("limited_investment_knowledge")
    if proposed_stress_loss_pct > ceiling: reasons.append("proposed_stress_loss_exceeds_customer_risk_ceiling")
    status = SuitabilityStatus.RESTRICTED if reasons else SuitabilityStatus.SUITABLE
    return SuitabilityAssessment(profile.customer_id, status, ceiling, tuple(reasons), profile.questionnaire_version)

# 4. Data gateway governance
@dataclass(frozen=True, slots=True)
class DataEntitlement:
    provider_id: str
    allowed_instruments: frozenset[str]
    permitted_purposes: frozenset[str]
    valid_from: int
    valid_until: int

    def permits(self, *, provider_id: str, instrument: str, purpose: str, now_ts: int) -> bool:
        return (provider_id == self.provider_id and instrument in self.allowed_instruments
                and purpose in self.permitted_purposes and self.valid_from <= now_ts < self.valid_until)

def validate_observation_timing(*, event_ts: int, published_ts: int, observed_ts: int,
                                now_ts: int, max_age_seconds: int) -> None:
    values = (event_ts, published_ts, observed_ts, now_ts, max_age_seconds)
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in values) or max_age_seconds == 0:
        raise ValueError("timestamps and positive max age are required")
    if published_ts < event_ts or observed_ts < published_ts or now_ts < observed_ts:
        raise ValueError("invalid event/publication/observation ordering")
    if now_ts - published_ts > max_age_seconds:
        raise ValueError("observation is stale")

class SlidingWindowLimiter:
    """Process-local limiter; production multi-worker deployment needs a distributed store."""
    def __init__(self, *, max_requests: int, window_seconds: int):
        if max_requests <= 0 or window_seconds <= 0: raise ValueError("positive limits required")
        self.max_requests, self.window_seconds = max_requests, window_seconds
        self._events, self._lock = deque(), Lock()
    def allow(self, *, now_ts: int) -> bool:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be non-negative")
        with self._lock:
            while self._events and self._events[0] <= now_ts - self.window_seconds:
                self._events.popleft()
            if len(self._events) >= self.max_requests: return False
            self._events.append(now_ts)
            return True

class CircuitState:
    def __init__(self, *, failure_threshold: int, cooldown_seconds: int):
        if failure_threshold <= 0 or cooldown_seconds <= 0: raise ValueError("positive threshold/cooldown required")
        self.failure_threshold, self.cooldown_seconds = failure_threshold, cooldown_seconds
        self.failures, self.opened_at = 0, None
    @property
    def is_open(self): return self.opened_at is not None
    def permit(self, *, now_ts: int) -> bool:
        return self.opened_at is None or now_ts - self.opened_at >= self.cooldown_seconds
    def record_success(self): self.failures, self.opened_at = 0, None
    def record_failure(self, *, now_ts: int):
        self.failures += 1
        if self.failures >= self.failure_threshold and self.opened_at is None: self.opened_at = now_ts

# 5. Reproducible research summary
@dataclass(frozen=True, slots=True)
class ResearchInput:
    instrument: str
    observation_ids: tuple[str, ...]
    closes: tuple[float, ...]
    event_ts: int
    published_ts: int
    observed_ts: int
    fundamental_metrics: tuple[tuple[str, float], ...] = ()
    macro_release_ids: tuple[str, ...] = ()
    news_evidence_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.instrument.strip() or len(self.closes) < 2: raise ValueError("instrument and two closes required")
        if len(self.observation_ids) != len(self.closes) or len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("unique provenance id required for every close")
        if any(not x.strip() for x in self.observation_ids): raise ValueError("empty provenance id")
        if any(not math.isfinite(float(x)) or x <= 0 for x in self.closes): raise ValueError("closes must be finite and positive")
        if not (0 <= self.event_ts <= self.published_ts <= self.observed_ts): raise ValueError("invalid research timestamps")
        if any(not n.strip() or not math.isfinite(float(v)) for n, v in self.fundamental_metrics):
            raise ValueError("fundamental metrics must be named and finite")

@dataclass(frozen=True, slots=True)
class ResearchReport:
    instrument: str
    simple_return: float
    volatility_population: float
    observations: int
    fundamental_metrics: tuple[tuple[str, float], ...]
    macro_release_ids: tuple[str, ...]
    news_evidence_ids: tuple[str, ...]
    provenance_ids: tuple[str, ...]
    as_of_ts: int
    limitations: tuple[str, ...]

def build_research_report(data: ResearchInput) -> ResearchReport:
    returns = tuple(b / a - 1.0 for a, b in zip(data.closes, data.closes[1:]))
    mean = sum(returns) / len(returns)
    variance = sum((x - mean) ** 2 for x in returns) / len(returns)
    return ResearchReport(data.instrument, data.closes[-1] / data.closes[0] - 1.0,
        math.sqrt(variance), len(data.closes), data.fundamental_metrics,
        data.macro_release_ids, data.news_evidence_ids, data.observation_ids,
        data.observed_ts, ("historical_descriptive_statistics_not_a_forecast",
        "no_external_vendor_or_exchange_validation",
        "fundamental_macro_and_news_inputs_are_references_not_independently_verified"))

# 6. Portfolio constraints
@dataclass(frozen=True, slots=True)
class PortfolioConstraintResult:
    accepted: bool
    violations: tuple[str, ...]
    total_weight: float

def validate_portfolio_weights(weights, *, min_weight: float = 0.0, max_weight: float = 1.0,
                               max_asset_count: int = 100) -> PortfolioConstraintResult:
    if not weights or len(weights) > max_asset_count: raise ValueError("invalid asset count")
    if not (math.isfinite(min_weight) and math.isfinite(max_weight) and 0 <= min_weight <= max_weight <= 1):
        raise ValueError("invalid weight bounds")
    if any(not isinstance(k, str) or not k.strip() for k in weights): raise ValueError("invalid asset id")
    if any(isinstance(v, bool) or not math.isfinite(float(v)) or v < 0 for v in weights.values()):
        raise ValueError("weights must be finite and non-negative")
    total, violations = sum(weights.values()), []
    if not math.isclose(total, 1.0, rel_tol=1e-9, abs_tol=1e-9): violations.append("weights_must_sum_to_one")
    for asset, weight in weights.items():
        if weight < min_weight: violations.append(f"{asset}:below_minimum_weight")
        if weight > max_weight: violations.append(f"{asset}:above_maximum_weight")
    return PortfolioConstraintResult(not violations, tuple(violations), total)

# 7. Decision control and paper-only execution
class DecisionStatus(str, Enum):
    REJECTED_BY_RISK = "rejected_by_risk"
    PENDING_HUMAN_APPROVAL = "pending_human_approval"
    APPROVED = "approved"

@dataclass(frozen=True, slots=True)
class ControlledDecision:
    decision_id: str
    status: DecisionStatus
    reason: str
    risk_approved: bool
    human_approver: str = ""

def control_decision(*, decision_id: str, risk_approved: bool, risk_reason: str,
                     sensitive: bool, human_approver: str = "", ledger=None,
                     recorded_at: int = 0) -> ControlledDecision:
    if not decision_id.strip() or not risk_reason.strip(): raise ValueError("decision id and risk reason required")
    if not risk_approved: status, reason = DecisionStatus.REJECTED_BY_RISK, "risk_gate_rejection:" + risk_reason
    elif sensitive and not human_approver.strip(): status, reason = DecisionStatus.PENDING_HUMAN_APPROVAL, "human_approval_required"
    else: status, reason = DecisionStatus.APPROVED, "risk_approved_and_required_approvals_present"
    result = ControlledDecision(decision_id, status, reason, risk_approved, human_approver)
    if ledger is not None:
        ledger.append(decision_id, {"status": status.value, "reason": reason,
            "risk_approved": risk_approved, "human_approver": human_approver}, recorded_at=recorded_at)
    return result

class ExecutionMode(str, Enum):
    PAPER = "paper"
    LIVE = "live"

def validate_execution_mode(mode: ExecutionMode, *, live_enablement_approved: bool = False) -> None:
    if not isinstance(mode, ExecutionMode): raise TypeError("mode must be ExecutionMode")
    if mode == ExecutionMode.LIVE: raise PermissionError("live execution disabled pending independent validation")
    if live_enablement_approved: raise PermissionError("this build has no live execution enablement")

# 8. Transport-neutral web/mobile API contracts
T = TypeVar("T")
@dataclass(frozen=True, slots=True)
class ApiEnvelope(Generic[T]):
    request_id: str
    status: str
    data: T | None = None
    error_code: str | None = None
    def __post_init__(self):
        if not self.request_id.strip() or self.status not in ("ok", "error"):
            raise ValueError("request id and supported status required")
        if self.status == "ok" and self.error_code is not None: raise ValueError("success cannot contain error")
        if self.status == "error" and (self.data is not None or not self.error_code):
            raise ValueError("error requires code and no data")

@dataclass(frozen=True, slots=True)
class Pagination:
    limit: int
    offset: int
    def __post_init__(self):
        if isinstance(self.limit, bool) or not 1 <= self.limit <= 500: raise ValueError("limit must be 1..500")
        if isinstance(self.offset, bool) or self.offset < 0: raise ValueError("offset must be non-negative")
