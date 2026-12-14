"""Explicit, safe-output recovery operations. Never restores over a live database."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.chat_config import private_text
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.models import Evaluation, State, Task, TaskInput
from pao.recovery import Recovery
from pao.schema import apply_migrations, connect, inspect_schema, plan_migrations
from pao.store import TaskStore


def verify_restart(dsn):
    with connect(dsn) as c:
        body = c.execute(
            "SELECT body FROM pao_tasks WHERE body->>'state'='completed' LIMIT 1"
        ).fetchone()
    if body is None:
        raise ValueError("completed_fixture_required")
    original = Task.model_validate(body[0])
    store = TaskStore(dsn)
    history = store.history(original.id)
    if store.create(original.request) != original or store.history(original.id) != history:
        raise ValueError("restart_idempotency_failed")


def drill(admin_dsn: str, recovery: Recovery):
    """Seed only a newly created synthetic source; no runtime chat/owner/token is accessed."""
    name = "pao_drill_" + uuid4().hex
    with connect(admin_dsn, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(admin_dsn, dbname=name)
    target = None
    try:
        store = TaskStore(dsn)
        store.initialize()
        request = TaskInput(
            objective="Synthetic recovery drill",
            idempotency_key="drill",
            acceptance_criteria=("Exact recovery",),
        )
        task = store.create(request)
        for state in (State.QUEUED, State.EXECUTING, State.EVALUATING):
            task = store.transition(task.id, task.version, state)
        store.transition(
            task.id,
            task.version,
            State.COMPLETED,
            Evaluation(passed=True, evidence=("synthetic-proof",)),
        )
        chat = ChatStore(dsn, Owner(101, 202))
        chat.install()
        chat.receive(
            {
                "update_id": 1,
                "message": {
                    "text": "Synthetic context",
                    "from": {"id": 101, "is_bot": False},
                    "chat": {"id": 202, "type": "private"},
                },
            }
        )
        job = chat.claim()
        chat.finish(1, "Synthetic answer", attempt=job["model_attempts"])
        chat.outgoing()
        chat.delivered(1, 42)
        folder = recovery.backup(dsn)
        target = recovery.provision_target(admin_dsn)
        result = recovery.restore_disposable(folder, target)
        secret = folder / "restart-connection"
        fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(target.connection.get_secret_value())
            child = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pao.recovery_cli",
                    "--action",
                    "verify",
                    "--database-file",
                    str(secret),
                    "--backup-root",
                    str(recovery.root),
                ],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if child.returncode:
                raise ValueError("restart_validation_failed")
        finally:
            secret.unlink(missing_ok=True)
        result["new_process_idempotency"] = True
        return result
    finally:
        if target is not None:
            recovery.drop_target(admin_dsn, target)
        with connect(admin_dsn, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def main():
    parser = argparse.ArgumentParser(
        description="Operator recovery; private credentials read from file"
    )
    parser.add_argument("--database-file", type=Path, required=True)
    parser.add_argument("--backup-root", type=Path, required=True)
    parser.add_argument(
        "--action", choices=["inspect", "migrate", "backup", "drill", "verify"], required=True
    )
    parser.add_argument("--adopt-legacy", action="store_true")
    args = parser.parse_args()
    try:
        dsn = private_text(args.database_file)
        recovery = Recovery(args.backup_root)
        if args.action == "inspect":
            with connect(dsn) as c:
                state = inspect_schema(c)
                result = {"status": state.status, "version": state.version}
        elif args.action == "migrate":
            state = apply_migrations(dsn, plan_migrations(dsn), adopt_legacy=args.adopt_legacy)
            result = {"status": state.status, "version": state.version}
        elif args.action == "backup":
            folder = recovery.backup(dsn)
            result = {"status": "candidate", "backup_id": folder.name, "scope": "database_only"}
        elif args.action == "drill":
            result = drill(dsn, recovery)
        else:
            verify_restart(dsn)
            result = {"status": "verified"}
        print(json.dumps(result), flush=True)
    except (OSError, ValueError, TypeError, KeyError, psycopg.Error, subprocess.TimeoutExpired):
        raise SystemExit("recovery_operation_failed; private diagnostics withheld") from None


if __name__ == "__main__":
    main()
