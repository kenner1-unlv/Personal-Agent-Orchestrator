"""Trusted transactional migrations and fail-closed task-schema compatibility checks."""

import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import pairwise

import psycopg
from psycopg.rows import tuple_row

from pao.lifecycle import TRANSITIONS
from pao.models import State, Task

SCHEMA_LOCK = 710093001
BASELINE_SQL = """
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


class SchemaError(ValueError):
    """Safe fixed diagnostic code, never a database payload."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self):
        return hashlib.sha256(self.sql.encode()).hexdigest()


MIGRATIONS = (Migration(1, "task_baseline", BASELINE_SQL),)


@dataclass(frozen=True)
class SchemaState:
    status: str
    version: int
    digest: str


@dataclass(frozen=True)
class MigrationPlan:
    before: SchemaState
    target: int


def connect(dsn: str, **kwargs):
    return psycopg.connect(
        dsn,
        connect_timeout=5,
        options=(
            "-c statement_timeout=60000 -c lock_timeout=10000 -c timezone=UTC -c search_path=public"
        ),
        **kwargs,
    )


def baseline_matches(c) -> bool:
    expected = {
        "pao_tasks": [
            ("id", "uuid", "NO", None),
            ("idempotency_key", "text", "NO", None),
            ("body", "jsonb", "NO", None),
        ],
        "pao_task_events": [
            ("task_id", "uuid", "NO", None),
            ("version", "integer", "NO", None),
            ("state", "text", "NO", None),
            ("recorded_at", "timestamp with time zone", "NO", "now()"),
        ],
    }
    constraints = {
        "pao_tasks": {("p", "PRIMARY KEY (id)"), ("u", "UNIQUE (idempotency_key)")},
        "pao_task_events": {
            ("p", "PRIMARY KEY (task_id, version)"),
            ("f", "FOREIGN KEY (task_id) REFERENCES pao_tasks(id)"),
        },
    }
    for table, columns in expected.items():
        actual = c.execute(
            "SELECT column_name,data_type,is_nullable,column_default FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        found = set(
            c.execute(
                "SELECT contype,pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid=to_regclass(%s)",
                ("public." + table,),
            ).fetchall()
        )
        if actual != columns or found != constraints[table]:
            return False
    return True


def verify_chat_shape(c):
    expected = {
        "migrations": [("version", "integer", "NO", None), ("checksum", "text", "NO", None)],
        "settings": [
            ("id", "integer", "NO", None),
            ("user_id", "bigint", "NO", None),
            ("chat_id", "bigint", "NO", None),
            ("paused", "boolean", "NO", "false"),
            ("next_offset", "bigint", "NO", "0"),
        ],
        "inbox": [
            ("update_id", "bigint", "NO", None),
            ("content", "text", "NO", None),
            ("kind", "text", "NO", None),
            ("state", "text", "NO", None),
            ("reply", "text", "YES", None),
            ("message_id", "bigint", "YES", None),
            ("model_attempts", "integer", "NO", "0"),
            ("send_attempts", "integer", "NO", "0"),
            ("next_attempt", "timestamp with time zone", "NO", "now()"),
            ("created_at", "timestamp with time zone", "NO", "now()"),
        ],
    }
    constraints = {
        "migrations": {("p", "PRIMARY KEY (version)")},
        "settings": {("p", "PRIMARY KEY (id)"), ("c", "CHECK ((id = 1))")},
        "inbox": {
            ("p", "PRIMARY KEY (update_id)"),
            (
                "c",
                (
                    "CHECK ((state = ANY (ARRAY["
                    "'queued'::text, 'processing'::text, 'ready'::text, 'sending'::text, "
                    "'sent'::text, 'uncertain'::text, 'cancelled'::text, 'failed'::text])))"
                ),
            ),
        },
    }
    with c.cursor(row_factory=tuple_row) as cur:
        for table, columns in expected.items():
            actual = cur.execute(
                "SELECT column_name,data_type,is_nullable,column_default FROM "
                "information_schema.columns WHERE table_schema='pao_chat' "
                "AND table_name=%s ORDER BY ordinal_position",
                (table,),
            ).fetchall()
            found = set(
                cur.execute(
                    "SELECT contype,pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid=to_regclass(%s)",
                    ("pao_chat." + table,),
                ).fetchall()
            )
            if actual != columns or found != constraints[table]:
                raise SchemaError("chat_schema_invalid")


