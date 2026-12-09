"""Validated boundary contracts; model output never grants authority."""

from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class State(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    EXECUTING = "executing"
    EVALUATING = "evaluating"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TaskInput(Contract):
    objective: str = Field(min_length=1, max_length=2000)
    acceptance_criteria: tuple[str, ...] = Field(min_length=1)
    idempotency_key: str = Field(min_length=1, max_length=200)


class Task(Contract):
    id: UUID = Field(default_factory=uuid4)
    request: TaskInput
    state: State = State.CREATED
    version: int = 0
    evidence: tuple[str, ...] = ()


class Evaluation(Contract):
    passed: bool
    evidence: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


class InferenceRequest(Contract):
    instruction: str
    untrusted_content: str
    max_output_tokens: int = Field(default=512, ge=1, le=4096)


class InferenceResult(Contract):
    text: str
    provider: str
    model: str
    simulated: bool
    latency_ms: float = Field(ge=0)


class InferenceProvider(Protocol):
    """Implementations must have bounded timeout/concurrency and no silent cloud fallback."""

    def infer(self, request: InferenceRequest) -> InferenceResult: ...
