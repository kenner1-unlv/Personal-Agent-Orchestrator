"""PostgreSQL task snapshots and audit events in one transaction."""

from uuid import UUID

import psycopg

from pao.lifecycle import validate_transition
from pao.models import Evaluation, State, Task, TaskInput

SCHEMA = """
CREATE TABLE IF NOT EXISTS pao_tasks (
    id uuid PRIMARY KEY,
    idempotency_key text UNIQUE NOT NULL,
    body jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS pao_task_events (
    task_id uuid REFERENCES pao_tasks(id) NOT NULL,
    version integer NOT NULL,
    state text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_id, version)
);
"""


class ConflictError(Exception):
    """The caller must reload state, not blindly retry an external action."""


class TaskStore:
    def __init__(self, dsn: str):
        self._dsn = dsn

    def initialize(self) -> None:
        """Development bootstrap only; production requires versioned migrations."""
        with psycopg.connect(self._dsn) as connection:
            connection.execute(SCHEMA)

    def create(self, request: TaskInput) -> Task:
        task = Task(request=request)
        with psycopg.connect(self._dsn) as connection:
            inserted = connection.execute(
                "INSERT INTO pao_tasks (id, idempotency_key, body) VALUES (%s, %s, %s::jsonb)"
                " ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
                (task.id, request.idempotency_key, task.model_dump_json()),
            ).fetchone()
            if not inserted:
                row = connection.execute(
                    "SELECT body FROM pao_tasks WHERE idempotency_key = %s",
                    (request.idempotency_key,),
                ).fetchone()
                existing = Task.model_validate(row[0])
                if existing.request != request:
                    raise ConflictError("Idempotency key belongs to different input")
                return existing
            connection.execute(
                "INSERT INTO pao_task_events (task_id, version, state) VALUES (%s, %s, %s)",
                (task.id, 0, task.state.value),
            )
        return task

    def get(self, task_id: UUID) -> Task:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT body FROM pao_tasks WHERE id = %s", (task_id,)
            ).fetchone()
        if row is None:
            raise KeyError(task_id)
        return Task.model_validate(row[0])

    def transition(
        self,
        task_id: UUID,
        expected_version: int,
        target: State,
        evaluation: Evaluation | None = None,
    ) -> Task:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT body FROM pao_tasks WHERE id = %s FOR UPDATE", (task_id,)
            ).fetchone()
            if row is None:
                raise KeyError(task_id)
            current = Task.model_validate(row[0])
            if current.version != expected_version:
                raise ConflictError("Stale task version")
            validate_transition(current.state, target, evaluation)
            updated = Task(
                id=current.id,
                request=current.request,
                state=target,
                version=current.version + 1,
                evidence=evaluation.evidence if target == State.COMPLETED else current.evidence,
            )
            connection.execute(
                "UPDATE pao_tasks SET body = %s::jsonb WHERE id = %s",
                (updated.model_dump_json(), task_id),
            )
            connection.execute(
                "INSERT INTO pao_task_events (task_id, version, state) VALUES (%s, %s, %s)",
                (task_id, updated.version, target.value),
            )
        return updated

    def history(self, task_id: UUID) -> tuple[tuple[int, str], ...]:
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "SELECT version, state FROM pao_task_events WHERE task_id = %s ORDER BY version",
                (task_id,),
            ).fetchall()
        return tuple(rows)
