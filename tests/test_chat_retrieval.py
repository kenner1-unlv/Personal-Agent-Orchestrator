"""Read-only synthetic chat retrieval. No live email, transport, model or network."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
import test_email_extract as email_fixtures
from psycopg import sql

from pao import chat_retrieval as cr
from pao.intake_store import CHECKSUM as INTAKE_CHECKSUM
from pao.intake_store import SQL as INTAKE_SQL
from pao.knowledge import Source
from pao.passage_store import VERSION, PassageStore, passage_id
from pao.rag_process import process_latest
from pao.rag_views import ViewStore
from pao.retrieval import _hit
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


@pytest.fixture
def metadata_reader(monkeypatch):
    """Real reader pipeline with an explicit fake read-only database and body store."""
    body = "Synthetic invoice unpaid, preserve qualification. " * 30
    scope = UUID("00000000-0000-0000-0000-000000000001")
    snapshot, message = "a" * 64, "b" * 64
    source = Source(
        filename="body.txt",
        sha256=hashlib.sha256(body.encode()).hexdigest(),
        size=len(body.encode()),
        archive_id=scope,
        object_path="synthetic/body.txt",
    )
    rows = []
    for start in range(0, 1000, 40):
        end = start + 40
        text = body[start:end]
        rows.append(
            (
                "c" * 64,
                passage_id(message, source.sha256, start, end, text, source=source),
                message,
                start,
                end,
                text,
                source.sha256,
                source.model_dump(mode="json"),
                VERSION,
            )
        )
    state = SimpleNamespace(
        rows=rows,
        reads=[],
        roots=[],
        statements=[],
        checks=[],
        body=body,
        source=source,
        snapshot=snapshot,
    )
    reader = cr.RagReader("synthetic-unused-dsn", scope, Path("synthetic-archive"))
    manifest = SimpleNamespace(
        inventory_sha256=snapshot,
        messages=(SimpleNamespace(message_id=message, sources=(source,)),),
    )
    monkeypatch.setattr(cr, "_capture", lambda *_args, **_kwargs: (manifest, {}))
    monkeypatch.setattr(reader, "assert_current", lambda value: state.checks.append(value))

    def root(path):
        state.roots.append(path)
        return path

    def read(_archive, pointer, budget, **kwargs):
        state.reads.append((pointer, budget.limits, kwargs))
        assert pointer == source and kwargs == {"keep": True, "maximum": 4 * 1024 * 1024}
        return state.body.encode()

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement, parameters=None):
            state.statements.append((statement, parameters))
            if statement.startswith("SELECT f.snapshot_sha256"):
                return SimpleNamespace(
                    fetchone=lambda: (snapshot, cr.view_identity(scope, snapshot))
                )
            if statement.startswith("SELECT count(*)"):
                return SimpleNamespace(fetchone=lambda: (0,))
            if "p.passage_id=ANY" in statement:
                ids, limit = parameters[1:]
                selected = [row for row in state.rows if row[1] in ids][:limit]
            else:
                selected = state.rows[: parameters[-1]] if parameters else []
            return SimpleNamespace(fetchall=lambda: selected)

    monkeypatch.setattr(cr, "connect", lambda _dsn: Connection())
    monkeypatch.setattr(cr, "private_root", root)
    monkeypatch.setattr(cr, "_read_source", read)
    state.reader = reader
    return state


def test_candidate_rank20_is_metadata_only_and_normal_search_stays8(metadata_reader):
    state = metadata_reader
    snapshot, provisional = state.reader.candidate_search("invoice")
    assert snapshot == state.snapshot and len(provisional) == 20
    assert not state.reads and not state.roots
    assert state.checks == [snapshot, snapshot]
    state.checks.clear()
    snapshot, verified = state.reader.search("invoice")
    assert len(verified) == 8 and len(state.reads) == 1
    assert state.checks == [snapshot, snapshot]
    assert any("READ ONLY" in statement for statement, _ in state.statements)
    assert all("FOR UPDATE" not in statement for statement, _ in state.statements)


def test_verify_fused_selection_preserves_order_and_reads_same_body_once(metadata_reader):
    state = metadata_reader
    snapshot, provisional = state.reader.candidate_search("invoice")
    state.checks.clear()
    selected = list(reversed(provisional[:16]))
    verified = state.reader.verify_hits(selected, snapshot)
    assert verified == [_hit(item) for item in selected]
    assert state.checks == [snapshot, snapshot] and len(state.reads) == 1
    limits = state.reads[0][1]
    assert limits.max_files == 16 and limits.max_input_bytes == 32 * 1024 * 1024
    assert limits.deadline_seconds == 15
    assert all("candidate_id" not in item and "view_id" not in item for item in verified)


def test_self_consistent_caller_forgery_not_indexed_is_rejected_before_original_io(metadata_reader):
    state = metadata_reader
    snapshot, provisional = state.reader.candidate_search("invoice")
    forged = dict(provisional[0])
    forged["text"] = "X" * len(forged["text"])
    forged["passage_id"] = passage_id(
        forged["message_id"],
        forged["body_sha256"],
        forged["start"],
        forged["end"],
        forged["text"],
        source=forged["source"],
    )
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_not_indexed"):
        state.reader.verify_hits([forged], snapshot)
    assert not state.reads and not state.roots


def test_self_consistent_indexed_corrupt_text_is_provisional_not_verified(metadata_reader):
    state = metadata_reader
    row = list(state.rows[0])
    row[5] = "X" * len(row[5])
    row[1] = passage_id(row[2], row[6], row[3], row[4], row[5], source=row[7])
    state.rows[0] = tuple(row)
    snapshot, provisional = state.reader.candidate_search("invoice", limit=1)
    assert not state.reads
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_passage_mismatch"):
        state.reader.verify_hits(provisional, snapshot)
    assert len(state.reads) == 1


def test_verify_wrong_snapshot_duplicates_and_hit_limits_fail_closed(metadata_reader):
    state = metadata_reader
    snapshot, provisional = state.reader.candidate_search("invoice")
    for hits, supplied, maximum in (
        (provisional[:1], "d" * 64, 16),
        (provisional[:17], snapshot, 16),
        ([provisional[0]] * 2, snapshot, 16),
        (provisional[:1], snapshot, 17),
    ):
        with pytest.raises(cr.ChatRetrievalError):
            state.reader.verify_hits(hits, supplied, max_hits=maximum)
    assert not state.reads


def test_empty_verification_still_captures_and_rechecks_current_snapshot(metadata_reader):
    state = metadata_reader
    assert state.reader.verify_hits([], state.snapshot) == []
    assert state.checks == [state.snapshot, state.snapshot]
    assert not state.roots and not state.reads


def test_verify_rechecks_currentness_after_original_read(metadata_reader, monkeypatch):
    state = metadata_reader
    snapshot, selected = state.reader.candidate_search("invoice", limit=1)
    state.checks.clear()

    def moving(value):
        state.checks.append(value)
        if state.reads:
            raise cr.ChatRetrievalError("chat_retrieval_snapshot_unavailable")

    monkeypatch.setattr(state.reader, "assert_current", moving)
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_snapshot_unavailable"):
        state.reader.verify_hits(selected, snapshot)
    assert state.checks == [snapshot, snapshot] and len(state.reads) == 1


def test_provisional_source_pointer_must_equal_accepted_catalog(metadata_reader):
    state = metadata_reader
    row = list(state.rows[0])
    row[7] = row[7] | {"object_path": "foreign/body.txt"}
    row[1] = passage_id(row[2], row[6], row[3], row[4], row[5], source=row[7])
    state.rows[0] = tuple(row)
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_source_mismatch"):
        state.reader.candidate_search("invoice", limit=1)
    assert not state.roots and not state.reads


@pytest.mark.parametrize("limit", [0, 21, True])
def test_candidate_limit_bounds_before_database_access(limit):
    reader = cr.RagReader("unused", "00000000-0000-0000-0000-000000000001", "unused")
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_query_invalid"):
        reader.candidate_search("invoice", limit=limit)


@pytest.mark.integration
def test_candidate_no_body_io_but_verify_detects_changed_original(corpus, monkeypatch):
    original_read = cr._read_source

    def no_read(*_args, **_kwargs):
        pytest.fail("candidate search accessed original files")

    monkeypatch.setattr(cr, "_read_source", no_read)
    snapshot, hits = corpus.reader.candidate_search("invoice", limit=20)
    assert hits and hits[0]["message_id"] == corpus.first
    monkeypatch.setattr(cr, "_read_source", original_read)
    corpus.mail.paths[(corpus.first, "body.txt")].write_bytes(b"corrupt")
    assert corpus.reader.candidate_search("invoice")[1]
    with pytest.raises(cr.ChatRetrievalError):
        corpus.reader.verify_hits(hits, snapshot)


@pytest.mark.integration
def test_verify_requires_passage_to_exist_in_current_ready_view(corpus):
    snapshot, hits = corpus.reader.candidate_search("invoice")
    valid = hits[0]
    forged = dict(valid)
    forged["start"], forged["end"], forged["text"] = 0, 9, valid["text"][:9]
    forged["passage_id"] = passage_id(
        forged["message_id"],
        forged["body_sha256"],
        forged["start"],
        forged["end"],
        forged["text"],
        source=forged["source"],
    )
    with pytest.raises(cr.ChatRetrievalError, match="chat_retrieval_not_indexed"):
        corpus.reader.verify_hits([forged], snapshot)
    assert corpus.reader.verify_hits(hits, snapshot) == [_hit(item) for item in hits]
