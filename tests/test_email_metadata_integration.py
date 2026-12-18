"""Disposable PostgreSQL and synthetic archive evidence; no business corpus."""

import json
import os
import time

import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from pao.chat_evidence import EvidenceProvider
from pao.cleanup_trial import TrialLimits, _Budget
from pao.email_metadata import digest, encoded, read_metadata
from pao.email_metadata_store import MetadataStore, identity
from pao.schema import connect
from tests import test_chat_retrieval as retrieval_fixtures
from tests import test_email_extract as email_fixtures
from tests.test_chat_evidence import Base

database = email_fixtures.database
corpus = retrieval_fixtures.corpus


@pytest.fixture
def metadata(corpus):
    store = MetadataStore(corpus.dsn)
    store.initialize()
    deadline = time.monotonic() + 60
    store.start(corpus.mail.scope, corpus.manifest, deadline=deadline)
    budget = _Budget(TrialLimits(max_messages=32, max_files=32, deadline_seconds=60))
    values = [
        read_metadata(corpus.mail.archive, message, budget) for message in corpus.manifest.messages
    ]
    store.put(corpus.mail.scope, corpus.manifest, values, deadline=deadline)
    store.finalize(corpus.mail.scope, corpus.manifest, deadline=deadline)
    with connect(corpus.dsn) as c:
        role = c.execute("SELECT current_user").fetchone()[0]
        reader_role = conninfo_to_dict(corpus.reader._dsn)["user"]
        assert role != reader_role
        c.execute(
            sql.SQL("GRANT USAGE ON SCHEMA pao_email_metadata TO {}").format(
                sql.Identifier(reader_role)
            )
        )
        c.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA pao_email_metadata TO {}").format(
                sql.Identifier(reader_role)
            )
        )
    corpus.reader.metadata_store = MetadataStore(corpus.reader._dsn)
    return corpus, store, values


@pytest.mark.integration
def test_subject_and_sender_terms_find_verified_parent_without_body_match(metadata):
    corpus, _store, _values = metadata
    for query in ("Synthetic subject", "Riley"):
        snapshot, hits = corpus.reader.search(query)
        assert {h["message_id"] for h in hits} == {corpus.first, corpus.second}
        meta = corpus.reader.metadata_for_hits(hits, snapshot)
        assert all(v["sender_text"] == "Riley Example <riley@example.test>" for v in meta.values())
        assert all(v["subject"] == "Synthetic subject" for v in meta.values())
        assert all(v["sent_utc"] is None and v["sent_status"] == "missing" for v in meta.values())


@pytest.mark.integration
@pytest.mark.parametrize(
    "corpus",
    [
        {
            "first": {"sender": address, "subject": "Harbor notice"},
            "second": {
                "sender": "Other person <other@elsewhere.test>",
                "subject": "Different topic",
            },
        }
        for address in ["riley@example.test", "RILEY@example.test", "case.alias+tag@example.test"]
    ],
    indirect=True,
)
def test_exact_address_only_sender_does_not_require_name_in_subject_or_body(metadata):
    corpus, _store, values = metadata
    address = next(v.sender_text for v in values if v.message_id == corpus.first)
    snapshot, hits = corpus.reader.search(address)
    assert [h["message_id"] for h in hits] == [corpus.first]
    facts = corpus.reader.metadata_for_hits(hits, snapshot)
    assert facts[corpus.first]["sender_address"] == address.casefold()
    assert address.casefold() not in hits[0]["text"].casefold()


@pytest.mark.integration
def test_pipeline_metadata_is_untrusted_budgeted_and_footer_deterministic(metadata):
    corpus, _store, _values = metadata
    base = Base()
    provider = EvidenceProvider(base, corpus.reader, lambda: None)
    answer = provider.reply([{"role": "user", "content": "What did Riley say about the invoice?"}])
    assert "\n\nSources:\n" in answer
    assert 'Subject: "Synthetic subject"' in answer
    assert "Sent UTC: unknown" in answer and "Received UTC:" in answer
    prompt = base.calls[0][-1]["content"]
    assert "Received time is NOT sent time" in prompt
    assert "email_metadata" in prompt and "Riley Example" in prompt
    assert provider.authorize_delivery(answer)


