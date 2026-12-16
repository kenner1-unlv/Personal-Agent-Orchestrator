"""Synthetic migrations and real pg_dump/pg_restore drills; never use operational databases."""

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.deploy_admin import grant_chat, provision
from pao.models import Evaluation, State, Task, TaskInput
from pao.recovery import Recovery, RecoveryError, tables
from pao.schema import (
    BASELINE_SQL,
    MIGRATIONS,
    SCHEMA_LOCK,
    Migration,
    SchemaError,
    apply_migrations,
    connect,
    inspect_schema,
    plan_migrations,
)
from pao.store import TaskStore

pytestmark = pytest.mark.integration


@pytest.fixture
def database():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_recovery_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(admin, dbname=name)
    yield dsn, admin
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def request():
    return TaskInput(
        objective="Synthetic recovery",
        acceptance_criteria=("Verify exact state",),
        idempotency_key="recovery-" + uuid4().hex,
    )


def test_fresh_noop_and_stale_plan(database):
    dsn, _ = database
    plan = plan_migrations(dsn)
    assert plan.before.status == "uninitialized"
    assert apply_migrations(dsn, plan).version == 1
    with pytest.raises(SchemaError, match="stale_plan"):
        apply_migrations(dsn, plan)
    assert apply_migrations(dsn, plan_migrations(dsn)).version == 1


def legacy(dsn):
    task = Task(request=request())
    with connect(dsn) as c:
        c.execute(BASELINE_SQL)
        c.execute(
            "INSERT INTO pao_tasks VALUES (%s,%s,%s::jsonb)",
            (task.id, task.request.idempotency_key, task.model_dump_json()),
        )
        c.execute(
            "INSERT INTO pao_task_events(task_id,version,state) VALUES (%s,0,'created')", (task.id,)
        )
    return task


def test_legacy_explicit_adoption_preserves_exact_state(database):
    dsn, _ = database
    original = legacy(dsn)
    with pytest.raises(SchemaError, match="legacy_adoption_required"):
        apply_migrations(dsn, plan_migrations(dsn))
    with pytest.raises(SchemaError):
        TaskStore(dsn).create(request())
    apply_migrations(dsn, plan_migrations(dsn), adopt_legacy=True)
    assert TaskStore(dsn).get(original.id) == original


@pytest.mark.parametrize("bad", ["history", "constraint"])
def test_invalid_legacy_does_not_record_adoption(database, bad):
    dsn, _ = database
    original = legacy(dsn)
    with connect(dsn) as c:
        if bad == "history":
            c.execute("UPDATE pao_task_events SET version=3 WHERE task_id=%s", (original.id,))
        else:
            c.execute("ALTER TABLE pao_tasks DROP CONSTRAINT pao_tasks_idempotency_key_key")
    with pytest.raises(SchemaError):
        apply_migrations(dsn, plan_migrations(dsn), adopt_legacy=True)
    with connect(dsn) as c:
        assert c.execute("SELECT to_regclass('pao_schema_migrations')").fetchone()[0] is None


def test_checksums_schema_ahead_and_write_gate(database):
    dsn, _ = database
    TaskStore(dsn).initialize()
    with connect(dsn) as c:
        c.execute("UPDATE pao_schema_migrations SET checksum='modified'")
    with pytest.raises(SchemaError, match="drifted"):
        TaskStore(dsn).create(request())
    with connect(dsn) as c:
        c.execute("UPDATE pao_schema_migrations SET checksum=%s", (MIGRATIONS[0].checksum,))
        c.execute(
            "INSERT INTO pao_schema_migrations(version,name,checksum) VALUES (2,'future','future')"
        )
    with pytest.raises(SchemaError, match="ahead"):
        TaskStore(dsn).create(request())


