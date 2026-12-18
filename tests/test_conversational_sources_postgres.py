"""Disposable synthetic persistence and exact-original source lookup."""

import pytest

from pao.chat import Conversation
from pao.chat_evidence import EvidenceProvider
from pao.conversational_evidence import references
from tests import test_chat_postgres as chat_fixtures
from tests import test_email_metadata_integration as metadata_fixtures
from tests.test_chat_evidence import Base
from tests.test_chat_postgres import row, update

database = metadata_fixtures.database
corpus = metadata_fixtures.corpus
metadata = metadata_fixtures.metadata
store = chat_fixtures.store
pytestmark = pytest.mark.integration


def test_recorded_references_resolve_after_provider_restart_without_new_inference(metadata):
    corpus, _store, _values = metadata
    base = Base()
    first = EvidenceProvider(base, corpus.reader, lambda: None)
    raw = first.reply([{"role": "user", "content": "What invoice is unpaid?"}])
    assert references(raw)
    freshbase = Base()
    fresh = EvidenceProvider(freshbase, corpus.reader, lambda: None)
    result = fresh.reply(
        [{"role": "user", "content": "Where did you get that?"}], source_reference=raw
    )
    visible = fresh.display_reply(result)
    assert "Riley Example" in visible and "Synthetic subject" in visible
    assert corpus.first not in visible and not freshbase.calls
    assert fresh.authorize_delivery(result)


def test_changed_original_marker_refuses_source_disclosure_after_restart(metadata):
    corpus, _store, _values = metadata
    p = EvidenceProvider(Base(), corpus.reader, lambda: None)
    raw = p.reply([{"role": "user", "content": "What invoice is unpaid?"}])
    corpus.mail.paths[(corpus.first, "complete.json")].write_bytes(b"changed")
    from pao.chat_evidence import UNAVAILABLE

    fresh = EvidenceProvider(Base(), corpus.reader, lambda: None)
    assert (
        fresh.reply([{"role": "user", "content": "sources?"}], source_reference=raw) == UNAVAILABLE
    )


def test_forged_recorded_metadata_hash_is_rejected_even_with_a_real_body(metadata):
    corpus, _store, _values = metadata
    p = EvidenceProvider(Base(), corpus.reader, lambda: None)
    raw = p.reply([{"role": "user", "content": "What invoice is unpaid?"}])
    ref = references(raw)[0]
    from dataclasses import replace

    with pytest.raises(ValueError, match="source_reference_metadata_changed"):
        corpus.reader.resolve_sources([replace(ref, metadata_sha256="f" * 64)])


def test_source_lookup_never_uses_queued_uncertain_or_an_older_referenced_answer(store):
    store.receive(update(1, "first question"))
    job = store.claim()
    store.finish(1, "private recorded response", attempt=job["model_attempts"], evidence=True)
    store.outgoing()
    store.delivered(1, 42)
    assert store.source_reference(2) == "private recorded response"
    store.receive(update(2, "next question"))
    job = store.claim()
    store.finish(2, "no evidence", attempt=job["model_attempts"], evidence=True)
    store.outgoing()
    store.delivered(2, 43)
    assert (
        store.source_reference(3) == "no evidence"
    )  # Do not jump backwards to unrelated older sources.
    store.receive(update(3, "question pending"))
    assert store.source_reference(4) == "no evidence"


def test_sources_command_routes_as_owner_work_and_obeys_pause(store):
    store.receive(update(1, "/sources"))
    assert row(store)["state"] == "queued" and row(store)["kind"] == "chat"
    store.receive(update(2, "/pause"))
    store.receive(update(3, "/sources"))
    assert row(store, 3)["kind"] == "control" and "Paused" in row(store, 3)["reply"]


def test_persisted_proof_and_plain_delivery_stay_separate_through_conversation(store, metadata):
    corpus, _store, _values = metadata
    sent = []

    class Transport:
        def send(self, owner, text):
            sent.append(text)
            return 42

    first = Conversation(store, EvidenceProvider(Base(), corpus.reader, lambda: None), Transport())
    store.receive(update(1, "What invoice is unpaid?"))
    assert first.generate_once() and first.send_once()
    assert "Sources:" in row(store)["reply"] and "Sources:" not in sent[0]
    assert corpus.first not in sent[0]
    freshbase = Base()
    fresh = Conversation(
        store, EvidenceProvider(freshbase, corpus.reader, lambda: None), Transport()
    )
    store.receive(update(2, "/sources"))
    assert fresh.generate_once() and fresh.send_once()
    assert "Riley Example" in sent[1] and "Synthetic subject" in sent[1]
    assert corpus.first not in sent[1] and not freshbase.calls