@pytest.mark.integration
def test_original_marker_corruption_never_reaches_bolt(metadata):
    corpus, _store, _values = metadata
    corpus.mail.paths[(corpus.first, "complete.json")].write_bytes(b"changed")
    base = Base()
    provider = EvidenceProvider(base, corpus.reader, lambda: None)
    answer = provider.reply([{"role": "user", "content": "What invoice is unpaid?"}])
    assert "Sources:" not in answer and base.calls == []


@pytest.mark.integration
def test_self_consistent_derived_forgery_still_fails_original_metadata_proof(metadata):
    corpus, _store, values = metadata
    original = next(v for v in values if v.message_id == corpus.first)
    forged = original.model_dump(mode="json")
    forged["subject"] = "Forged source title"
    with connect(corpus.dsn) as c:
        c.execute(
            "UPDATE pao_email_metadata.records SET payload=%s::jsonb,payload_sha256=%s WHERE message_id=%s",
            (encoded(forged), digest(forged), corpus.first),
        )
    snapshot, hits = corpus.reader.search("invoice")
    with pytest.raises(ValueError, match="chat_metadata_original_mismatch"):
        corpus.reader.metadata_for_hits(hits, snapshot)


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["building", "missing", "bad_hash", "parent_swap"])
def test_incomplete_or_corrupt_generation_is_not_a_normal_no_match(metadata, kind):
    corpus, _store, _values = metadata
    with connect(corpus.dsn) as c:
        if kind == "building":
            c.execute("UPDATE pao_email_metadata.generations SET state='building'")
        elif kind == "missing":
            c.execute("DELETE FROM pao_email_metadata.records WHERE message_id=%s", (corpus.first,))
        elif kind == "bad_hash":
            c.execute(
                "UPDATE pao_email_metadata.records SET payload_sha256=%s WHERE message_id=%s",
                ("a" * 64, corpus.first),
            )
        else:
            c.execute(
                "UPDATE pao_email_metadata.records SET payload=jsonb_set(payload,'{message_id}',to_jsonb(%s::text)) WHERE message_id=%s",
                (corpus.second, corpus.first),
            )
    with pytest.raises(ValueError):
        corpus.reader.search("unrelatedword")


