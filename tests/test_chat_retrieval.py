"""Read-only synthetic chat retrieval. No live email, transport, model or network."""

import json
from types import SimpleNamespace

import pytest
import test_email_extract as email_fixtures
from psycopg import sql

from pao import chat_retrieval as cr
from pao.intake_store import CHECKSUM as INTAKE_CHECKSUM
from pao.intake_store import SQL as INTAKE_SQL
from pao.passage_store import PassageStore, passage_id
from pao.rag_process import process_latest
from pao.rag_views import ViewStore
from pao.schema import connect

database = email_fixtures.database


@pytest.fixture
def corpus(database, tmp_path):
    dsn, reader, role = database
    mail = email_fixtures.Mail(tmp_path)
    first = mail.add(
        "first", "2027-01-01T12:00:00Z", body="Synthetic invoice USD 25.00 is NOT paid.😀"
    )
    second = mail.add("second", "2027-01-02T12:00:00Z", body="Synthetic delivery tomorrow.")
    manifest = mail.manifest()
    catalog = {
        m.message_id + "/" + s.filename: s.model_dump(mode="json")
        for m in manifest.messages
        for s in m.sources
    }
    scope_sha = "a" * 64
    with connect(dsn) as c:
        c.execute(INTAKE_SQL)
        c.execute("INSERT INTO pao_intake.migrations VALUES(1,%s)", (INTAKE_CHECKSUM,))
        c.execute(
            "INSERT INTO pao_intake.folders VALUES(%s,%s,%s)",
            (mail.scope, scope_sha, manifest.inventory_sha256),
        )
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (
                manifest.inventory_sha256,
                mail.scope,
                manifest.inventory.model_dump_json(),
                json.dumps(catalog),
            ),
        )
    passages, views = PassageStore(dsn), ViewStore(dsn)
    passages.initialize()
    views.initialize()
    grant = SimpleNamespace(grant_id=mail.scope, scope_sha256=lambda: scope_sha)
    store = SimpleNamespace(dsn=dsn, archive=mail.archive, grant=lambda: grant)
    assert process_latest(store, views, passages, mail.cache)["state"] == "current"
    with connect(dsn) as c:
        for namespace in ("pao_intake", "pao_rag", "pao_passages"):
            c.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(namespace), sql.Identifier(role)
                )
            )
            c.execute(
                sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                    sql.Identifier(namespace), sql.Identifier(role)
                )
            )
    return SimpleNamespace(
        dsn=dsn,
        reader=cr.RagReader(reader, mail.scope, mail.archive),
        mail=mail,
        first=first,
        second=second,
        manifest=manifest,
        store=store,
        views=views,
        passages=passages,
    )


@pytest.mark.integration
def test_select_only_reader_current_source_verified_unicode_hits(corpus):
    snapshot, hits = corpus.reader.search("What invoice amount is unpaid?")
    assert snapshot == corpus.manifest.inventory_sha256
    assert len(hits) == 1 and hits[0]["message_id"] == corpus.first
    assert "USD 25.00 is NOT paid.😀" in hits[0]["text"]
    corpus.reader.assert_current(snapshot)
    assert corpus.reader.search("unrelatedword")[1] == []
    assert corpus.reader.search("what is the")[1] == []


