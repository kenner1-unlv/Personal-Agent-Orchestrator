"""Synthetic tests only. Never point PAO_TEST_DATABASE_URL at production."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from pao.models import Evaluation, State, TaskInput
from pao.store import ConflictError, TaskStore

pytestmark = pytest.mark.integration


@pytest.fixture
def store():
    dsn = os.environ.get("PAO_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("PAO_TEST_DATABASE_URL not configured; PostgreSQL not verified")
    instance = TaskStore(dsn)
    instance.initialize()
    yield instance
    # Unique keys prevent cross-test collisions; disposable database owns cleanup.


def request():
    return TaskInput(
        objective="Review synthetic correspondence",
        acceptance_criteria=("Review complete",),
        idempotency_key="test-" + str(uuid4()),
    )


def test_persistence_idempotency_and_atomic_history(store):
    original = request()
    task = store.create(original)
    assert store.create(original) == task
    restarted = TaskStore(store._dsn)
    assert restarted.get(task.id) == task
    for state in [State.QUEUED, State.EXECUTING, State.EVALUATING]:
        task = restarted.transition(task.id, task.version, state)
    before = restarted.history(task.id)
    with pytest.raises(ValueError):
        restarted.transition(task.id, task.version, State.COMPLETED)
    assert restarted.get(task.id) == task
    assert restarted.history(task.id) == before
    task = restarted.transition(
        task.id,
        task.version,
        State.COMPLETED,
        Evaluation(passed=True, evidence=("synthetic-result:001",)),
    )
    assert TaskStore(store._dsn).get(task.id) == task
    assert [row[1] for row in restarted.history(task.id)] == [
        "created",
        "queued",
        "executing",
        "evaluating",
        "completed",
    ]


def test_changed_idempotent_input_rejected(store):
    initial = request()
    store.create(initial)
    with pytest.raises(ConflictError):
        store.create(
            TaskInput(
                objective="Different objective",
                acceptance_criteria=initial.acceptance_criteria,
                idempotency_key=initial.idempotency_key,
            )
        )


def test_concurrent_transition_has_one_winner(store):
    task = store.create(request())

    def attempt(_):
        try:
            store.transition(task.id, task.version, State.QUEUED)
            return "won"
        except ConflictError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == ["stale", "won"]
    assert len(store.history(task.id)) == 2


def test_concurrent_create_has_one_record(store):
    initial = request()
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = list(pool.map(lambda _: store.create(initial), range(2)))
    assert tasks[0].id == tasks[1].id
    assert len(store.history(tasks[0].id)) == 1


def test_synthetic_vertical_slice_is_restart_idempotent(store):
    from pao.demo import run

    key = "test-" + str(uuid4())
    assert "discussion resolved" in run(store, key)
    assert "no work repeated" in run(TaskStore(store._dsn), key)
