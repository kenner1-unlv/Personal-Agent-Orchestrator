"""Explicit synthetic PostgreSQL task demonstration; no email or inference integration."""

import os

import psycopg

from pao.models import Evaluation, State, TaskInput
from pao.permissions import ReviewResult, execute
from pao.store import ConflictError, TaskStore


def run(store: TaskStore, key: str = "synthetic-review-v1") -> str:
    store.initialize()
    task = store.create(
        TaskInput(
            objective="Review synthetic resolved correspondence",
            acceptance_criteria=("Synthetic review classified", "External actions not performed"),
            idempotency_key=key,
        )
    )
    if task.state == State.COMPLETED:
        return "Synthetic review already completed; no work repeated."
    if task.state != State.CREATED:
        return "Synthetic review interrupted; manual reconciliation required. No action replayed."
    task = store.transition(task.id, task.version, State.QUEUED)
    task = store.transition(task.id, task.version, State.EXECUTING)
    result = execute(
        "mock.review_correspondence",
        {"thread_id": "synthetic-thread-001"},
        lambda request: ReviewResult(thread_id=request.thread_id, classification="resolved"),
    )
    task = store.transition(task.id, task.version, State.EVALUATING)
    evaluation = Evaluation(
        passed=result.simulated and result.classification == "resolved",
        evidence=("synthetic-thread-001:resolved", "dispatcher:mock-only"),
    )
    store.transition(task.id, task.version, State.COMPLETED, evaluation)
    return "Synthetic review complete: discussion resolved; no external actions performed."


if __name__ == "__main__":
    dsn = os.environ.get("PAO_TEST_DATABASE_URL")
    if not dsn:
        raise SystemExit("Configure a disposable PAO_TEST_DATABASE_URL first.")
    try:
        print(run(TaskStore(dsn)))
    except (psycopg.Error, ValueError, ConflictError, KeyError):
        # Raw provider/database exceptions may contain credentials or private payloads.
        raise SystemExit("Synthetic review failed; no completion claimed.") from None
