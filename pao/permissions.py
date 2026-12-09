"""Fail-closed synthetic tool dispatcher. No external actions are implemented."""

from collections.abc import Callable
from enum import StrEnum

from pao.models import Contract


class Decision(StrEnum):
    ALLOWED = "allowed"
    PROHIBITED = "prohibited"
    REQUIRES_APPROVAL = "requires_approval"


class ReviewInput(Contract):
    thread_id: str


class ReviewResult(Contract):
    thread_id: str
    classification: str
    simulated: bool = True


def decision(tool: str) -> Decision:
    # This policy is trusted application code, never supplied by a model or tool response.
    if tool == "mock.review_correspondence":
        return Decision.ALLOWED
    if tool == "outlook.send_external_email":
        return Decision.REQUIRES_APPROVAL
    return Decision.PROHIBITED


def execute(
    tool: str, arguments: dict, handler: Callable[[ReviewInput], ReviewResult]
) -> ReviewResult:
    if decision(tool) != Decision.ALLOWED:
        raise PermissionError("Action is not authorized")
    request = ReviewInput.model_validate(arguments)
    result = handler(request)
    return ReviewResult.model_validate(result)
