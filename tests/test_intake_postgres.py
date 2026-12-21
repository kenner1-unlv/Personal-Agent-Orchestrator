"""Disposable PostgreSQL plus synthetic source/archive files; no live integrations."""

import hashlib
import json
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.corpus import build_inventory, checked_file
from pao.export_gate import ExportFile, ExportManifest, ExportRequest
from pao.intake_index import index_changed_message
from pao.intake_models import IntakeError, inventory_sha, notice_from_settings
from pao.intake_store import IntakeStore
from pao.intake_wire import dispatch
from pao.intake_worker import intake_once
from pao.knowledge import KnowledgeError, KnowledgeStore
from pao.schema import connect
from pao.store import TaskStore
from tests.test_export_worker import legacy_fixture
from tests.test_intake import grant, settings

pytestmark = pytest.mark.integration


class Harness:
    def __init__(self, dsn, root):
        self.dsn = dsn
        self.source, self.control, self.archive = (
            root / name for name in ("source", "control", "archive")
        )
        for path in (self.source, self.control, self.archive):
            path.mkdir(mode=0o700)
        self.message = legacy_fixture(self.source)
        self.settings = settings(self.source, self.control)
        self.grant = grant(self.settings, enabled=True)
        self.store = IntakeStore(dsn, self.archive, lambda: self.grant)
        self.store.initialize()
        self.knowledge = KnowledgeStore(dsn)
        self.knowledge.initialize()
        self.baseline = build_inventory(self.source)
        self.baseline_sha = inventory_sha(self.baseline)
        pointers = {}
        for item in self.baseline.files:
            archive_id = str(uuid4())
            object_path = "objects/0000"
            target = self.archive / archive_id / "files" / object_path
            target.parent.mkdir(parents=True, mode=0o700)
            target.write_bytes(checked_file(self.source, item, materialize=True))
            pointers.setdefault(item.message_id, []).append(
                {
                    "filename": item.name,
                    "sha256": item.sha256,
                    "size": item.size,
                    "archive_id": archive_id,
                    "object_path": object_path,
                }
            )
        for message, files in pointers.items():
            index_changed_message(self.knowledge, self.baseline_sha, message, files, self.archive)
        self.knowledge.complete_inventory(self.baseline_sha, sorted(pointers))
        self.store.seed(self.baseline, self.baseline_sha, pointers)
        self.baseline_sources = pointers
        self.uploaded = []
        self.actions = []
        self.drop = None

    def call(self, data):
        self.actions.append(data["action"])
        result = dispatch(self.store, {**data, "identity": self.settings.identity()})
        if data["action"] == "accept":
            self.uploaded.extend(data["payloads"])
        if data["action"] == self.drop:
            self.drop = None
            raise OSError("synthetic lost acknowledgement")
        return result

    def scan(self, inventory=None):
        checkpoint = self.store.checkpoint()
        return notice_from_settings(
            self.settings, checkpoint["snapshot_sha256"], inventory or build_inventory(self.source)
        )

    def upload(self, notice):
        plan = self.store.notice(notice)
        for item in plan["requests"]:
            request = ExportRequest.model_validate_json(json.dumps(item["request"]))
            group = [
                __import__("pao.corpus", fromlist=["CorpusFile"]).CorpusFile.model_validate_json(
                    json.dumps(f)
                )
                for f in item["files"]
            ]
            payloads = {
                f"objects/{i:04d}": checked_file(self.source, f, materialize=True)
                for i, f in enumerate(group)
            }
            manifest = ExportManifest(
                request=request,
                export_complete=True,
                files=tuple(
                    ExportFile(path=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
                    for name, data in sorted(payloads.items())
                ),
            )
            self.store.accept(notice.notice_id(), item["index"], manifest, payloads)
        return plan


@pytest.fixture
def intake(tmp_path):
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_intake_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(admin, dbname=name)
    try:
        harness = Harness(dsn, tmp_path)
        harness.admin = admin
        yield harness
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_no_change_uses_authoritative_checkpoint_without_file_upload_or_reindex(
    intake, monkeypatch
):
    before = intake.store.checkpoint()

    def forbidden(*args, **kwargs):
        raise AssertionError("unchanged corpus must not reindex")

    monkeypatch.setattr(KnowledgeStore, "index_message", forbidden)
    result = intake_once(intake.settings, intake)
    assert result["code"] == "no_observed_changes" and not result["accepted"]
    assert intake.uploaded == [] and "accept" not in intake.actions
    assert intake.store.checkpoint() == before
    assert not (intake.control / "intake-pending.json").exists()
    accepted = intake.control / ("accepted-notice-" + result["notice_id"] + ".json")
    assert json.loads(accepted.read_text())["candidate_sha256"] == result["snapshot_sha256"]


def test_new_message_and_changed_file_transfer_only_delta_and_reuse_baseline(intake, monkeypatch):
    legacy_fixture(intake.source, "b" * 64)
    (intake.message / "body.txt").write_bytes(b"revised synthetic body")
    before = {str(p): p.read_bytes() for p in intake.source.rglob("*") if p.is_file()}
    indexed = []
    real = KnowledgeStore.index_message

    def record(self, inv, message, *args, **kwargs):
        indexed.append(message)
        return real(self, inv, message, *args, **kwargs)

    monkeypatch.setattr(KnowledgeStore, "index_message", record)
    result = intake_once(intake.settings, intake)
    assert result["code"] == "intake_ready"
    assert result["uploaded_files"] == 5 and result["accepted_changed_files"] == 5
    assert set(indexed) == {"a" * 64, "b" * 64}
    assert intake.knowledge.stats(result["snapshot_sha256"])["state"] == "ready"
    assert before == {str(p): p.read_bytes() for p in intake.source.rglob("*") if p.is_file()}
    assert intake_once(intake.settings, intake)["code"] == "no_observed_changes"


def test_new_only_reuses_unchanged_index_revision_without_reading_its_body(intake, monkeypatch):
    legacy_fixture(intake.source, "b" * 64)
    real = KnowledgeStore.index_message

    def changed_only(self, inv, message, *args, **kwargs):
        assert message == "b" * 64
        return real(self, inv, message, *args, **kwargs)

    monkeypatch.setattr(KnowledgeStore, "index_message", changed_only)
    result = intake_once(intake.settings, intake)
    assert result["reused_messages"] == 1 and result["indexed_changed_messages"] == 1
    with intake.knowledge.connection() as c:
        hashes = c.execute(
            "SELECT fingerprint FROM pao_knowledge.documents WHERE message_id=%s ORDER BY inventory_sha256",
            ("a" * 64,),
        ).fetchall()
    assert len(hashes) == 2 and hashes[0] == hashes[1]


@pytest.mark.parametrize("drop", ["notice", "accept", "finish"])
def test_lost_ack_restart_reconciles_without_duplicate_file_publication(intake, drop):
    legacy_fixture(intake.source, "b" * 64)
    intake.drop = drop
    with pytest.raises(OSError, match="synthetic lost"):
        intake_once(intake.settings, intake)
    assert (intake.control / "intake-pending.json").exists()
    result = intake_once(intake.settings, intake)
    assert result["code"] == "intake_ready"
    with intake.store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_intake.notices").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pao_intake.batches").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pao_intake.artifacts").fetchone()[0] == 8