def test_upgrade_failure_rolls_back_sql_and_ledger(database):
    dsn, _ = database
    TaskStore(dsn).initialize()
    broken = (
        *MIGRATIONS,
        Migration(2, "broken", "CREATE TABLE should_rollback(id int); SELECT missing;"),
    )
    with pytest.raises(psycopg.Error):
        apply_migrations(dsn, plan_migrations(dsn, broken), migrations=broken)
    with connect(dsn) as c:
        assert inspect_schema(c).version == 1
        assert c.execute("SELECT to_regclass('should_rollback')").fetchone()[0] is None
    upgraded = (
        *MIGRATIONS,
        Migration(2, "test_upgrade", "CREATE INDEX test_upgrade ON pao_tasks(id)"),
    )
    assert apply_migrations(dsn, plan_migrations(dsn, upgraded), migrations=upgraded).version == 2


def test_concurrent_migration_has_one_winner(database):
    dsn, _ = database
    plan = plan_migrations(dsn)

    def attempt(_):
        try:
            apply_migrations(dsn, plan)
            return "applied"
        except SchemaError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == ["applied", "stale"]


def test_migration_lock_wait_is_bounded(database, monkeypatch):
    from pao import schema

    dsn, _ = database
    plan = plan_migrations(dsn)
    original = schema.connect

    def short_wait(value, **kwargs):
        c = original(value, **kwargs)
        c.execute("SET lock_timeout=50")
        c.commit()
        return c

    monkeypatch.setattr(schema, "connect", short_wait)
    with original(dsn) as blocker:
        blocker.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
        with pytest.raises(psycopg.errors.LockNotAvailable):
            apply_migrations(dsn, plan)


def test_migration_cancellation_rolls_back_sql_and_ledger(database, monkeypatch):
    from pao import schema

    dsn, _ = database
    TaskStore(dsn).initialize()
    pending = (
        *MIGRATIONS,
        Migration(2, "cancelled", "CREATE TABLE cancelled_change(id int); SELECT pg_sleep(20)"),
    )
    plan = plan_migrations(dsn, pending)
    original = schema.connect
    active = []

    def capture(value, **kwargs):
        c = original(value, **kwargs)
        active.append(c)
        return c

    monkeypatch.setattr(schema, "connect", capture)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(apply_migrations, dsn, plan, migrations=pending)
        for _ in range(100):
            with original(dsn) as observer:
                running = observer.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE datname=current_database() "
                    "AND state='active' AND query LIKE '%%SELECT pg_sleep(20)%%' "
                    "AND pid<>pg_backend_pid()"
                ).fetchone()
            if running and active:
                active[0].cancel()
                break
            time.sleep(0.02)
        with pytest.raises(psycopg.errors.QueryCanceled):
            future.result(timeout=5)
    with original(dsn) as c:
        assert inspect_schema(c).version == 1
        assert c.execute("SELECT to_regclass('cancelled_change')").fetchone()[0] is None


@pytest.fixture
def recovery(tmp_path):
    if os.environ.get("PAO_REQUIRE_RECOVERY") != "1":
        pytest.skip("Dedicated PostgreSQL-17 recovery job required; set PAO_REQUIRE_RECOVERY=1")
    if not shutil.which("pg_dump") or not shutil.which("pg_restore"):
        if os.environ.get("PAO_REQUIRE_RECOVERY") == "1":
            pytest.fail("PostgreSQL client tools are required for the recovery gate")
        pytest.skip(
            "Real restore tests require pg_dump/pg_restore; dedicated container CI enforces them"
        )
    return Recovery(tmp_path / "private-backups")


