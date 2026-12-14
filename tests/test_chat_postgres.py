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
    store.finish(1, "Synthetic answer")
    store.outgoing()
    store.recover()
    assert row(store)["state"] == "uncertain"
    assert store.outgoing() is None


def test_pause_cancels_inflight_generation_and_resume_does_not_replay(store):
    store.receive(update())
    store.claim()
    store.receive(update(2, "/pause"))
    store.finish(1, "Must not be sent")
    assert row(store)["state"] == "cancelled"
    assert store.claim() is None
    store.receive(update(3, "/resume"))
    assert store.claim() is None


def test_pending_rate_limit_is_cancelled_by_pause(store):
    store.receive(update())
    store.claim()
    store.finish(1, "synthetic answer")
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


def test_successful_reply_is_available_to_next_turn(store):
    store.receive(update())
    store.claim()
    store.finish(1, "Confirmed answer")
    store.outgoing()
    store.delivered(1, 19)
    store.receive(update(2, "next question"))
    assert store.history(2) == [
        {"role": "user", "content": "synthetic"},
        {"role": "assistant", "content": "Confirmed answer"},
        {"role": "user", "content": "next question"},
    ]
