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


@dataclass(frozen=True, slots=True)
class ModelRequest:
    task: str
    content: str
    classification: DataClassification = DataClassification.PUBLIC
    correlation_id: str = ""

    def __post_init__(self) -> None:
        if not self.task.strip() or not self.content.strip():
            raise ValueError("task and content are required")
        if not isinstance(self.classification, DataClassification):
            raise ValueError("classification must be a DataClassification")
        if not isinstance(self.correlation_id, str):
            raise ValueError("correlation_id must be a string")


@dataclass(frozen=True, slots=True)
class ModelResponse:
    provider_id: str
    model_id: str
    content: str
    received_ts: int

    def __post_init__(self) -> None:
        if not self.provider_id.strip() or not self.model_id.strip() or not self.content.strip():
            raise ValueError("provider_id, model_id and content are required")
        if isinstance(self.received_ts, bool) or not isinstance(self.received_ts, int) or self.received_ts < 0:
            raise ValueError("received_ts must be a non-negative integer")


class ModelAdapter(Protocol):
    provider_id: str

    def generate(self, request: ModelRequest) -> ModelResponse:
        """Call one configured model. Implementations own transport and secret handling."""
