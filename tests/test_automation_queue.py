from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from pao.automation_queue import AutomationQueue, hourly_slot
from pao.filebot_contracts import WorkflowError
from tests.test_filebot_contracts import policy

pytest_plugins = ["tests.test_filebot_postgres"]


@pytest.mark.parametrize(
    "utc,expected",
    [
        ("2026-12-21T12:59:59+00:00", None),
        ("2026-12-21T13:00:00+00:00", "2026-12-21T13:00:00+00:00"),
        ("2026-12-22T01:59:59+00:00", "2026-12-22T01:00:00+00:00"),
        ("2026-12-22T02:00:00+00:00", None),
        ("2026-12-20T13:00:00+00:00", None),
        ("2026-07-06T12:15:00+00:00", "2026-07-06T12:00:00+00:00"),
    ],
)
def test_pacific_weekday_hourly_window_and_dst(utc, expected):
    result = hourly_slot(datetime.fromisoformat(utc))
    assert result == (datetime.fromisoformat(expected) if expected else None)


def test_naive_clock_rejected():
    with pytest.raises(WorkflowError, match="timezone_required"):
        hourly_slot(datetime(2026, 12, 21, 5))


def test_hourly_queue_cannot_silently_include_website_exports():
    from pao.automation_wire import dispatch
    from tests.test_filebot_contracts import website

    p = policy(websites=[website()])
    q = AutomationQueue("unused")
    with pytest.raises(WorkflowError, match="source_scope_invalid"):
        q.request(p, manual=True)
    with pytest.raises(WorkflowError, match="source_scope_invalid"):
        q.dispatch(p, object(), worker_available=True)
    with pytest.raises(WorkflowError, match="source_scope_invalid"):
        dispatch(
            q,
            object(),
            p,
            {"action": "poll", "worker_binding": p.worker_binding, "policy_sha256": p.digest},
            worker_dispatch_enabled=True,
        )


@pytest.mark.integration
def test_offline_wait_and_restart_coalesce_without_execution_deadline(store):
    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    first = q.request(p, manual=True)
    for _ in range(5):
        assert AutomationQueue(store.dsn).request(p, manual=True) == first
    assert q.dispatch(p, store, worker_available=False) is None
    assert q.pending(p)[0] == first
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_filebot.runs").fetchone()[0] == 0
        assert len(c.execute("SELECT events FROM pao_automation.intents").fetchone()[0]) == 1
    run = q.dispatch(p, store, worker_available=True)
    assert store.status(run)["state"] == "queued"
    assert q.dispatch(p, store, worker_available=True) is None
    assert q.request(p, manual=True) == first  # Run now cannot enqueue behind active work.
    assert q.pending(p) is None