def test_removed_and_incomplete_sources_are_observations_not_archive_deletions(intake):
    (intake.message / "complete.json").unlink()
    before = len(list(intake.archive.rglob("*")))
    result = intake_once(intake.settings, intake)
    assert result["code"] == "incomplete_exports" and result["observed_missing_files"] == 4
    assert not result["checkpoint_advanced"]
    assert len(list(intake.archive.rglob("*"))) == before
    assert intake.knowledge.stats(intake.baseline_sha)["state"] == "ready"


def test_disabled_and_expired_grants_do_not_scan_or_advance(intake, monkeypatch):
    from datetime import UTC, datetime, timedelta

    import pao.intake_worker as worker

    def forbidden(*args, **kwargs):
        raise AssertionError("disabled grant must not scan")

    monkeypatch.setattr(worker, "build_inventory", forbidden)
    original = intake.grant
    for update in ({"enabled": False}, {"expires_at": datetime.now(UTC) - timedelta(seconds=1)}):
        intake.grant = original.model_copy(update=update)
        with pytest.raises(IntakeError, match="intake_not_authorized"):
            intake_once(intake.settings, intake)
    intake.grant = original
    assert intake.store.checkpoint()["snapshot_sha256"] == intake.baseline_sha


def test_checkpoint_reloads_grant_after_lock_acquisition(intake, monkeypatch):
    from contextlib import contextmanager

    real = intake.store.connection

    @contextmanager
    def delayed_lock():
        # Model the owner disabling scope while this request waits for its lock.
        intake.grant = intake.grant.model_copy(update={"enabled": False})
        with real() as connection:
            yield connection

    monkeypatch.setattr(intake.store, "connection", delayed_lock)
    with pytest.raises(IntakeError, match="intake_not_authorized"):
        intake.store.checkpoint()


