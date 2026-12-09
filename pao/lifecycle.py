"""Pure state-machine decisions, independent of transport and persistence."""

from pao.models import Evaluation, State

TRANSITIONS = {
    State.CREATED: {State.QUEUED, State.CANCELLED},
    State.QUEUED: {State.EXECUTING, State.CANCELLED},
    State.EXECUTING: {State.EVALUATING, State.FAILED, State.CANCELLED},
    State.EVALUATING: {State.COMPLETED, State.FAILED, State.CANCELLED},
    State.COMPLETED: set(),
    State.FAILED: set(),
    State.CANCELLED: set(),
}


def validate_transition(current: State, target: State, evaluation: Evaluation | None) -> None:
    if target not in TRANSITIONS[current]:
        raise ValueError("Invalid task transition")
    if target == State.COMPLETED and (
        evaluation is None
        or not evaluation.passed
        or not evaluation.evidence
        or evaluation.unresolved
        or any(not item.strip() for item in evaluation.evidence)
    ):
        raise ValueError("Completion requires passing evaluation and nonempty evidence")
