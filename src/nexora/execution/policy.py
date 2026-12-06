"""Execution-mode guard: paper is the only supported mode."""
from __future__ import annotations
from enum import Enum


class ExecutionMode(str, Enum):
    PAPER = "paper"
    LIVE = "live"


def validate_execution_mode(mode: ExecutionMode, *, live_enablement_approved: bool = False) -> None:
    if not isinstance(mode, ExecutionMode):
        raise TypeError("mode must be an ExecutionMode")
    if mode == ExecutionMode.LIVE:
        raise PermissionError("live execution is disabled pending independent validation")
    if live_enablement_approved:
        raise PermissionError("this build has no live execution enablement")
