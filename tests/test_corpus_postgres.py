"""Real PostgreSQL synthetic corpus transfer, retry, integrity and lexical indexing."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from pao.corpus import build_inventory
from pao.corpus_cli import index_corpus, verified_sources
from pao.export_gate import ExportGateError, ExportPolicy
from pao.export_wire import dispatch
from pao.export_worker import run_once
from pao.knowledge import KnowledgeStore
from tests import test_export_postgres
from tests.test_export_worker import config, legacy_fixture

pytestmark = pytest.mark.integration
exports = test_export_postgres.exports


def setup_corpus(exports):
    store, _ = exports
    source, control = store.archive / "source", store.archive / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    legacy_fixture(source)
    inventory = build_inventory(source)
    raw = inventory.model_dump_json().encode()
    sha = hashlib.sha256(raw).hexdigest()
    path = control / "inventory.json"
    path.write_bytes(raw)
    cfg = config(control).model_copy(
        update={
            "mode": "corpus",
            "export_source": str(source),
            "inventory_file": str(path),
            "inventory_sha256": sha,
            "max_files": 1000,
            "max_bytes": 64 * 1024 * 1024,
        }
    )
    policy = ExportPolicy(
        binding=cfg.binding(),
        version=1,
        enabled=True,
        max_files=1000,
        max_bytes=64 * 1024 * 1024,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        corpus_inventory_sha256=sha,
    )
    store.inventory = inventory

    class Client:
        def call(self, data):
            return dispatch(store, policy, data)

    return store, policy, cfg, Client()


def test_end_to_end_pinned_corpus_archive_and_source_cited_retrieval(exports):
    store, policy, cfg, client = setup_corpus(exports)
    assert store.queue_corpus(policy)["queued"] == 1
    with pytest.raises(ExportGateError, match="corpus_ingestion_incomplete"):
        verified_sources(store, policy)
    assert run_once(cfg, client)["code"] == "export_archive_verified"
    assert len(verified_sources(store, policy)) == 1
    result = index_corpus(store, policy)
    assert result["messages"] == 1
    knowledge = KnowledgeStore(store.dsn)
    hits = knowledge.search("synthetic", cfg.inventory_sha256)
    assert len(hits) == 1
    assert len(hits[0]["sources"]) == 4
    assert store.queue_corpus(policy)["already_accepted"] == 1
    assert store.queue_corpus(policy)["queued"] == 0
    assert index_corpus(store, policy) == result


def test_owner_bounded_retry_does_not_resend_already_accepted_batches(exports):
    store, policy, cfg, client = setup_corpus(exports)
    store.queue_corpus(policy)
    request = store.claim(policy)
    with store.connection() as c:
        c.execute(
            "UPDATE pao_export.jobs SET lease_until=now()-interval '1 second' WHERE id=%s",
            (request.job_id,),
        )
    assert store.queue_corpus(policy)["blocked"] == 1
    result = store.queue_corpus(policy, retry_failed=True)
    assert result["queued"] == 1 and result["cancelled"] == 1
    assert run_once(cfg, client)["code"] == "export_archive_verified"
    assert len(verified_sources(store, policy)) == 1
    assert store.queue_corpus(policy, retry_failed=True)["already_accepted"] == 1
    with store.connection() as c:
        assert (
            c.execute(
                "SELECT state FROM pao_export.jobs WHERE id=%s", (request.job_id,)
            ).fetchone()[0]
            == "cancelled"
        )
        assert c.execute("SELECT count(*) FROM pao_export.jobs").fetchone()[0] == 2


def test_transfer_before_accept_interruption_replays_only_same_verified_bytes(exports):
    store, policy, cfg, client = setup_corpus(exports)
    store.queue_corpus(policy)

    class Interrupted:
        def call(self, data):
            if data["action"] == "accept":
                raise ExportGateError("synthetic_connection_lost_before_accept")
            return client.call(data)

    with pytest.raises(ExportGateError):
        run_once(cfg, Interrupted())
    assert run_once(cfg, client)["code"] == "export_receipt_reconciled"
    assert len(verified_sources(store, policy)) == 1
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_export.jobs").fetchone()[0] == 1


def test_retry_limit_and_changed_source_are_fail_closed(exports):
    store, policy, _cfg, _client = setup_corpus(exports)
    for attempt in range(3):
        store.queue_corpus(policy, retry_failed=True)
        request = store.claim(policy)
        assert request.lease_fence == attempt + 1
        store.cancel(request.job_id, policy.binding.worker_id)
    with pytest.raises(ExportGateError, match="corpus_retries_exhausted"):
        store.queue_corpus(policy, retry_failed=True)
    with pytest.raises(ExportGateError, match="corpus_ingestion_incomplete"):
        verified_sources(store, policy)


def test_archived_corruption_never_indexes(exports):
    store, policy, cfg, client = setup_corpus(exports)
    store.queue_corpus(policy)
    receipt = run_once(cfg, client)["receipt"]
    target = store.archive / receipt["archive_id"] / "files" / "objects" / "0000"
    target.write_bytes(b"synthetic corruption")
    with pytest.raises(ExportGateError, match="corpus_archive_mismatch"):
        index_corpus(store, policy)


def test_expired_pending_requires_owner_cancellation_then_resumes_replacement(exports):
    store, policy, cfg, client = setup_corpus(exports)
    store.queue_corpus(policy)

    class Interrupted:
        def call(self, data):
            if data["action"] == "accept":
                raise ExportGateError("synthetic_connection_lost_before_accept")
            return client.call(data)

    with pytest.raises(ExportGateError):
        run_once(cfg, Interrupted())
    with store.connection() as c:
        c.execute(
            "UPDATE pao_export.jobs SET lease_until=now()-interval '1 second' WHERE state='leased'"
        )
    with pytest.raises(ExportGateError, match="export_lease_inactive"):
        run_once(cfg, client)
    result = store.queue_corpus(policy, retry_failed=True)
    assert result["cancelled"] == result["queued"] == 1
    assert run_once(cfg, client)["code"] == "export_cancelled_pending_retired"
    from pathlib import Path

    assert len(list(Path(cfg.spool_root).glob("retired-*.json"))) == 1
    assert run_once(cfg, client)["code"] == "export_archive_verified"
    assert len(verified_sources(store, policy)) == 1
    with store.connection() as c:
        assert (
            c.execute("SELECT count(*) FROM pao_export.jobs WHERE state='accepted'").fetchone()[0]
            == 1
        )