def populated(dsn):
    store = TaskStore(dsn)
    store.initialize()
    task = store.create(request())
    for state in (State.QUEUED, State.EXECUTING, State.EVALUATING):
        task = store.transition(task.id, task.version, state)
    task = store.transition(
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
    chat.finish(1, "Synthetic response", attempt=job["model_attempts"])
    chat.outgoing()
    chat.delivered(1, 88)
    return task


def test_real_backup_restore_exact_history_and_new_process_idempotency(
    database, recovery, tmp_path
):
    dsn, admin = database
    task = populated(dsn)
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = TaskStore(target.connection.get_secret_value())
        assert restored.get(task.id) == task
        assert restored.create(task.request) == task
        assert len(restored.history(task.id)) == 5
        private = tmp_path / "child-connection"
        private.write_text(target.connection.get_secret_value())
        private.chmod(0o600)
        code = (
            "import sys;from pathlib import Path;from uuid import UUID;from pao.store import TaskStore;"
            "s=TaskStore(Path(sys.argv[1]).read_text());t=s.get(UUID(sys.argv[2]));"
            "assert s.create(t.request)==t;assert len(s.history(t.id))==5;print('verified')"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(private), str(task.id)],
            capture_output=True,
            timeout=20,
            check=True,
        )
        assert result.stdout.strip() == b"verified"
        assert ChatStore(target.connection.get_secret_value(), Owner(101, 202)).offset() == 2
    finally:
        recovery.drop_target(admin, target)


def test_export_job_receipt_real_database_backup_restore(database, recovery, tmp_path):
    from datetime import UTC, datetime, timedelta

    from pao.export_gate import ExportBinding, ExportPolicy
    from pao.export_store import ExportStore
    from pao.export_worker import make_manifest

    dsn, admin = database
    populated(dsn)
    archive = tmp_path / "synthetic-archive"
    archive.mkdir(mode=0o700)
    store = ExportStore(dsn, archive)
    store.initialize()
    policy = ExportPolicy(
        binding=ExportBinding(
            worker_id="synthetic",
            profile_id="synthetic",
            scope_id="synthetic",
            exporter_sha256="a" * 64,
            configuration_sha256="b" * 64,
        ),
        version=1,
        enabled=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        max_files=10,
        max_bytes=1024,
    )
    job = store.enqueue(policy, "synthetic-backup")
    store.claim(policy)
    payloads = {"original.msg": b"synthetic archived original"}
    receipt = store.accept(make_manifest(job, payloads), payloads, policy)
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = ExportStore(target.connection.get_secret_value(), archive)
        assert restored.receipt(job.job_id, "synthetic") == receipt
        # Filesystem archive is intentionally separate: DB restore does not recreate originals.
        assert (archive / str(job.batch_id) / "files/original.msg").read_bytes() == payloads[
            "original.msg"
        ]
    finally:
        recovery.drop_target(admin, target)


def test_knowledge_revisions_and_citations_survive_database_restore(database, recovery):
    from pao.knowledge import KnowledgeStore
    from tests.test_knowledge import sources

    dsn, admin = database
    populated(dsn)
    knowledge = KnowledgeStore(dsn)
    knowledge.initialize()
    inventory = "a" * 64
    knowledge.index_message(
        inventory,
        "b" * 64,
        "c" * 64,
        {"subject": "Synthetic lunar valve"},
        "Synthetic lunar valve fixture",
        sources(),
    )
    knowledge.complete_inventory(inventory, ["b" * 64])
    before = knowledge.search("lunar", inventory)
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = KnowledgeStore(target.connection.get_secret_value())
        assert restored.search("lunar", inventory) == before
        assert restored.stats(inventory) == knowledge.stats(inventory)
    finally:
        recovery.drop_target(admin, target)


