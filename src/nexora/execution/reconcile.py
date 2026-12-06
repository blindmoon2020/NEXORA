"""Fail-closed reconciliation of expected and observed paper positions/cash."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping


@dataclass(frozen=True, slots=True)
class Reconciliation:
    breaks: tuple[str, ...]

    @property
    def clean(self) -> bool:
        return not self.breaks

    def require_clean(self) -> None:
        if self.breaks:
            raise RuntimeError("reconciliation failed: " + "; ".join(self.breaks))


def reconcile(expected: Mapping[str, float], actual: Mapping[str, float], *,
              cash_expected: float, cash_actual: float, tolerance: float = 1e-8) -> Reconciliation:
    values = [*expected.values(), *actual.values(), cash_expected, cash_actual, tolerance]
    if not all(math.isfinite(float(x)) for x in values) or tolerance < 0:
        raise ValueError("reconciliation inputs must be finite and tolerance non-negative")
    breaks: list[str] = []
    for symbol in sorted(set(expected) | set(actual)):
        want, have = float(expected.get(symbol, 0.0)), float(actual.get(symbol, 0.0))
        if abs(want - have) > tolerance:
            breaks.append(f"position mismatch {symbol}: expected={want}, actual={have}")
    if abs(cash_expected - cash_actual) > tolerance:
        breaks.append(f"cash mismatch: expected={cash_expected}, actual={cash_actual}")
    return Reconciliation(tuple(breaks))