def test_persisted_scope_budget_change_during_publish_refuses_receipt(intake, monkeypatch):
    import pao.intake_store as module

    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    real = module.publish

    def change_scope(*args):
        real(*args)
        intake.grant = intake.grant.model_copy(
            update={"max_changed_files": intake.grant.max_changed_files + 1}
        )

    monkeypatch.setattr(module, "publish", change_scope)
    with pytest.raises(IntakeError, match="intake_scope_changed"):
        intake.upload(notice)
    with connect(intake.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_intake.batches").fetchone()[0] == 0
        assert (
            c.execute("SELECT snapshot_sha256 FROM pao_intake.folders").fetchone()[0]
            == intake.baseline_sha
        )


def test_scope_revoked_after_index_finalization_rolls_back_readiness_and_checkpoint(
    intake, monkeypatch
):
    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    intake.upload(notice)
    real = KnowledgeStore.complete_inventory

    def revoke(self, *args, **kwargs):
        result = real(self, *args, **kwargs)
        intake.grant = intake.grant.model_copy(
            update={"max_notice_seconds": intake.grant.max_notice_seconds + 1}
        )
        return result

    monkeypatch.setattr(KnowledgeStore, "complete_inventory", revoke)
    with pytest.raises(IntakeError, match="intake_scope_changed"):
        intake.store.finish(notice.notice_id())
    with connect(intake.dsn) as c:
        assert (
            c.execute("SELECT snapshot_sha256 FROM pao_intake.folders").fetchone()[0]
            == intake.baseline_sha
        )
    assert intake.knowledge.stats(notice.candidate_sha256)["state"] == "incomplete"
    assert intake.knowledge.stats(intake.baseline_sha)["state"] == "ready"


def test_authenticated_notice_cannot_omit_marker_declared_attachment(intake):
    legacy_fixture(intake.source, "b" * 64)
    inventory = build_inventory(intake.source)
    inventory = inventory.model_copy(
        update={
            "files": tuple(
                f
                for f in inventory.files
                if not (f.message_id == "b" * 64 and f.name.startswith("attachment-"))
            )
        }
    )
    notice = intake.scan(inventory)
    intake.upload(notice)
    with pytest.raises(IntakeError, match="intake_marker_incomplete"):
        intake.store.finish(notice.notice_id())
    assert intake.store.checkpoint()["snapshot_sha256"] == intake.baseline_sha
    assert intake.knowledge.stats(notice.candidate_sha256)["state"] == "incomplete"
    with pytest.raises(KnowledgeError, match="knowledge_inventory_incomplete"):
        intake.knowledge.search("synthetic", notice.candidate_sha256)


def test_exact_baseline_restore_reuses_artifacts_and_index_fingerprints(intake):
    original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in intake.message.iterdir()}
    (intake.message / "body.txt").write_bytes(b"synthetic changed B")
    assert intake_once(intake.settings, intake)["uploaded_files"] == 1
    for path, (content, mtime) in original.items():
        path.write_bytes(content)
        os.utime(path, ns=(mtime, mtime))
    result = intake_once(intake.settings, intake)
    assert result["snapshot_sha256"] == intake.baseline_sha and result["uploaded_files"] == 0
    assert intake.knowledge.stats(intake.baseline_sha)["state"] == "ready"