@pytest.mark.integration
def test_concurrent_manual_requests_and_claims_are_singleton(store):
    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: q.request(p, manual=True), range(2)))
    assert ids[0] == ids[1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = list(pool.map(lambda _: q.dispatch(p, store, worker_available=True), range(2)))
    assert sum(r is not None for r in runs) == 1


@pytest.mark.integration
def test_queued_work_gets_fresh_timeout_on_claim_and_preserves_creation_time(store):
    p = policy()
    run = store.enqueue(p, "offline-for-days")
    with store.connection() as c:
        c.execute(
            "UPDATE pao_filebot.runs SET created_at=now()-interval '3 days' WHERE id=%s", (run,)
        )
    fence = store.claim(run, p.digest)
    store.heartbeat(run, fence)
    with store.connection() as c:
        assert c.execute(
            "SELECT collection_started_at>created_at+interval '2 days' FROM pao_filebot.runs WHERE id=%s",
            (run,),
        ).fetchone()[0]


@pytest.mark.integration
def test_enqueue_commit_before_intent_commit_reconciles_without_duplicate(store):
    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    intent = q.request(p, manual=True)

    class LostAfterEnqueue:
        def enqueue(self, policy, key):
            store.enqueue(policy, key)
            raise OSError("synthetic lost response")

    with pytest.raises(OSError):
        q.dispatch(p, LostAfterEnqueue(), worker_available=True)
    assert q.pending(p)[0] == intent
    run = q.dispatch(p, store, worker_available=True)
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_filebot.runs").fetchone()[0] == 1
    assert store.status(run)["state"] == "queued"


@pytest.mark.integration
def test_cancel_reconciles_workflow_admitted_before_lost_intent_commit(store):
    from pao.automation_wire import dispatch

    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    intent = q.request(p, manual=True)
    run = store.enqueue(p, "automation-" + intent.hex)
    with pytest.raises(WorkflowError, match="already_admitted"):
        q.cancel_waiting(intent)
    assert q.pending(p) is None
    packet = dispatch(
        q,
        store,
        p,
        {"action": "poll", "worker_binding": p.worker_binding, "policy_sha256": p.digest},
        worker_dispatch_enabled=True,
    )
    assert packet["job"]["run_id"] == str(run)
    assert q.request(p, manual=True) == intent
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_filebot.runs").fetchone()[0] == 1


@pytest.mark.integration
def test_explicit_v1_migration_preserves_old_deadline_and_rejects_automatic_adoption(store):
    p = policy()
    run = store.enqueue(p, "old-active-run")
    store.claim(run, p.digest)
    with store.connection() as c:
        c.execute("ALTER TABLE pao_filebot.runs DROP COLUMN collection_started_at")
        c.execute("DELETE FROM pao_filebot.migrations WHERE version=2")
    with pytest.raises(WorkflowError, match="schema_invalid"):
        store.status(run)
    store.initialize()
    with store.connection() as c:
        assert c.execute(
            "SELECT collection_started_at=created_at FROM pao_filebot.runs WHERE id=%s", (run,)
        ).fetchone()[0]


@pytest.mark.integration
def test_fixed_worker_wire_disable_redelivery_scope_and_single_claim(store):
    from uuid import uuid4

    from pao.automation_wire import dispatch

    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    q.request(p, manual=True)
    identity = {"action": "poll", "worker_binding": p.worker_binding, "policy_sha256": p.digest}
    assert dispatch(q, store, p, identity)["code"] == "automation_worker_disabled"
    packet = dispatch(q, store, p, identity, worker_dispatch_enabled=True)
    assert dispatch(q, store, p, identity, worker_dispatch_enabled=True) == packet
    job = packet["job"]
    claim = {
        **identity,
        "action": "claim",
        "run_id": job["run_id"],
        "lease_fence": job["lease_fence"],
    }
    for change in [
        {"run_id": str(uuid4())},
        {"worker_binding": "b" * 64},
        {"command": "arbitrary"},
    ]:
        with pytest.raises(WorkflowError):
            dispatch(q, store, p, claim | change, worker_dispatch_enabled=True)
    accepted = dispatch(q, store, p, claim, worker_dispatch_enabled=True)
    assert accepted["lease_fence"] == 1
    with pytest.raises(WorkflowError):
        dispatch(q, store, p, claim, worker_dispatch_enabled=True)
    assert (
        dispatch(
            q,
            store,
            p,
            {**claim, "action": "heartbeat", "lease_fence": 1},
            worker_dispatch_enabled=True,
        )["code"]
        == "automation_heartbeat"
    )


@pytest.mark.integration
def test_manual_command_id_is_not_replayed_after_completion_or_cancel(store):
    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    intent = q.request(p, manual=True, request_id="telegram-123")
    q.cancel_waiting(intent)
    assert q.request(p, manual=True, request_id="telegram-123") == intent
    assert q.pending(p) is None
    assert q.request(p, manual=True, request_id="telegram-124") != intent


@pytest.mark.integration
def test_manual_request_can_release_existing_queued_work_outside_window(store):
    from unittest.mock import patch

    from pao.automation_wire import dispatch

    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    slot = datetime(2026, 12, 21, 13, tzinfo=UTC)
    with patch("pao.automation_queue.hourly_slot", return_value=slot):
        intent = q.request(p, schedule_enabled=True)
        run = q.dispatch(p, store, worker_available=True)
    identity = {"action": "poll", "worker_binding": p.worker_binding, "policy_sha256": p.digest}
    with patch("pao.automation_wire.hourly_slot", return_value=None):
        assert dispatch(q, store, p, identity, worker_dispatch_enabled=True)["job"] is None
        assert q.request(p, manual=True) == intent
        assert dispatch(q, store, p, identity, worker_dispatch_enabled=True)["job"][
            "run_id"
        ] == str(run)


@pytest.mark.integration
def test_telegram_manual_command_is_owner_only_control_not_model_work(store):
    from pao.chat_identity import Owner
    from pao.chat_store import ChatStore
    from tests.test_chat_postgres import update

    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()

    class Commands:
        calls = 0

        def request_check(self, update_id):
            self.calls += 1
            q.request(p, manual=True, request_id="telegram-" + str(update_id))
            return "Synthetic Filebot check queued."

    commands = Commands()
    chat = ChatStore(store.dsn, Owner(101, 202), filebot_commands=commands)
    chat.install()
    assert not chat.receive(update(1, "/filebot_run", user=303))
    assert commands.calls == 0
    assert chat.receive(update(2, "/filebot_run"))
    assert not chat.receive(update(2, "/filebot_run"))
    assert commands.calls == 1 and q.pending(p) is not None
    assert chat.claim() is None  # No inference request is generated.
    with chat.connect() as c:
        row = c.execute("SELECT kind,state,reply FROM pao_chat.inbox WHERE update_id=2").fetchone()
        assert row == {
            "kind": "control",
            "state": "ready",
            "reply": "Synthetic Filebot check queued.",
        }


@pytest.mark.integration
def test_scope_changes_and_explicit_waiting_cancel(store):
    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    with pytest.raises(WorkflowError, match="not_authorized"):
        q.request(p)
    intent = q.request(p, manual=True)
    with pytest.raises(WorkflowError, match="reconciliation_required"):
        q.request(p.model_copy(update={"version": 2}), manual=True)
    q.cancel_waiting(intent)
    assert q.pending(p) is None
    assert q.request(p, manual=True) != intent


@pytest.mark.integration
def test_missed_hour_slots_coalesce_and_cursor_is_idempotent(store):
    # Dispatch-window calculation is pure and exhaustively tested above. Pin only that
    # boundary here; authoritative queue timestamps still come from actual PostgreSQL.
    from unittest.mock import patch

    q = AutomationQueue(store.dsn)
    q.initialize()
    p = policy()
    with patch(
        "pao.automation_queue.hourly_slot", return_value=datetime(2026, 12, 21, 13, tzinfo=UTC)
    ):
        first = q.request(p, schedule_enabled=True)
        assert q.request(p, schedule_enabled=True) == first
    with patch(
        "pao.automation_queue.hourly_slot", return_value=datetime(2026, 12, 22, 1, tzinfo=UTC)
    ):
        assert q.request(p, schedule_enabled=True) == first
    with patch("pao.automation_queue.hourly_slot", return_value=None):
        assert q.request(p, schedule_enabled=True) is None
        assert q.dispatch(p, store, worker_available=True) is None
    assert q.pending(p)[0] == first