def inspect_schema(c, migrations=MIGRATIONS) -> SchemaState:
    ledger = c.execute("SELECT to_regclass('public.pao_schema_migrations')").fetchone()[0]
    rows = (
        []
        if ledger is None
        else c.execute(
            "SELECT version,name,checksum FROM pao_schema_migrations ORDER BY version"
        ).fetchall()
    )
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    version = rows[-1][0] if rows else 0
    if ledger is not None:
        if version > len(migrations):
            return SchemaState("ahead", version, digest)
        wanted = [(m.version, m.name, m.checksum) for m in migrations[:version]]
        if not rows or [r[0] for r in rows] != list(range(1, version + 1)):
            return SchemaState("invalid", version, digest)
        if rows != wanted:
            return SchemaState("drifted", version, digest)
        return SchemaState("compatible" if baseline_matches(c) else "invalid", version, digest)
    tables = c.execute(
        "SELECT to_regclass('public.pao_tasks'), to_regclass('public.pao_task_events')"
    ).fetchone()
    status = (
        "uninitialized"
        if tables == (None, None)
        else ("legacy_untracked" if baseline_matches(c) else "invalid")
    )
    return SchemaState(status, 0, digest)


def validate_task_data(c):
    """Validate consequential values and ordered history, not just counts."""
    try:
        for task_id, key, body in c.execute(
            "SELECT id,idempotency_key,body FROM pao_tasks"
        ).fetchall():
            task = Task.model_validate(body)
            events = c.execute(
                "SELECT version,state FROM pao_task_events WHERE task_id=%s ORDER BY version",
                (task_id,),
            ).fetchall()
            if (
                task.id != task_id
                or task.request.idempotency_key != key
                or task.version < 0
                or [e[0] for e in events] != list(range(task.version + 1))
                or not events
                or events[0][1] != State.CREATED
                or events[-1][1] != task.state
                or (
                    task.state == State.COMPLETED
                    and (not task.evidence or any(not item.strip() for item in task.evidence))
                )
            ):
                raise SchemaError("task_history_invalid")
            for before, after in pairwise(events):
                if State(after[1]) not in TRANSITIONS[State(before[1])]:
                    raise SchemaError("task_history_invalid")
    except (ValueError, TypeError, KeyError):
        raise SchemaError("task_history_invalid") from None


def plan_migrations(dsn: str, migrations=MIGRATIONS) -> MigrationPlan:
    with connect(dsn) as c:
        return MigrationPlan(inspect_schema(c, migrations), len(migrations))


def apply_migrations(dsn: str, plan: MigrationPlan, *, adopt_legacy=False, migrations=MIGRATIONS):
    if [m.version for m in migrations] != list(range(1, len(migrations) + 1)) or plan.target != len(
        migrations
    ):
        raise SchemaError("invalid_plan")
    with connect(dsn) as c:
        c.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
        current = inspect_schema(c, migrations)
        if current != plan.before:
            raise SchemaError("stale_plan")
        if current.status not in {"compatible", "uninitialized", "legacy_untracked"}:
            raise SchemaError("schema_" + current.status)
        if current.status == "legacy_untracked":
            if not adopt_legacy:
                raise SchemaError("legacy_adoption_required")
            c.execute("LOCK TABLE pao_tasks,pao_task_events IN ACCESS EXCLUSIVE MODE")
            if not baseline_matches(c):
                raise SchemaError("baseline_mismatch")
            validate_task_data(c)
        c.execute(
            "CREATE TABLE IF NOT EXISTS pao_schema_migrations (version integer PRIMARY KEY, "
            "name text NOT NULL, checksum text NOT NULL, applied_at timestamptz NOT NULL "
            "DEFAULT now())"
        )
        start = current.version
        for migration in migrations[start:]:
            if current.status != "legacy_untracked" or migration.version != 1:
                c.execute(migration.sql)
            c.execute(
                "INSERT INTO pao_schema_migrations(version,name,checksum) VALUES (%s,%s,%s)",
                (migration.version, migration.name, migration.checksum),
            )
        result = inspect_schema(c, migrations)
        if result.status != "compatible":
            raise SchemaError("migration_validation_failed")
        validate_task_data(c)
        return result


@contextmanager
def verified_connection(dsn: str):
    with connect(dsn) as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (SCHEMA_LOCK,))
        state = inspect_schema(c)
        if state.status != "compatible":
            raise SchemaError("schema_" + state.status)
        yield c
