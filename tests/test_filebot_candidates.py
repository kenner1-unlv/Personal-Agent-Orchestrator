import sqlite3

import pytest

from pao.corpus import CorpusFile, CorpusInventory
from pao.filebot_candidates import CandidateQueue
from pao.filebot_contracts import WorkflowError


@pytest.fixture
def queue(tmp_path):
    path = tmp_path / "existing-index.sqlite"
    with sqlite3.connect(path) as c:
        c.executescript(
            "CREATE TABLE messages(id TEXT PRIMARY KEY); CREATE TABLE attachments(message_id TEXT,path TEXT); CREATE TABLE trello_files(sha256 TEXT PRIMARY KEY);"
        )
        c.execute("INSERT INTO messages VALUES(?)", ("a" * 64,))
    path.chmod(0o600)
    q = CandidateQueue(path.resolve(), "synthetic-darco-scope")
    q.install()
    return q


def inventory(tmp_path):
    return CorpusInventory(
        source_root=str(tmp_path),
        incomplete_messages=0,
        files=(
            CorpusFile(
                message_id="a" * 64, name="attachment-old.pdf", size=1, sha256="c" * 64, mtime_ns=1
            ),
            CorpusFile(
                message_id="b" * 64, name="attachment-new.pdf", size=1, sha256="d" * 64, mtime_ns=1
            ),
            CorpusFile(message_id="b" * 64, name="body.txt", size=1, sha256="e" * 64, mtime_ns=1),
        ),
    )


def test_external_status_without_remote_proof_is_neither_success_nor_retry(queue, tmp_path):
    queue.discover(inventory(tmp_path))
    with queue.connect() as c:
        c.execute("UPDATE pao_candidates SET status='uploaded_verified'")
    assert queue.counts() == {"held_review": 1}
    assert queue.pending() == []
    with queue.connect() as c:
        assert c.execute("SELECT status FROM pao_candidates").fetchone()[0] == "uploaded_verified"


def test_existing_index_preserved_waiting_survives_restart_and_no_alert_storm(queue, tmp_path):
    q = queue
    assert q.discover(inventory(tmp_path)) == 1
    assert q.discover(inventory(tmp_path)) == 0
    first = q.access(False)
    assert first["changed"] and first["state"] == "waiting_trello"
    restarted = CandidateQueue(q.path, q.scope)
    again = restarted.access(False)
    assert not again["changed"] and again["transition_id"] == first["transition_id"]
    assert restarted.counts() == {"waiting_trello": 1}
    with sqlite3.connect(q.path) as c:
        assert c.execute("SELECT count(*) FROM messages").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM trello_files").fetchone()[0] == 0


def test_auth_recovery_remote_dedup_and_uncertain_upload_cannot_replay(queue, tmp_path):
    q = queue
    q.discover(inventory(tmp_path))
    row = q.pending()[0]
    q.access(False)
    assert q.access(True)["changed"]
    q.classify(row["id"], "supplier_invoice", "synthetic-card")
    attempt = q.begin_upload(row["id"])
    with pytest.raises(WorkflowError, match="reconciliation_required"):
        q.begin_upload(row["id"])
    q.access(False)
    assert q.counts() == {"upload_uncertain": 1}
    q.access(True)
    with pytest.raises(WorkflowError, match="evidence_mismatch"):
        q.verified(row["id"], "synthetic-remote", "f" * 64, "synthetic-card", attempt=attempt)
    # Recovery observes the already-existing actual remote bytes; no upload retry needed.
    q.verified(row["id"], "synthetic-remote", row["source_sha"], "synthetic-card", duplicate=True)
    assert q.counts() == {"duplicate_verified": 1}


def test_owner_hold_never_turns_into_upload_on_auth_recovery(queue, tmp_path):
    q = queue
    q.discover(inventory(tmp_path))
    row = q.pending()[0]
    q.classify(row["id"], "financial_revision", hold=True)
    q.access(False)
    q.access(True)
    assert q.counts() == {"held_review": 1}
    with pytest.raises(WorkflowError):
        q.begin_upload(row["id"])


def test_missing_index_is_not_created(tmp_path):
    q = CandidateQueue((tmp_path / "missing.sqlite").resolve(), "scope")
    with pytest.raises(WorkflowError, match="existing_index_required"):
        q.install()
    assert not q.path.exists()


def test_fair_scan_does_not_starve_new_work_behind_unresolved_candidates(queue, tmp_path):
    import hashlib

    inv = CorpusInventory(
        source_root=str(tmp_path),
        incomplete_messages=0,
        files=tuple(
            CorpusFile(
                message_id="b" * 64,
                name=f"attachment-{i}.pdf",
                size=1,
                sha256=hashlib.sha256(str(i).encode()).hexdigest(),
                mtime_ns=1,
            )
            for i in range(30)
        ),
    )
    queue.discover(inv)
    first = {r["id"] for r in queue.pending(limit=25)}
    for identifier in first:
        queue.visit(identifier)
    second = {r["id"] for r in queue.pending(limit=25)}
    assert len(first | second) == 30


def test_only_visited_first_row_moves_even_when_batch_contains_all_candidates(queue, tmp_path):
    inv = inventory(tmp_path)
    queue.discover(inv)
    extra = inv.files[1].model_copy(update={"name": "attachment-second.pdf", "sha256": "f" * 64})
    queue.discover(inv.model_copy(update={"files": (*inv.files, extra)}))
    rows = queue.pending(limit=25)
    queue.visit(rows[0]["id"])
    assert queue.pending(limit=25)[0]["id"] == rows[1]["id"]


def test_namespace_schema_drift_is_not_hidden_by_matching_migration_checksum(queue):
    with sqlite3.connect(queue.path) as c:
        c.execute("ALTER TABLE pao_candidates ADD COLUMN unexpected TEXT")
    with pytest.raises(WorkflowError, match="schema_invalid"):
        queue.counts()


def test_approved_six_am_calendar_preserves_legacy_default_and_dst():
    from datetime import datetime

    from pao.automation_queue import hourly_slot
    from pao.filebot_contracts import WeeklyRule

    assert "start_hour" not in WeeklyRule().model_dump(mode="json")
    policy = WeeklyRule(start_hour=6)
    assert policy.start_hour == 6
    for timestamp, eligible in [
        ("2026-12-21T13:59:59+00:00", False),
        ("2026-12-21T14:00:00+00:00", True),
        ("2026-07-06T12:59:59+00:00", False),
        ("2026-07-06T13:00:00+00:00", True),
        ("2026-12-20T14:00:00+00:00", False),
    ]:
        assert (
            hourly_slot(datetime.fromisoformat(timestamp), start_hour=6) is not None
        ) == eligible