@pytest.mark.integration
def test_changed_snapshot_excludes_obsolete_passage_before_ranking(corpus):
    corpus.mail.add("first", "2027-01-01T12:00:00Z", body="Corrected synthetic invoice USD 88.00.")
    manifest = corpus.mail.manifest()
    catalog = {
        m.message_id + "/" + s.filename: s.model_dump(mode="json")
        for m in manifest.messages
        for s in m.sources
    }
    with connect(corpus.dsn) as c:
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (
                manifest.inventory_sha256,
                corpus.mail.scope,
                manifest.inventory.model_dump_json(),
                json.dumps(catalog),
            ),
        )
        c.execute("UPDATE pao_intake.folders SET snapshot_sha256=%s", (manifest.inventory_sha256,))
    assert (
        process_latest(corpus.store, corpus.views, corpus.passages, corpus.mail.cache)["state"]
        == "current"
    )
    assert corpus.reader.search("25.00")[1] == []
    snapshot, hits = corpus.reader.search("88.00")
    assert snapshot == manifest.inventory_sha256
    assert len(hits) == 1 and "88.00" in hits[0]["text"]


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind", ["body", "passage", "source", "missing_passage", "missing_member", "building"]
)
def test_corruption_or_incomplete_corpus_never_becomes_normal_answer(corpus, kind):
    with connect(corpus.dsn) as c:
        if kind == "body":
            corpus.mail.paths[(corpus.first, "body.txt")].write_bytes(b"corrupt")
        elif kind == "passage":
            c.execute(
                "UPDATE pao_passages.passages SET body='corrupt' WHERE message_id=%s",
                (corpus.first,),
            )
        elif kind == "source":
            c.execute(
                "UPDATE pao_passages.messages SET source=jsonb_set(source,'{object_path}', '\"objects/9999\"') WHERE message_id=%s",
                (corpus.first,),
            )
        elif kind == "missing_passage":
            c.execute("DELETE FROM pao_passages.passages WHERE message_id=%s", (corpus.first,))
        elif kind == "missing_member":
            c.execute("DELETE FROM pao_rag.members WHERE message_id=%s", (corpus.first,))
        elif kind == "building":
            c.execute("UPDATE pao_passages.candidates SET state='building'")
    with pytest.raises(cr.ChatRetrievalError):
        corpus.reader.search("invoice")


@pytest.mark.integration
def test_self_consistent_forged_passage_still_must_match_original_bytes(corpus):
    with connect(corpus.dsn) as c:
        candidate, mid, body_sha, source, start, end, body = c.execute(
            "SELECT p.candidate_id,p.message_id,m.body_sha256,m.source,p.start_offset,p.end_offset,p.body FROM pao_passages.passages p JOIN pao_passages.messages m USING(candidate_id,message_id) WHERE p.message_id=%s",
            (corpus.first,),
        ).fetchone()
        forged = body.replace("25.00", "99.00")
        identity = passage_id(mid, body_sha, start, end, forged, source=source)
        c.execute(
            "UPDATE pao_passages.passages SET body=%s,passage_id=%s WHERE candidate_id=%s AND message_id=%s",
            (forged, identity, candidate, mid),
        )
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_passage_mismatch"):
        corpus.reader.search("invoice")


@pytest.mark.integration
def test_final_current_recheck_blocks_concurrent_snapshot_movement(corpus, monkeypatch):
    original = corpus.reader.assert_current
    calls = []

    def moving(snapshot):
        calls.append(snapshot)
        if len(calls) > 1:
            raise cr.ChatRetrievalError("chat_retrieval_snapshot_unavailable")
        original(snapshot)

    monkeypatch.setattr(corpus.reader, "assert_current", moving)
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_snapshot_unavailable"):
        corpus.reader.search("invoice")
    assert len(calls) == 2


@pytest.mark.parametrize(
    "query,limit",
    [
        ("", 8),
        ("\x00", 8),
        ("x" * 1025, 8),
        (" ".join("term" + str(i) for i in range(33)), 8),
        ("invoice", 9),
        ("invoice", True),
        ("\ud800", 8),
    ],
)
def test_query_bounds_are_validated_before_database_or_filesystem(query, limit):
    reader = cr.RagReader("unused", "00000000-0000-0000-0000-000000000001", "/unused")
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_query_invalid"):
        reader.search(query, limit)


def test_question_keywords_are_literal_bounded_or_terms():
    assert cr._expression("What is the invoice invoice amount?", 8) == '"invoice" OR "amount"'
    assert (
        cr._expression("invoice'); DROP TABLE x;--", 8) == '"invoice" OR "drop" OR "table" OR "x"'
    )