@pytest.mark.integration
def test_ready_rows_immutable_and_mixed_parent_batch_rolls_back(metadata):
    corpus, store, values = metadata
    deadline = time.monotonic() + 60
    changed = values[0].model_copy(update={"subject": "Different subject"})
    with pytest.raises(ValueError, match="email_metadata_immutable_conflict"):
        store.put(corpus.mail.scope, corpus.manifest, [changed], deadline=deadline)
    _, records = store.ready(corpus.mail.scope, corpus.manifest.inventory_sha256, deadline=deadline)
    assert records[values[0].message_id] == values[0]
    with connect(corpus.dsn) as c:
        c.execute("UPDATE pao_email_metadata.generations SET state='building'")
        c.execute("DELETE FROM pao_email_metadata.records")
    bad = values[1].model_copy(update={"message_id": "f" * 64})
    with pytest.raises(ValueError):
        store.put(corpus.mail.scope, corpus.manifest, [values[0], bad], deadline=deadline)
    with connect(corpus.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_email_metadata.records").fetchone()[0] == 0


@pytest.mark.integration
def test_finalize_refuses_partial_coverage_and_rollback_leaves_building(metadata):
    corpus, store, _values = metadata
    with connect(corpus.dsn) as c:
        c.execute("UPDATE pao_email_metadata.generations SET state='building'")
        c.execute("DELETE FROM pao_email_metadata.records WHERE message_id=%s", (corpus.first,))
    with pytest.raises(ValueError, match="email_metadata_coverage_invalid"):
        store.finalize(corpus.mail.scope, corpus.manifest, deadline=time.monotonic() + 60)
    with connect(corpus.dsn) as c:
        assert c.execute(
            "SELECT state FROM pao_email_metadata.generations WHERE generation_id=%s",
            (identity(corpus.mail.scope, corpus.manifest.inventory_sha256),),
        ).fetchone() == ("building",)


@pytest.mark.integration
def test_finite_operator_steps_resume_and_finalize_without_body_or_vector_changes(
    metadata, tmp_path
):
    from pao.email_metadata_cli import run

    corpus, _store, _values = metadata
    with connect(corpus.dsn) as c:
        c.execute("DELETE FROM pao_email_metadata.records")
        c.execute("DELETE FROM pao_email_metadata.generations")
        before = c.execute("SELECT count(*) FROM pao_passages.passages").fetchone()
    credential = tmp_path / "operator-dsn"
    credential.write_text(corpus.dsn)
    credential.chmod(0o600)
    settings = tmp_path / "metadata.json"
    settings.write_text(
        json.dumps(
            {
                "enabled": True,
                "database_url_file": str(credential),
                "archive_root": str(corpus.mail.archive),
                "scope_id": str(corpus.mail.scope),
                "snapshot_sha256": corpus.manifest.inventory_sha256,
                "max_messages": 1,
            }
        )
    )
    settings.chmod(0o600)
    assert run("initialize", settings)["code"] == "email_metadata_schema_verified"
    assert run("start", settings)["indexed_messages"] == 0
    assert run("step", settings)["indexed_messages"] == 1
    assert run("step", settings)["indexed_messages"] == 2
    assert run("finalize", settings)["state"] == "ready"
    assert run("step", settings)["indexed_messages"] == 2
    with connect(corpus.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_passages.passages").fetchone() == before


@pytest.mark.integration
def test_source_advance_blocks_metadata_publication(metadata):
    corpus, store, _values = metadata
    corpus.mail.add("new-message", "2027-01-03T12:00:00Z", body="New synthetic correspondence.")
    advanced = corpus.mail.manifest()
    catalog = {
        m.message_id + "/" + s.filename: s.model_dump(mode="json")
        for m in advanced.messages
        for s in m.sources
    }
    with connect(corpus.dsn) as c:
        c.execute("UPDATE pao_email_metadata.generations SET state='building'")
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (
                advanced.inventory_sha256,
                corpus.mail.scope,
                advanced.inventory.model_dump_json(),
                json.dumps(catalog),
            ),
        )
        c.execute("UPDATE pao_intake.folders SET snapshot_sha256=%s", (advanced.inventory_sha256,))
    with pytest.raises(ValueError, match="email_metadata_snapshot_stale"):
        store.finalize(corpus.mail.scope, corpus.manifest, deadline=time.monotonic() + 30)
    with connect(corpus.dsn) as c:
        assert c.execute("SELECT state FROM pao_email_metadata.generations").fetchone() == (
            "building",
        )


@pytest.mark.integration
def test_schema_constraint_drift_is_not_adopted(metadata):
    corpus, store, _values = metadata
    with connect(corpus.dsn) as c:
        c.execute(
            "ALTER TABLE pao_email_metadata.generations DROP CONSTRAINT generations_expected_count_check"
        )
        c.execute("ALTER TABLE pao_email_metadata.generations ADD CHECK(expected_count>=0)")
    with pytest.raises(ValueError, match="email_metadata_schema_invalid"):
        store.ready(corpus.mail.scope, corpus.manifest.inventory_sha256)


@pytest.mark.integration
def test_hybrid_semantic_and_metadata_legs_share_original_verified_answer_path(metadata, database):
    if not os.environ.get("PAO_TEST_VECTOR_DATABASE_URL"):
        pytest.skip("Explicit disposable vector database not configured")
    from tests.test_hybrid_pipeline import prepare

    corpus, _metadata_store, _values = metadata
    _store, embedder, builder, key, reader = prepare(corpus, database)
    assert builder.step(key)["pending_passages"] == 0
    assert builder.finalize(key)["state"] == "ready"
    base = Base()
    base.answer = json.dumps(
        {
            "status": "answered",
            "answer": "Riley reported that USD 25.00 is not paid.",
            "citations": ["C1"],
        }
    )
    provider = EvidenceProvider(base, reader, lambda: None)
    reply = provider.reply([{"role": "user", "content": "Was the bill settled?"}])
    assert "Sources:" in reply and 'Sender: "Riley Example <riley@example.test>"' in reply
    assert corpus.first in reply and embedder.queries == 1
    assert provider.authorize_delivery(reply)
    assert reader.metadata_enabled and reader.extra_shutdown_seconds == 150
