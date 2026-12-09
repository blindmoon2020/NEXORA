"""Independent, timestamped evidence assembly for pre-trade risk state.

This module validates separately sourced account, positions and fill snapshots.
It does not fetch vendor/broker data; adapters must supply authoritative evidence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import re

from .models import RiskState


_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be a normalized non-empty string")


def _timestamp(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _finite(name: str, value: float, *, positive: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    try:
        valid = math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        valid = False
    if not valid or (positive and value <= 0):
        qualifier = "finite and positive" if positive else "finite"
        raise ValueError(f"{name} must be {qualifier}")


@dataclass(frozen=True, slots=True)
class RiskStateEvidence:
    """One coherent cut of independent account, positions and fills sources."""

    account_id: str
    account_currency: str
    account_equity: float
    positions_equity: float
    day_start_equity: float
    peak_equity: float
    realized_pnl_today: float
    fills_realized_pnl_today: float
    unrealized_pnl: float
    daily_trades: int
    fills_trade_count: int
    open_positions: int
    positions_open_count: int
    account_source_id: str
    positions_source_id: str
    fills_source_id: str
    account_as_of_ts: int
    positions_as_of_ts: int
    fills_as_of_ts: int

    def __post_init__(self) -> None:
        _text("account_id", self.account_id)
        if not isinstance(self.account_currency, str) or not _CURRENCY.fullmatch(self.account_currency):
            raise ValueError("account_currency must be a three-letter uppercase code")
        for name in (
            "account_equity", "positions_equity", "day_start_equity", "peak_equity",
        ):
            _finite(name, getattr(self, name), positive=True)
        for name in ("realized_pnl_today", "fills_realized_pnl_today", "unrealized_pnl"):
            _finite(name, getattr(self, name))
        for name in ("daily_trades", "fills_trade_count", "open_positions", "positions_open_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        for name in ("account_source_id", "positions_source_id", "fills_source_id"):
            _text(name, getattr(self, name))
        for name in ("account_as_of_ts", "positions_as_of_ts", "fills_as_of_ts"):
            _timestamp(name, getattr(self, name))


@dataclass(frozen=True, slots=True)
class ValidatedRiskSnapshot:
    account_id: str
    account_currency: str
    equity: float
    risk_state: RiskState
    source_digest_sha256: str
    source_ids: tuple[str, str, str]
    source_as_of_timestamps: tuple[int, int, int]


def assemble_risk_state(
    evidence: RiskStateEvidence,
    *,
    now_ts: int,
    max_source_age_seconds: int = 30,
    reconciliation_tolerance: float = 0.01,
) -> ValidatedRiskSnapshot:
    """Validate freshness and independent reconciliation before creating RiskState."""
    if not isinstance(evidence, RiskStateEvidence):
        raise TypeError("evidence must be a validated RiskStateEvidence")
    _timestamp("now_ts", now_ts)
    if (isinstance(max_source_age_seconds, bool)
            or not isinstance(max_source_age_seconds, int)
            or max_source_age_seconds < 1):
        raise ValueError("max_source_age_seconds must be a positive integer")
    _finite("reconciliation_tolerance", reconciliation_tolerance)
    if reconciliation_tolerance < 0:
        raise ValueError("reconciliation_tolerance must be non-negative")

    source_times = (
        evidence.account_as_of_ts,
        evidence.positions_as_of_ts,
        evidence.fills_as_of_ts,
    )
    for source_name, source_ts in zip(("account", "positions", "fills"), source_times):
        if source_ts > now_ts:
            raise ValueError(f"{source_name} source timestamp is future-dated")
        if now_ts - source_ts > max_source_age_seconds:
            raise ValueError(f"{source_name} source snapshot is stale")

    if abs(evidence.account_equity - evidence.positions_equity) > reconciliation_tolerance:
        raise ValueError("account equity does not reconcile to independently valued positions")
    if abs(evidence.realized_pnl_today - evidence.fills_realized_pnl_today) > reconciliation_tolerance:
        raise ValueError("realized P&L does not reconcile to the independent fills ledger")
    if evidence.daily_trades != evidence.fills_trade_count:
        raise ValueError("daily trade count does not reconcile to the fills ledger")
    if evidence.open_positions != evidence.positions_open_count:
        raise ValueError("open position count does not reconcile to the positions source")

    canonical = json.dumps(asdict(evidence), sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    risk_state = RiskState(
        day_start_equity=evidence.day_start_equity,
        peak_equity=evidence.peak_equity,
        realized_pnl_today=evidence.realized_pnl_today,
        unrealized_pnl=evidence.unrealized_pnl,
        daily_trades=evidence.daily_trades,
        open_positions=evidence.open_positions,
        as_of_ts=min(source_times),
    )
    return ValidatedRiskSnapshot(
        account_id=evidence.account_id,
        account_currency=evidence.account_currency,
        equity=evidence.account_equity,
        risk_state=risk_state,
        source_digest_sha256=digest,
        source_ids=(
            evidence.account_source_id,
            evidence.positions_source_id,
            evidence.fills_source_id,
        ),
        source_as_of_timestamps=source_times,
    )
