"""Real disposable PostgreSQL and synthetic archive crash/restart boundaries."""

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.export_gate import ExportBinding, ExportGateError, ExportPolicy
from pao.export_store import ExportStore
from pao.export_worker import make_manifest
from pao.recovery import fingerprints
from pao.store import TaskStore

pytestmark = pytest.mark.integration


@pytest.fixture
def exports(tmp_path):
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_exports_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(admin, dbname=name)
    tmp_path.chmod(0o700)
    store = ExportStore(dsn, tmp_path)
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
    try:
        yield store, policy
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def leased(exports):
    store, policy = exports
    request = store.enqueue(policy, "synthetic-key")
    assert store.claim(policy) == request
    payloads = {"original.msg": b"synthetic original", "body.txt": b"synthetic body"}
    return store, policy, request, make_manifest(request, payloads), payloads


def test_restart_receipt_and_archive_survive_duplicate_delivery(exports):
    store, policy, request, manifest, payloads = leased(exports)
    receipt = store.accept(manifest, payloads, policy)
    restarted = ExportStore(store.dsn, store.archive)
    assert restarted.receipt(request.job_id, policy.binding.worker_id) == receipt
    assert restarted.accept(manifest, payloads, policy) == receipt
    assert (
        store.archive / str(request.batch_id) / "files/body.txt"
    ).read_bytes() == b"synthetic body"
    with store.connection() as c:
        assert c.execute(
            "SELECT events FROM pao_export.jobs WHERE id=%s", (request.job_id,)
        ).fetchone()[0] == ["claimed", "accepted"]


def test_idempotency_and_changed_binding_conflict(exports):
    store, policy = exports
    original = store.enqueue(policy, "same")
    assert store.enqueue(policy, "same") == original
    changed = policy.model_copy(update={"version": 2})
    with pytest.raises(ExportGateError, match="export_idempotency_conflict"):
        store.enqueue(changed, "same")


def test_concurrent_claim_only_one_and_no_expired_replay(exports):
    store, policy = exports
    request = store.enqueue(policy, "one")
    store.enqueue(policy, "two")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: store.claim(policy), range(2)))
    assert sum(value is not None for value in results) == 1
    with store.connection() as c:
        c.execute(
            "UPDATE pao_export.jobs SET lease_until=now()-interval '1 second' WHERE id=%s",
            (request.job_id,),
        )
    assert store.claim(policy) is None
    with pytest.raises(ExportGateError, match="export_lease_inactive"):
        store.heartbeat(request.job_id, policy)


def test_expired_cancelled_revoked_and_wrong_worker_denied(exports):
    store, policy, request, manifest, payloads = leased(exports)
    with pytest.raises(ExportGateError, match="export_worker_mismatch"):
        store.receipt(request.job_id, "other")
    with pytest.raises(ExportGateError):
        store.accept(manifest, payloads, policy.model_copy(update={"enabled": False}))
    store.cancel(request.job_id, policy.binding.worker_id)
    with pytest.raises(ExportGateError, match="export_lease_inactive"):
        store.accept(manifest, payloads, policy)
    assert store.receipt(request.job_id, policy.binding.worker_id) is None


def test_bad_hash_inventory_and_conflicting_digest_never_acknowledged(exports):
    store, policy, request, manifest, payloads = leased(exports)
    with pytest.raises(ExportGateError):
        store.accept(manifest, {"original.msg": b"corrupt"}, policy)
    assert store.receipt(request.job_id, policy.binding.worker_id) is None
    assert not (store.archive / str(request.batch_id)).exists()
    store.accept(manifest, payloads, policy)
    changed = make_manifest(request, {"original.msg": b"different"})
    with pytest.raises(ExportGateError, match="export_archive_conflict"):
        store.accept(changed, {"original.msg": b"different"}, policy)


def test_crash_after_publish_before_db_commit_reconciles(exports, monkeypatch):
    store, policy, request, manifest, payloads = leased(exports)
    real = store.active
    count = 0

    def fail_after_publish(*args):
        nonlocal count
        count += 1
        if count == 2:
            raise RuntimeError("synthetic crash after publication")
        return real(*args)

    monkeypatch.setattr(store, "active", fail_after_publish)
    with pytest.raises(RuntimeError):
        store.accept(manifest, payloads, policy)
    assert (store.archive / str(request.batch_id)).is_dir()
    assert store.receipt(request.job_id, policy.binding.worker_id) is None
    restarted = ExportStore(store.dsn, store.archive)
    receipt = restarted.accept(manifest, payloads, policy)
    assert (
        receipt["manifest_sha256"]
        == hashlib.sha256(manifest.model_dump_json().encode()).hexdigest()
    )
    assert len([p for p in store.archive.iterdir() if not p.name.startswith(".")]) == 1


def test_heartbeat_and_recovery_fingerprint_includes_exports(exports):
    store, policy, request, _, _ = leased(exports)
    store.heartbeat(request.job_id, policy)
    TaskStore(store.dsn).initialize()
    with store.connection() as c:
        assert {"pao_export.jobs", "pao_export.migrations"} <= fingerprints(c).keys()


def test_schema_drift_refused(exports):
    store, policy = exports
    with psycopg.connect(store.dsn) as c:
        c.execute("ALTER TABLE pao_export.jobs ADD COLUMN unexpected text")
    with pytest.raises(ExportGateError, match="export_schema_incompatible"):
        store.enqueue(policy, "synthetic")


def test_dropped_constraint_refused(exports):
    store, policy = exports
    with psycopg.connect(store.dsn) as c:
        c.execute("ALTER TABLE pao_export.jobs DROP CONSTRAINT jobs_idempotency_key_key")
    with pytest.raises(ExportGateError, match="export_schema_incompatible"):
        store.claim(policy)


def test_worker_protocol_to_real_database_and_archive(exports, tmp_path):
    from pao.export_wire import dispatch
    from pao.export_worker import run_once
    from tests.test_export_worker import config

    store, _ = exports
    spool = tmp_path / "spool"
    spool.mkdir(mode=0o700)
    cfg = config(spool)
    policy = ExportPolicy(
        binding=cfg.binding(),
        version=1,
        enabled=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        max_files=100,
        max_bytes=1024 * 1024,
    )
    job = store.enqueue(policy, "end-to-end")

    class Client:
        def call(self, data):
            return dispatch(store, policy, data)

    result = run_once(cfg, Client())
    assert result["code"] == "export_archive_verified"
    assert store.receipt(job.job_id, cfg.worker_id) == result["receipt"]
