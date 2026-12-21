"""Actual disposable PostgreSQL; all sources, receipts and host observations are synthetic."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from test_filebot_contracts import policy, source, summary, website

from pao.filebot_contracts import WorkflowError
from pao.filebot_store import FilebotStore
from pao.filebot_wire import dispatch

pytestmark = pytest.mark.integration


def test_bounded_collection_recovery_fences_old_worker_and_reconciles_lost_ack(store):
    p = policy()
    run = store.enqueue(p, "recovery-synthetic")
    fence = store.claim(run, p.digest)
    with store.connection() as c:
        start = c.execute(
            "SELECT collection_started_at FROM pao_filebot.runs WHERE id=%s", (run,)
        ).fetchone()[0]
        c.execute(
            "UPDATE pao_filebot.runs SET lease_until=now()-interval '1 second' WHERE id=%s", (run,)
        )
    request = uuid4()
    recovered = store.recover_collection(run, fence, p.digest, request)
    assert recovered == fence + 1
    assert store.recover_collection(run, fence, p.digest, request) == recovered
    with store.connection() as c:
        c.execute(
            "UPDATE pao_filebot.runs SET lease_until=now()-interval '1 second' WHERE id=%s", (run,)
        )
    prior = recovered
    recovered = store.recover_collection(run, fence, p.digest, request)
    assert recovered == prior + 1  # Lost recovery ack after another sleep gets a LIVE new fence.
    assert store.recover_collection(run, fence, p.digest, request) == recovered
    with pytest.raises(WorkflowError, match="lease_invalid"):
        store.heartbeat(run, fence)
    store.heartbeat(run, recovered)
    with store.connection() as c:
        assert (
            c.execute(
                "SELECT collection_started_at FROM pao_filebot.runs WHERE id=%s", (run,)
            ).fetchone()[0]
            == start
        )
        c.execute(
            "UPDATE pao_filebot.runs SET collection_started_at=now()-interval '5 hours' WHERE id=%s",
            (run,),
        )
    with pytest.raises(WorkflowError, match="recovery_not_admitted"):
        store.recover_collection(run, recovered, p.digest, uuid4())


@pytest.mark.parametrize("deadline", [False, True])
def test_operator_expiration_fences_worker_preserves_sources_without_replay(store, deadline):
    p = policy()
    run = store.enqueue(p, "interrupted")
    fence = store.claim(run, p.digest)
    item = source()
    store.record_source(run, fence, item, lambda candidate: candidate == item)
    with pytest.raises(WorkflowError, match="not_expired"):
        store.expire_collection(run)
    with psycopg.connect(store.dsn) as c:
        query = (
            "collection_started_at=now()-interval '5 hours'"
            if deadline
            else "lease_until=now()-interval '1 second'"
        )
        c.execute("UPDATE pao_filebot.runs SET " + query + " WHERE id=%s", (run,))
    store.expire_collection(run)
    assert store.status(run)["state"] == "incomplete"
    with pytest.raises(WorkflowError, match="lease_invalid"):
        store.heartbeat(run, fence)
    with store.connection() as c:
        assert (
            c.execute(
                "SELECT count(*) FROM pao_filebot.sources WHERE run_id=%s", (run,)
            ).fetchone()[0]
            == 1
        )
    assert store.next_handoff(p) is None
    assert store.enqueue(p, "after-interruption") != run


@pytest.mark.parametrize(
    "outcome,terminal",
    [("no_new_documents", "no_new_documents"), ("authentication_required", "incomplete")],
)
def test_empty_complete_coverage_is_terminal_and_does_not_block(store, outcome, terminal):
    p = policy(websites=[website()])
    run = store.enqueue(p, "empty")
    fence = store.claim(run, p.digest)
    store.source_outcome(run, fence, "outlook", "no_new_documents")
    with pytest.raises(WorkflowError, match="coverage_incomplete"):
        store.seal_intake(run, fence)
    store.source_outcome(run, fence, "synthetic-report", outcome)
    assert store.seal_intake(run, fence) is None
    assert FilebotStore(store.dsn).status(run)["state"] == terminal
    assert store.next_handoff(p) is None
    assert store.enqueue(p, "after-empty") != run


def test_oversized_handoff_is_terminal_and_does_not_block_next_run(store):
    p = policy(max_files=200)
    run = store.enqueue(p, "oversized")
    fence = store.claim(run, p.digest)
    for index in range(150):
        item = source(reference_id=f"synthetic-{index}")
        store.record_source(
            run, fence, item, lambda candidate, expected=item: candidate == expected
        )
    store.source_outcome(run, fence, "outlook", "archive_verified")
    with pytest.raises(WorkflowError, match="context_budget_exceeded"):
        store.seal_intake(run, fence)
    assert FilebotStore(store.dsn).status(run)["state"] == "incomplete"
    assert store.next_handoff(p) is None
    assert store.enqueue(p, "next-run") != run


@pytest.fixture
def store():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Explicit disposable PostgreSQL not configured")
    name = "pao_filebot_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    store = FilebotStore(make_conninfo(admin, dbname=name))
    store.initialize()
    try:
        yield store
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def sealed(store, p=None):
    p = p or policy()
    run = store.enqueue(p, "synthetic-run")
    fence = store.claim(run, p.digest)
    s = source()
    store.record_source(run, fence, s, lambda candidate: candidate == s)
    store.source_outcome(run, fence, "outlook", "archive_verified")
    return p, store.seal_intake(run, fence)


def request(p, h, action, **extra):
    result = {"action": action, "worker_binding": p.worker_binding, "policy_sha256": p.digest}
    if action != "pending":
        result.update(run_id=str(h.run_id), handoff_sha256=h.digest, turn_id=str(h.turn_id))
    return result | extra


def test_explicit_migration_and_schema_drift_fail_closed(store):
    store.initialize()
    with psycopg.connect(store.dsn) as c:
        c.execute("ALTER TABLE pao_filebot.handoffs ALTER COLUMN handoff_sha DROP NOT NULL")
    with pytest.raises(WorkflowError, match="schema_invalid"):
        store.initialize()


def test_weakened_state_constraint_is_not_accepted(store):
    with psycopg.connect(store.dsn) as c:
        c.execute("ALTER TABLE pao_filebot.handoffs DROP CONSTRAINT handoffs_state_check")
        c.execute(
            "ALTER TABLE pao_filebot.handoffs ADD CONSTRAINT handoffs_state_check CHECK(true)"
        )
    with pytest.raises(WorkflowError, match="schema_invalid"):
        store.next_handoff(policy())


def test_source_quota_and_immutable_duplicate_are_enforced_during_collection(store):
    p = policy(max_files=1)
    run = store.enqueue(p, "quota")
    fence = store.claim(run, p.digest)
    s = source()
    store.record_source(run, fence, s, lambda candidate: candidate == s)
    store.record_source(run, fence, s, lambda candidate: candidate == s)
    with pytest.raises(WorkflowError, match="source_conflict"):
        store.record_source(run, fence, s.model_copy(update={"byte_size": 26}), lambda _: True)
    with pytest.raises(WorkflowError, match="intake_quota"):
        store.record_source(run, fence, source(reference_id="second"), lambda _: True)


def test_idempotency_and_concurrent_nonoverlap(store):
    p = policy()
    run = store.enqueue(p, "same")
    assert store.enqueue(p, "same") == run
    with pytest.raises(WorkflowError, match="conflict"):
        store.enqueue(p.model_copy(update={"version": 2}), "same")
    with pytest.raises(WorkflowError, match="overlap"):
        store.enqueue(p, "another")

    def claim():
        try:
            return store.claim(run, p.digest)
        except WorkflowError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(x is not None for x in pool.map(lambda _: claim(), range(2))) == 1


def test_receipt_assertion_and_source_prefix_cannot_seal(store):
    p = policy(websites=[website()])
    run = store.enqueue(p, "partial")
    fence = store.claim(run, p.digest)
    s = source()
    with pytest.raises(WorkflowError, match="receipt_unverified"):
        store.record_source(run, fence, s, lambda _: False)
    store.record_source(run, fence, s, lambda candidate: candidate == s)
    store.source_outcome(run, fence, "outlook", "archive_verified")
    with pytest.raises(WorkflowError, match="coverage_incomplete"):
        store.seal_intake(run, fence)
    store.source_outcome(run, fence, "synthetic-report", "authentication_required")
    h = store.seal_intake(run, fence)
    assert h.source_outcomes["synthetic-report"] == "authentication_required"
    assert store.status(run)["state"] == "handoff_pending"


def test_expired_fence_and_total_deadline_block_writes(store):
    p = policy()
    run = store.enqueue(p, "expired")
    fence = store.claim(run, p.digest)
    with pytest.raises(WorkflowError, match="lease_invalid"):
        store.source_outcome(run, fence + 1, "outlook", "no_new_documents")
    with psycopg.connect(store.dsn) as c:
        c.execute(
            "UPDATE pao_filebot.runs SET collection_started_at=now()-interval '5 hours' WHERE id=%s",
            (run,),
        )
    with pytest.raises(WorkflowError, match="total_deadline"):
        store.heartbeat(run, fence)
    with psycopg.connect(store.dsn) as c:
        c.execute(
            "UPDATE pao_filebot.runs SET lease_until=now()-interval '1 second' WHERE id=%s", (run,)
        )
    with pytest.raises(WorkflowError, match="lease_invalid"):
        store.heartbeat(run, fence)
    with pytest.raises(WorkflowError, match="not_claimable"):
        store.claim(run, p.digest)


def test_dispatch_commit_survives_restart_and_refuses_uncertain_replay(store):
    p, h = sealed(store)
    permit = dispatch(store, p, request(p, h, "begin"), dispatch_enabled=True)
    assert permit["code"] == "dispatch_permitted"
    restarted = FilebotStore(store.dsn)
    assert restarted.pending_handoff(h.run_id)[1] == "dispatch_started"
    with pytest.raises(WorkflowError, match="reconciliation_required"):
        dispatch(restarted, p, request(p, h, "begin"), dispatch_enabled=True)
    assert restarted.status(h.run_id)["summary_received"] is False
    dispatch(restarted, p, request(p, h, "ack"), dispatch_enabled=True)
    dispatch(
        restarted,
        p,
        request(p, h, "summary", summary=summary(h).model_dump(mode="json")),
        dispatch_enabled=True,
    )
    assert restarted.status(h.run_id)["state"] == "awaiting_owner_review"
    assert restarted.status(h.run_id)["schedule_state"] == "not_installed"


def test_summary_without_ack_and_changed_replay_are_rejected(store):
    p, h = sealed(store)
    with pytest.raises(WorkflowError, match="before_ack"):
        store.summary(summary(h))
    dispatch(store, p, request(p, h, "begin"), dispatch_enabled=True)
    dispatch(store, p, request(p, h, "ack"), dispatch_enabled=True)
    s = summary(h)
    store.summary(s)
    store.summary(s)
    with pytest.raises(WorkflowError, match="conflict"):
        store.summary(summary(h, duplicates_skipped=1))
    assert store.status(h.run_id)["state"] == "awaiting_owner_review"


def test_wire_does_not_select_paths_targets_or_other_runs(store):
    p, h = sealed(store)
    assert dispatch(store, p, request(p, h, "pending"))["dispatch_enabled"] is False
    with pytest.raises(WorkflowError, match="dispatch_disabled"):
        dispatch(store, p, request(p, h, "begin"))
    for change in [
        {"worker_binding": "b" * 64},
        {"policy_sha256": "b" * 64},
        {"session_uri": "ahp-session:/" + str(uuid4())},
        {"command": "queue"},
        {"turn_id": str(uuid4())},
        {"handoff_sha256": "b" * 64},
    ]:
        with pytest.raises(WorkflowError):
            dispatch(store, p, request(p, h, "begin") | change, dispatch_enabled=True)
    with pytest.raises(WorkflowError, match="weekly_schedule_disabled"):
        store.enqueue(p, "scheduled", scheduled=True)


def test_wire_cannot_submit_another_runs_valid_summary(store):
    p, first = sealed(store)
    dispatch(store, p, request(p, first, "begin"), dispatch_enabled=True)
    dispatch(store, p, request(p, first, "ack"), dispatch_enabled=True)
    store.summary(summary(first))
    run = store.enqueue(p, "second-run")
    fence = store.claim(run, p.digest)
    s = source()
    store.record_source(run, fence, s, lambda candidate: candidate == s)
    store.source_outcome(run, fence, "outlook", "archive_verified")
    second = store.seal_intake(run, fence)
    dispatch(store, p, request(p, second, "begin"), dispatch_enabled=True)
    dispatch(store, p, request(p, second, "ack"), dispatch_enabled=True)
    with pytest.raises(WorkflowError, match="reference_mismatch"):
        dispatch(
            store,
            p,
            request(p, first, "summary", summary=summary(second).model_dump(mode="json")),
            dispatch_enabled=True,
        )
    assert not store.status(second.run_id)["summary_received"]