def test_unknown_pending_receipt_does_not_discard_candidate(intake):
    legacy_fixture(intake.source, "b" * 64)
    intake.drop = "notice"
    with pytest.raises(OSError):
        intake_once(intake.settings, intake)
    pending = intake.control / "intake-pending.json"
    before = pending.read_bytes()
    intake.grant = intake.grant.model_copy(update={"enabled": False})
    with pytest.raises(IntakeError, match="intake_not_authorized"):
        intake_once(intake.settings, intake)
    assert pending.read_bytes() == before


def test_failed_partial_index_resumes_without_recopying_accepted_bytes(intake, monkeypatch):
    import pao.intake_index as module

    legacy_fixture(intake.source, "b" * 64)
    legacy_fixture(intake.source, "c" * 64)
    real = module.index_changed_message

    def fail(knowledge, snapshot, message, *args):
        if message == "c" * 64:
            raise RuntimeError("synthetic index fault")
        return real(knowledge, snapshot, message, *args)

    monkeypatch.setattr(module, "index_changed_message", fail)
    with pytest.raises(RuntimeError):
        intake_once(intake.settings, intake)
    assert intake.store.checkpoint()["snapshot_sha256"] == intake.baseline_sha
    uploads = len(intake.uploaded)
    monkeypatch.setattr(module, "index_changed_message", real)
    result = intake_once(intake.settings, intake)
    assert result["code"] == "intake_ready" and len(intake.uploaded) == uploads


def test_tampered_source_after_notice_does_not_publish(intake):
    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    intake.store.notice(notice)
    (intake.source / ("b" * 64) / "body.txt").write_bytes(b"changed after notice")
    with pytest.raises(ValueError, match="corpus_source_changed"):
        intake.upload(notice)
    assert intake.store.checkpoint()["snapshot_sha256"] == intake.baseline_sha


def test_schema_drift_rejected(intake):
    with connect(intake.dsn) as c:
        c.execute("ALTER TABLE pao_intake.notices ADD COLUMN unreviewed text")
    with pytest.raises(IntakeError, match="intake_schema_incompatible"):
        intake.store.checkpoint()


def test_notice_duplicates_wrong_root_and_stale_checkpoint_are_safe(intake):
    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    assert intake.store.notice(notice) == intake.store.notice(notice)
    changed = notice.inventory.model_copy(update={"source_root": str(intake.control)})
    wrong = type(notice)(
        **{**notice.model_dump(), "inventory": changed, "candidate_sha256": inventory_sha(changed)}
    )
    with pytest.raises(IntakeError, match="intake_not_authorized"):
        intake.store.notice(wrong)
    intake.upload(notice)
    intake.store.finish(notice.notice_id())
    newer = notice.model_copy(update={"attempt": 2})
    with pytest.raises(IntakeError, match="intake_checkpoint_changed"):
        intake.store.notice(newer)


def test_expired_notice_cannot_upload_or_finish(intake):
    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    intake.store.notice(notice)
    with connect(intake.dsn) as c:
        c.execute(
            "UPDATE pao_intake.notices SET deadline=clock_timestamp()-interval '1 second' WHERE id=%s",
            (notice.notice_id(),),
        )
    with pytest.raises(IntakeError, match="intake_notice_expired"):
        intake.store.plan(notice.notice_id())
    with pytest.raises(IntakeError, match="intake_notice_inactive"):
        intake.store.finish(notice.notice_id())
    assert intake.store.checkpoint()["snapshot_sha256"] == intake.baseline_sha


def test_cancelled_pending_is_retired_only_after_authenticated_status(intake):
    legacy_fixture(intake.source, "b" * 64)
    intake.drop = "notice"
    with pytest.raises(OSError):
        intake_once(intake.settings, intake)
    pending = intake.control / "intake-pending.json"
    body = json.loads(pending.read_text())
    from pao.intake_models import FolderNotice

    notice = FolderNotice.model_validate_json(json.dumps(body))
    intake.store.cancel(notice.notice_id())
    assert intake_once(intake.settings, intake)["code"] == "intake_notice_cancelled"
    assert (intake.control / ("cancelled-" + notice.notice_id() + ".json")).is_file()
    assert not pending.exists()
    assert intake_once(intake.settings, intake)["code"] == "intake_ready"


