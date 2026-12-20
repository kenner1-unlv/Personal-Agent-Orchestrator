"""Actual disposable chat state, synthetic evidence and fake Telegram; no external sends."""
# ruff: noqa: F811 -- imported pytest fixture intentionally injected by name

import json
from types import SimpleNamespace

import pytest

from pao.chat import Conversation
from pao.chat_evidence import EvidenceProvider
from pao.chat_transport import RetryLater
from pao.context import ContextSettings
from tests.test_chat_postgres import row, store, update  # noqa: F401
from tests.test_retrieval_packet import hits, profile

pytestmark = pytest.mark.integration


def pipeline(store):
    flags = {"enabled": True, "current": True}
    sent = []

    def policy():
        if not flags["enabled"]:
            raise ValueError("synthetic-private-revocation")

    def current(_snapshot):
        if not flags["current"]:
            raise ValueError("synthetic-private-stale")

    base = SimpleNamespace(
        context=ContextSettings(resident_context_tokens=16384, interactive=profile()),
        reply=lambda _: json.dumps(
            {"status": "answered", "answer": "14 May 2027", "citations": ["C1"]}
        ),
    )
    reader = SimpleNamespace(
        search=lambda q, limit: ("a" * 64, hits(1, "Synthetic delivery date is 14 May 2027.")),
        assert_current=current,
    )
    provider = EvidenceProvider(base, reader, policy)
    telegram = SimpleNamespace(send=lambda owner, text: sent.append(text) or 42)
    engine = Conversation(store, provider, telegram)
    return engine, provider, flags, sent


@pytest.mark.parametrize("revocation", ["enabled", "current"])
def test_queued_answer_revoked_before_send_is_known_failed_not_uncertain(store, revocation, capsys):
    engine, _, flags, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once() and row(store)["state"] == "ready"
    flags[revocation] = False
    assert engine.send_once()
    assert not sent and row(store)["state"] == "failed"
    assert not engine.send_once()
    assert "synthetic-private" not in capsys.readouterr().out


def test_restart_cannot_reconstruct_delivery_authority_from_persisted_answer(store):
    engine, _, _, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once()
    restarted, _, _, _ = pipeline(store)
    store.recover()
    assert restarted.send_once() and row(store)["state"] == "failed"
    assert not sent


def test_removing_retrieval_configuration_cannot_bypass_persisted_evidence_origin(store):
    engine, _, _, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once() and row(store)["kind"] == "evidence"
    store.recover()
    plain = SimpleNamespace(reply=lambda _: "Plain chat without retrieval")
    restarted = Conversation(store, plain, engine.telegram)
    assert restarted.send_once() and row(store)["state"] == "failed"
    assert not sent


def test_evidence_kind_preserves_pause_and_uncertain_turn_barrier(store):
    engine, _, _, _ = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once()
    message = store.outgoing()
    assert message["kind"] == "evidence"
    store.delivered(1, None)
    store.receive(update(2, "Another synthetic question"))
    assert store.claim() is None
    store.receive(update(3, "/status"))
    assert "Chat blocked" in row(store, 3)["reply"]
    store.receive(update(4, "/pause"))
    assert row(store, 2)["state"] == "cancelled" and row(store)["state"] == "uncertain"


def test_pause_cancels_ready_evidence_and_resume_does_not_replay_it(store):
    engine, _, _, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once()
    store.receive(update(2, "/pause"))
    assert row(store)["state"] == "cancelled"
    store.receive(update(3, "/resume"))
    while engine.send_once():
        pass
    assert row(store)["state"] == "cancelled" and all("Sources:" not in s for s in sent)


def test_revoked_document_access_does_not_block_owner_controls(store):
    engine, _, flags, sent = pipeline(store)
    flags["enabled"] = False
    store.receive(update(text="/status"))
    assert engine.send_once() and row(store)["state"] == "sent"
    assert len(sent) == 1 and "Tool actions disabled" in sent[0]


def test_rate_limit_does_not_preserve_stale_document_authority(store):
    engine, _, flags, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once()

    def limited(*_args):
        raise RetryLater(1)

    engine.telegram.send = limited
    assert engine.send_once() and row(store)["state"] == "ready"
    flags["current"] = False
    with store.connect() as c:
        c.execute("UPDATE pao_chat.inbox SET next_attempt=now() WHERE update_id=1")
    engine.telegram.send = lambda owner, text: sent.append(text) or 42
    assert engine.send_once() and row(store)["state"] == "failed"
    assert not sent


def test_unchanged_verified_answer_delivers_once(store):
    engine, _, _, sent = pipeline(store)
    store.receive(update(text="When is the synthetic delivery?"))
    assert engine.generate_once() and engine.send_once()
    assert row(store)["state"] == "sent" and len(sent) == 1 and "Sources:" not in sent[0]
    assert "Sources:" in row(store)["reply"]  # Internal provenance survives wire rendering.
    assert not engine.send_once()