@pytest.mark.parametrize(
    "bad", ["corrupt", "manifest", "nonempty", "fake_target", "path", "symlink"]
)
def test_restore_rejects_unsafe_inputs_without_changing_target(database, recovery, bad):
    dsn, admin = database
    populated(dsn)
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        if bad == "corrupt":
            with (folder / "database.dump").open("ab") as handle:
                handle.write(b"corrupted")
        elif bad == "manifest":
            path = folder / "manifest.json"
            value = json.loads(path.read_text())
            value["dump_file"] = "../../outside"
            path.write_text(json.dumps(value))
        elif bad == "nonempty":
            with connect(target.connection.get_secret_value()) as c:
                c.execute("CREATE TABLE must_preserve(value int)")
        elif bad == "fake_target":
            target = replace(target, nonce=uuid4())
        elif bad == "symlink":
            (folder / "database.dump").rename(folder / "original.dump")
            (folder / "database.dump").symlink_to(folder / "original.dump")
        else:
            folder = recovery.root / ".." / "outside"
        with pytest.raises((RecoveryError, ValueError, OSError)):
            recovery.restore_disposable(folder, target)
        with connect(target.connection.get_secret_value()) as c:
            assert "public.pao_tasks" not in tables(c)
    finally:
        if bad == "fake_target":
            with connect(target.connection.get_secret_value()) as c:
                nonce = c.execute("SELECT nonce FROM pao_restore_guard").fetchone()[0]
            target = replace(target, nonce=nonce)
        recovery.drop_target(admin, target)


def test_restore_detects_wrong_values_even_when_row_counts_match(database, recovery):
    dsn, admin = database
    task = populated(dsn)
    folder = recovery.backup(dsn)
    path = folder / "manifest.json"
    value = json.loads(path.read_text())
    value["fingerprints"]["public.pao_tasks"] = "0" * 64
    path.write_text(json.dumps(value))
    target = recovery.provision_target(admin)
    try:
        with pytest.raises(RecoveryError, match="validation_failed"):
            recovery.restore_disposable(folder, target)
        assert TaskStore(target.connection.get_secret_value()).get(task.id) == task
    finally:
        recovery.drop_target(admin, target)


def test_failed_dump_never_publishes_complete_manifest(database, recovery, monkeypatch):
    dsn, _ = database
    populated(dsn)
    original = recovery.run

    def fail(command, **kwargs):
        if "--format=custom" in command:
            raise RecoveryError("backup_process_failed")
        return original(command, **kwargs)

    monkeypatch.setattr(recovery, "run", fail)
    with pytest.raises(RecoveryError):
        recovery.backup(dsn)
    assert not list(recovery.root.glob("*/manifest.json"))


def test_subprocess_failures_never_include_credentials_or_raw_errors(tmp_path):
    recovery = Recovery(tmp_path / "private", timeout=1)
    with pytest.raises(RecoveryError) as exc:
        recovery.run(
            [sys.executable, "-c", "import sys;sys.stderr.write('synthetic-sensitive');sys.exit(1)"]
        )
    assert str(exc.value) == "backup_process_failed"
    with pytest.raises(RecoveryError):
        recovery.run([sys.executable, "-c", "import time;time.sleep(10)"])