def test_new_content_retains_missing_previously_accepted_message(intake):
    legacy_fixture(intake.source, "b" * 64)
    (intake.message / "complete.json").unlink()
    result = intake_once(intake.settings, intake)
    assert result["code"] == "intake_ready" and result["observed_missing_files"] == 4
    assert result["incomplete_exports"] == 1 and result["uploaded_files"] == 4
    assert intake.knowledge.stats(result["snapshot_sha256"])["indexed_messages"] == 2
    with intake.store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_intake.artifacts").fetchone()[0] == 8


def test_receiver_rejects_unlisted_bytes_and_preserves_source_checkpoint(intake):
    from pao.export_worker import make_manifest

    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    plan = intake.store.notice(notice)
    request = ExportRequest.model_validate_json(json.dumps(plan["requests"][0]["request"]))
    payloads = {"objects/0000": b"not in authorized notice"}
    manifest = make_manifest(request, payloads)
    with pytest.raises(IntakeError, match="intake_batch_membership_mismatch"):
        intake.store.accept(notice.notice_id(), 0, manifest, payloads)
    assert intake.store.status(notice.notice_id())["accepted_batches"] == []


def test_post_publication_crash_recovers_without_overwriting_originals(intake, monkeypatch):
    import pao.intake_store as module

    legacy_fixture(intake.source, "b" * 64)
    notice = intake.scan()
    real = module.publish

    def crash(*args):
        real(*args)
        raise OSError("synthetic crash after publication")

    monkeypatch.setattr(module, "publish", crash)
    with pytest.raises(OSError):
        intake.upload(notice)
    assert intake.store.status(notice.notice_id())["accepted_batches"] == []
    monkeypatch.setattr(module, "publish", real)
    intake.upload(notice)
    assert intake.store.finish(notice.notice_id())["code"] == "intake_ready"


def test_oversized_file_stays_intact_and_is_last(intake):
    from pao.corpus import NORMAL_BYTES

    large = legacy_fixture(intake.source, "b" * 64)
    (large / "message.msg").write_bytes(b"x" * (NORMAL_BYTES + 1))
    notice = intake.scan()
    plan = intake.store.notice(notice)
    assert len(plan["requests"]) == 2
    assert all(f["size"] <= NORMAL_BYTES for f in plan["requests"][0]["files"])
    assert len(plan["requests"][1]["files"]) == 1
    assert plan["requests"][1]["files"][0]["name"] == "message.msg"
    result = intake_once(intake.settings, intake)
    assert result["code"] == "intake_ready" and result["uploaded_files"] == 4
    with intake.store.connection() as c:
        pointer = c.execute(
            "SELECT source FROM pao_intake.artifacts WHERE relative=%s",
            ("b" * 64 + "/message.msg",),
        ).fetchone()[0]
    path = intake.archive / pointer["archive_id"] / "files" / pointer["object_path"]
    assert path.stat().st_size == NORMAL_BYTES + 1


def test_full_intake_state_restores_from_postgresql_backup(intake, tmp_path):
    from pao.recovery import Recovery

    if os.environ.get("PAO_REQUIRE_RECOVERY") != "1":
        pytest.skip("Dedicated PostgreSQL recovery job")
    TaskStore(intake.dsn).initialize()
    legacy_fixture(intake.source, "b" * 64)
    result = intake_once(intake.settings, intake)
    recovery = Recovery(tmp_path / "private-backup")
    folder = recovery.backup(intake.dsn)
    target = recovery.provision_target(intake.admin)
    try:
        assert recovery.restore_disposable(folder, target)["status"] == "verified"
        restored = IntakeStore(
            target.connection.get_secret_value(), intake.archive, lambda: intake.grant
        )
        assert restored.checkpoint()["snapshot_sha256"] == result["snapshot_sha256"]
        assert (
            restored.status(result["notice_id"])["receipt"]["snapshot_sha256"]
            == result["snapshot_sha256"]
        )
        assert (
            KnowledgeStore(target.connection.get_secret_value()).stats(result["snapshot_sha256"])[
                "state"
            ]
            == "ready"
        )
    finally:
        recovery.drop_target(intake.admin, target)
