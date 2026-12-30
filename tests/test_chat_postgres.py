import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.chat import Conversation
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.chat_transport import BoundaryError

pytestmark = pytest.mark.integration


def update(number=1, text="synthetic", user=101):
    return {
        "update_id": number,
        "message": {
            "text": text,
            "from": {"id": user, "is_bot": False},
            "chat": {"id": 202, "type": "private"},
        },
    }


@pytest.fixture
def store():
    dsn = os.environ.get("PAO_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_chat_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    instance = ChatStore(make_conninfo(dsn, dbname=name), Owner(101, 202))
    instance.install()
    yield instance
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def row(store, number=1):
    with store.connect() as c:
        return c.execute("SELECT * FROM pao_chat.inbox WHERE update_id=%s", (number,)).fetchone()


def test_receipt_restart_deduplication_and_owner_filter(store):
    assert not store.receive(update(user=999, text="untrusted-private-body"))
    assert row(store) is None and store.offset() == 2
    assert store.receive(update(2))
    restarted = ChatStore(store._dsn, store.owner)
    restarted.install()
    assert not restarted.receive(update(2, "duplicate content must not overwrite"))
    assert row(store, 2)["content"] == "synthetic"
    assert restarted.offset() == 3


def test_schema_drift_and_owner_change_are_not_adopted(store):
    with pytest.raises(ValueError, match="owner_mismatch"):
        ChatStore(store._dsn, Owner(303, 404)).install()
    with store.connect() as c:
        c.execute("UPDATE pao_chat.migrations SET checksum='changed'")
    with pytest.raises(ValueError, match="schema_incompatible"):
        store.install()


def test_single_poller_lock_and_restart_states(store):
    with (
        store.single_poller(),
        pytest.raises(ValueError, match="already_running"),
        store.single_poller(),
    ):
        pass
    store.receive(update())
    assert store.claim()["update_id"] == 1
    store.recover()
    assert row(store)["state"] == "queued"
    store.claim()
    store.finish(1, "Synthetic answer", attempt=2)
    store.outgoing()
    store.recover()
    assert row(store)["state"] == "uncertain"
    assert store.outgoing() is None


def test_pause_cancels_inflight_generation_and_resume_does_not_replay(store):
    store.receive(update())
    store.claim()
    store.receive(update(2, "/pause"))
    store.finish(1, "Must not be sent", attempt=1)
    assert row(store)["state"] == "cancelled"
    assert store.claim() is None
    store.receive(update(3, "/resume"))
    assert store.claim() is None


def test_pending_rate_limit_is_cancelled_by_pause(store):
    store.receive(update())
    store.claim()
    store.finish(1, "synthetic answer", attempt=1)
    store.outgoing()
    store.receive(update(2, "/pause"))
    store.rate_limited(1, 1)
    assert row(store)["state"] == "cancelled"


def test_queue_saturation_never_prevents_pause(store):
    for n in range(1, 26):
        store.receive(update(n))
    store.receive(update(26, "/pause"))
    assert store.claim() is None
    assert row(store, 26)["state"] == "ready"
    assert store.offset() == 27


def test_model_and_send_roundtrip_history_and_ambiguous_delivery(store):
    class Provider:
        def reply(self, messages):
            assert messages == [{"role": "user", "content": "synthetic"}]
            return "Synthetic reply"

    class Telegram:
        calls = 0

        def updates(self, offset):
            return [update()]

        def send(self, chat, text):
            assert chat == 202 and text == "Synthetic reply"
            self.calls += 1
            raise BoundaryError("transport_failed")

    telegram = Telegram()
    engine = Conversation(store, Provider(), telegram)
    engine.poll_once()
    assert engine.generate_once()
    assert engine.send_once()
    assert row(store)["state"] == "uncertain"
    assert not engine.send_once()
    assert telegram.calls == 1
    store.receive(update(2, "/status"))
    assert row(store, 2)["reply"].startswith("Chat blocked.")
    assert "operator delivery reconciliation" in row(store, 2)["reply"]


def test_successful_reply_is_available_to_next_turn(store):
    store.receive(update())
    store.claim()
    store.finish(1, "Confirmed answer", attempt=1)
    store.outgoing()
    store.delivered(1, 19)
    store.receive(update(2, "next question"))
    assert store.history(2) == [
        {"role": "user", "content": "synthetic"},
        {"role": "assistant", "content": "Confirmed answer"},
        {"role": "user", "content": "next question"},
    ]


def test_recovery_must_not_accept_stale_inference_completion(store):
    store.receive(update())
    original = store.claim()
    store.recover()  # Original leader disappeared while inference was in flight.
    replacement = store.claim()
    assert original["update_id"] == replacement["update_id"]
    # A result belonging to the displaced worker must never become deliverable.
    assert not store.finish(
        original["update_id"], "stale answer", attempt=original["model_attempts"]
    )
    assert row(store)["state"] == "processing"
    assert row(store)["reply"] is None
    assert store.finish(
        replacement["update_id"], "replacement answer", attempt=replacement["model_attempts"]
    )
    assert row(store)["reply"] == "replacement answer"


def test_control_reply_cannot_cause_followup_to_lose_preceding_chat(store):
    store.receive(update(1, "/status"))
    store.receive(update(2, "My name is Ada"))
    store.receive(update(3, "What is my name?"))
    first = store.claim()
    assert first["update_id"] == 2
    store.finish(2, "Your name is Ada", attempt=first["model_attempts"])
    control = store.outgoing()
    assert control["update_id"] == 1
    store.delivered(1, 100)
    assert store.claim() is None  # First chat reply is still ready, not delivered.
    chat = store.outgoing()
    store.delivered(chat["update_id"], 101)
    assert store.claim()["update_id"] == 3
    assert store.history(3) == [
        {"role": "user", "content": "My name is Ada"},
        {"role": "assistant", "content": "Your name is Ada"},
        {"role": "user", "content": "What is my name?"},
    ]


@pytest.mark.parametrize("state", ["processing", "ready", "sending", "uncertain"])
def test_unresolved_chat_delivery_blocks_generation_but_not_control_receipt(store, state):
    store.receive(update(1, "first turn"))
    first = store.claim()
    if state != "processing":
        store.finish(1, "first answer", attempt=first["model_attempts"])
    if state in {"sending", "uncertain"}:
        store.outgoing()
    if state == "uncertain":
        store.delivered(1, None)
    store.receive(update(2, "follow-up"))
    assert store.claim() is None
    assert row(store, 2)["state"] == "queued"
    store.receive(update(3, "/pause"))
    assert row(store, 3)["state"] == "ready"
    assert store.offset() == 4


def test_conversation_discards_result_from_a_displaced_attempt(store):
    store.receive(update())

    class DisplacedProvider:
        def reply(self, messages):
            store.recover()
            assert store.claim()["model_attempts"] == 2
            return "stale result"

    engine = Conversation(store, DisplacedProvider(), None)
    assert not engine.generate_once()
    assert row(store)["state"] == "processing"
    assert row(store)["reply"] is None


def test_uncertain_control_reply_is_reported_but_does_not_claim_chat_is_blocked(store):
    store.receive(update(1, "/start"))
    store.outgoing()
    store.delivered(1, None)
    store.receive(update(2, "/status"))
    reply = row(store, 2)["reply"]
    assert reply.startswith("Chat ready. Uncertain deliveries: 1.")
    assert "operator delivery reconciliation" not in reply
    store.receive(update(3, "Synthetic conversation"))
    assert store.claim()["update_id"] == 3


def test_history_fetches_configured_turns_without_rewriting_originals(store):
    # More than six turns must be available for provider-side token budgeting.
    for number in range(1, 15):
        store.receive(update(number, "Synthetic question " + str(number)))
        job = store.claim()
        assert job is not None
        assert store.finish(
            number, "Synthetic response " + str(number), attempt=job["model_attempts"]
        )
        store.outgoing()
        store.delivered(number, number + 100)
    store.receive(update(15, "Synthetic current request"))
    before = [row(store, i)["content"] for i in range(1, 16)]
    history = store.history(15)
    assert len(history) == 29
    assert history[-1] == {"role": "user", "content": "Synthetic current request"}
    from pao.context import ContextProfile, prepare_context

    prepare_context(history, ContextProfile())
    assert [row(store, i)["content"] for i in range(1, 16)] == before
    bounded = ChatStore(store._dsn, store.owner, history_turns=2)
    assert len(bounded.history(15)) == 5
    current_only = ChatStore(store._dsn, store.owner, history_turns=0)
    assert current_only.history(15) == [history[-1]]


@pytest.mark.parametrize("turns", [-1, 129, True])
def test_invalid_history_fetch_bound_is_rejected(store, turns):
    with pytest.raises(ValueError, match="history_turn_limit"):
        ChatStore(store._dsn, store.owner, history_turns=turns)


def test_file_command_requires_enabled_lookup_and_paired_owner(store):
    store.receive(update(1, "/file Example"))
    assert row(store, 1)["kind"] == "control"
    store.document_lookup_enabled = True
    assert not store.receive(update(2, "/file Example", user=999))
    store.receive(update(3, "/file Example"))
    assert store.claim()["update_id"] == 3
