"""Vendor-neutral contracts for specialist AI model integrations."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol


class DataClassification(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3


def _required_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a non-empty normalized string")


@dataclass(frozen=True, slots=True)
class ModelRequest:
    task: str
    content: str
    classification: DataClassification = DataClassification.PUBLIC
    correlation_id: str = ""

    def __post_init__(self) -> None:
        _required_text("task", self.task)
        _required_text("content", self.content)
        if not isinstance(self.classification, DataClassification):
            raise ValueError("classification must be a DataClassification")
        if not isinstance(self.correlation_id, str):
            raise ValueError("correlation_id must be a string")
        if self.correlation_id and (
            self.correlation_id != self.correlation_id.strip()
            or len(self.correlation_id) > 256
        ):
            raise ValueError("correlation_id must be normalized and at most 256 characters")


@dataclass(frozen=True, slots=True)
class ModelResponse:
    provider_id: str
    model_id: str
    content: str
    received_ts: int

    def __post_init__(self) -> None:
        _required_text("provider_id", self.provider_id)
        _required_text("model_id", self.model_id)
        _required_text("content", self.content)
        if isinstance(self.received_ts, bool) or not isinstance(self.received_ts, int) or self.received_ts < 0:
            raise ValueError("received_ts must be a non-negative integer")


class ModelAdapter(Protocol):
    provider_id: str

    def generate(self, request: ModelRequest) -> ModelResponse:
        """Call one configured model. Implementations own transport and secret handling."""