def test_provisioned_runtime_role_cannot_change_schema_or_migration_ledger():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    provision(admin, "synthetic-deploy-only", "synthetic-runtime-only")
    try:
        deploy = make_conninfo(
            admin, dbname="pao", user="pao_deployer", password="synthetic-deploy-only"
        )
        runtime = make_conninfo(
            admin, dbname="pao", user="pao_bot", password="synthetic-runtime-only"
        )
        TaskStore(deploy).initialize()
        ChatStore(deploy, Owner(101, 202)).install()
        grant_chat(deploy)
        chat = ChatStore(runtime, Owner(101, 202))
        assert chat.receive(
            {
                "update_id": 1,
                "message": {
                    "text": "/status",
                    "from": {"id": 101, "is_bot": False},
                    "chat": {"id": 202, "type": "private"},
                },
            }
        )
        assert chat.outgoing()["update_id"] == 1
        for command in (
            "CREATE TABLE public.forbidden(id int)",
            "UPDATE pao_chat.migrations SET checksum='tampered'",
            "UPDATE pao_chat.settings SET user_id=999",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connect(runtime) as c:
                c.execute(command)
        with pytest.raises(ValueError, match="already_provisioned"):
            provision(admin, "changed", "changed")
    finally:
        with connect(admin, autocommit=True) as c:
            c.execute("DROP DATABASE pao WITH (FORCE)")
            c.execute("DROP ROLE pao_deployer")
            c.execute("DROP ROLE pao_bot")


def test_backup_waits_for_migration_before_establishing_snapshot(database, recovery):
    dsn, _ = database
    # First initialization occurs while backup is waiting for the schema lock.
    with connect(dsn) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
        blocker.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
        future = pool.submit(recovery.backup, dsn)
        waiting = False
        for _ in range(100):
            with connect(dsn) as observer:
                waiting = (
                    observer.execute(
                        "SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted"
                    ).fetchone()
                    is not None
                )
            if waiting:
                break
            time.sleep(0.02)
        assert waiting
        blocker.execute(BASELINE_SQL)
        blocker.execute(
            "CREATE TABLE pao_schema_migrations(version integer PRIMARY KEY, name text "
            "NOT NULL, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        blocker.execute(
            "INSERT INTO pao_schema_migrations(version,name,checksum) VALUES (1,%s,%s)",
            (MIGRATIONS[0].name, MIGRATIONS[0].checksum),
        )
        blocker.commit()
        folder = future.result(timeout=20)
    assert recovery.read_backup(folder)[0].schema_version == 1


def test_backup_subprocess_preserves_explicit_tls_policy_and_does_not_export_password(
    tmp_path, monkeypatch
):
    recovery = Recovery(tmp_path / "private")
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGPASSWORD", "synthetic-inherited-password")
    dsn = (
        "host=db.example.invalid port=5432 dbname=synthetic user=synthetic "
        "password=synthetic-file-password sslmode=verify-full sslrootcert=/synthetic/root.crt "
        "sslcert=/synthetic/client.crt sslkey=/synthetic/client.key channel_binding=require "
        "ssl_min_protocol_version=TLSv1.3"
    )
    with recovery.credentials(dsn) as env:
        assert env["PGSSLMODE"] == "verify-full"
        assert env["PGSSLROOTCERT"] == "/synthetic/root.crt"
        assert env["PGSSLCERT"] == "/synthetic/client.crt"
        assert env["PGSSLKEY"] == "/synthetic/client.key"
        assert env["PGCHANNELBINDING"] == "require"
        assert env["PGSSLMINPROTOCOLVERSION"] == "TLSv1.3"
        assert "PGPASSWORD" not in env
        password_file = Path(env["PGPASSFILE"])
        assert "synthetic-file-password" in password_file.read_text()
    assert not password_file.exists()


def test_attachment_identity_and_all_delivery_links_survive_restore(database, recovery):
    from pao.attachment_evidence import AttachmentCatalog
    from tests.test_attachment_evidence import CONTENT, delivery, digest

    dsn, admin = database
    populated(dsn)
    catalog = AttachmentCatalog(dsn)
    catalog.initialize()
    first = delivery()
    second = delivery(message_id="c" * 64, original_name="Another synthetic name.pdf")
    receipt = catalog.register(CONTENT, first)
    catalog.register(CONTENT, second)
    before = catalog.links_for_document(digest(CONTENT))
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = AttachmentCatalog(target.connection.get_secret_value())
        assert restored.links_for_document(digest(CONTENT)) == before
        assert restored.get_document(digest(CONTENT)) == catalog.get_document(digest(CONTENT))
        assert restored.stats() == catalog.stats()
        assert restored.register(CONTENT, first) == receipt
        assert restored.stats()["delivery_links"] == 2
    finally:
        recovery.drop_target(admin, target)


def test_partial_attachment_namespace_fails_backup_closed(database, recovery):
    from pao.attachment_evidence import AttachmentCatalog

    dsn, _ = database
    populated(dsn)
    AttachmentCatalog(dsn).initialize()
    with connect(dsn) as c:
        c.execute("DROP TABLE pao_attachment_evidence.links")
    with pytest.raises(RecoveryError, match="attachment_schema_incompatible"):
        recovery.backup(dsn)


def test_full_body_passage_candidate_and_sources_survive_restore(database, recovery):
    from pao.passage_store import PassageStore
    from tests.test_retrieval_packet import source

    dsn, admin = database
    populated(dsn)
    store = PassageStore(dsn)
    store.initialize()
    candidate, message = "c" * 64, "d" * 64
    body = (
        "Synthetic background evidence. " * 3000
        + "\nSKU SYN-LATE confirmed USD 18.43, NOT USD 81.43.\n"
    )
    store.start_candidate(candidate, [message])
    store.index_message(candidate, message, body, source(body))
    store.complete_candidate(candidate)
    before = store.search(candidate, "What is the SYN-LATE confirmed price?")
    assert any(hit["start"] > 64000 and "18.43" in hit["text"] for hit in before)
    folder = recovery.backup(dsn)
    target = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = PassageStore(target.connection.get_secret_value())
        assert restored.stats(candidate) == store.stats(candidate)
        assert restored.search(candidate, "What is the SYN-LATE confirmed price?") == before
        assert (
            restored.index_message(candidate, message, body, source(body))["code"]
            == "already_indexed"
        )
    finally:
        recovery.drop_target(admin, target)


def test_partial_passage_namespace_fails_backup_closed(database, recovery):
    from pao.passage_store import PassageStore

    dsn, _ = database
    populated(dsn)
    PassageStore(dsn).initialize()
    with connect(dsn) as c:
        c.execute("DROP TABLE pao_passages.passages")
    with pytest.raises(RecoveryError, match="passage_schema_incompatible"):
        recovery.backup(dsn)


def test_current_rag_membership_and_deduplicated_deliveries_survive_restore(database, recovery):
    from pao.rag_views import ViewStore
    from tests.test_rag_views import Harness, message

    dsn, admin = database
    populated(dsn)
    harness = Harness(dsn)
    first = message("restore-a", "Synthetic freight cost USD 12.75.", attachment="same bytes")
    second = message("restore-b", "Synthetic freight cost USD 15.20.", attachment="same bytes")
    target_sha, expected = harness.snapshot([first, second])
    component = harness.component([first, second])
    started = harness.views.start_view(harness.scope, target_sha, expected)
    for item in (first, second):
        record = harness.record(item)
        harness.views.put_member(started["view_id"], item["id"], record, component)
    harness.views.complete_view(started["view_id"], expected_snapshot_sha=target_sha)
    before = harness.views.search(harness.scope, "freight cost", expected_snapshot_sha=target_sha)
    assert {hit["message_id"] for hit in before} == {first["id"], second["id"]}
    folder = recovery.backup(dsn)
    restore = recovery.provision_target(admin)
    try:
        assert recovery.restore_disposable(folder, restore)["status"] == "verified"
        restored = ViewStore(restore.connection.get_secret_value())
        assert restored.stats(harness.scope, target_sha) == harness.views.stats(
            harness.scope, target_sha
        )
        assert (
            restored.search(harness.scope, "freight cost", expected_snapshot_sha=target_sha)
            == before
        )
    finally:
        recovery.drop_target(admin, restore)


@pytest.mark.parametrize(
    "extra", ["service=uncontrolled", "options=-cstatement_timeout=0", "sslpassword=synthetic-only"]
)
def test_backup_subprocess_rejects_unmapped_connection_options(tmp_path, extra):
    recovery = Recovery(tmp_path / "private")
    with (
        pytest.raises(RecoveryError, match="unsupported_connection_options"),
        recovery.credentials("host=127.0.0.1 port=5432 dbname=synthetic user=synthetic " + extra),
    ):
        pass


def test_backup_subprocess_retains_security_environment_when_file_does_not_override(
    tmp_path, monkeypatch
):
    recovery = Recovery(tmp_path / "private")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("PGSSLROOTCERT", "/synthetic/root.crt")
    with recovery.credentials("host=127.0.0.1 port=5432 dbname=synthetic user=synthetic") as env:
        assert env["PGSSLMODE"] == "verify-full"
        assert env["PGSSLROOTCERT"] == "/synthetic/root.crt"
