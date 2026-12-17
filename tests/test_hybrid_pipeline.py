"""Actual disposable pgvector/original pipeline with explicitly MOCKED embeddings/Bolt."""
# ruff: noqa: F811 -- imported fixture intentionally injected by pytest name

import json
import os
import shutil
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.chat_evidence import NOT_FOUND, EvidenceProvider
from pao.context import ContextSettings
from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_build import HybridBuilder
from pao.hybrid_reader import HybridRagReader, HybridReadError, HybridSettings
from pao.hybrid_store import HybridError, HybridStore
from pao.schema import connect
from tests.test_hybrid_store import corpus, database  # noqa: F401
from tests.test_retrieval_packet import profile

pytestmark = pytest.mark.integration


class MockEmbedding:
    def __init__(self):
        self.spec = EmbeddingSpec(digest="a" * 64)
        self.documents = 0
        self.queries = 0
        self.closed = False

    def embed_documents(self, texts, *, deadline=None):
        assert deadline is not None
        self.documents += 1
        return [
            tuple(float(i == (0 if "invoice" in text else 1)) for i in range(768)) for text in texts
        ]

    def embed_query(self, question, *, deadline=None):
        assert deadline is not None
        self.queries += 1
        axis = 767 if "absent" in question else 0
        return tuple(float(i == axis) for i in range(768))

    def close(self):
        self.closed = True


def prepare(corpus, database):
    store = HybridStore(corpus.dsn)
    store.initialize()
    provider = MockEmbedding()
    builder = HybridBuilder(store, corpus.reader, provider, provider.spec)
    identity = builder.start(corpus.manifest.inventory_sha256)
    role = database[2]
    with connect(corpus.dsn) as c:
        c.execute(sql.SQL("GRANT USAGE ON SCHEMA pao_hybrid TO {}").format(sql.Identifier(role)))
        c.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA pao_hybrid TO {}").format(
                sql.Identifier(role)
            )
        )
    reader = HybridRagReader(
        corpus.reader,
        HybridStore(corpus.reader._dsn),
        provider,
        HybridSettings(enabled=True, embedding=provider.spec, min_semantic_similarity=0.7),
    )
    return store, provider, builder, identity, reader


def test_synonym_query_uses_scoped_vectors_original_bytes_and_existing_answer_path(
    corpus, database
):
    store, embedder, builder, identity, reader = prepare(corpus, database)
    assert builder.step(identity)["pending_passages"] == 0
    assert builder.finalize(identity)["state"] == "ready"
    assert corpus.reader.search("Was the bill settled?")[1] == []
    snapshot, hits = reader.search("Was the bill settled?")
    assert snapshot == corpus.manifest.inventory_sha256
    assert [h["message_id"] for h in hits] == [corpus.first]
    assert "NOT paid" in hits[0]["text"]
    calls = []
    base = SimpleNamespace(
        context=ContextSettings(resident_context_tokens=16384, interactive=profile()),
        reply=lambda m: (
            calls.append(m)
            or json.dumps(
                {"status": "answered", "answer": "No, USD 25.00 is NOT paid.", "citations": ["C1"]}
            )
        ),
    )
    engine = EvidenceProvider(base, reader, lambda: None)
    result = engine.reply([{"role": "user", "content": "Was the bill settled?"}])
    assert len(calls) == 1 and "NOT paid" in result and corpus.first in result
    assert engine.authorize_delivery(result)
    assert engine.reply([{"role": "user", "content": "Unanswerable absent fact?"}]) == NOT_FOUND
    assert len(calls) == 1
    # No body/text rows cloned into the vector namespace; only derived vectors/mappings.
    with connect(corpus.dsn) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema='pao_hybrid' AND column_name IN ('body','text')"
            ).fetchone()[0]
            == 0
        )
    assert store.stats(identity)["state"] == "ready" and embedder.documents == 1


def test_building_generation_does_not_silently_fall_back_to_keyword_matches(corpus, database):
    store, embedder, builder, identity, reader = prepare(corpus, database)
    builder.step(identity, max_passages=1, max_requests=1)
    assert store.stats(identity)["state"] == "building"
    before = embedder.queries
    with pytest.raises(HybridReadError):
        reader.search("Synthetic invoice")
    assert embedder.queries == before
    with pytest.raises(HybridError):
        builder.finalize(identity)


def test_changed_original_is_rejected_before_any_document_embedding(corpus, database):
    store, embedder, builder, identity, _reader = prepare(corpus, database)
    message = next(m for m in corpus.manifest.messages if m.message_id == corpus.first)
    source = next(s for s in message.sources if s.filename == "body.txt")
    path = corpus.mail.archive / str(source.archive_id) / "files" / source.object_path
    path.write_bytes(b"Synthetic corrupted original")
    with pytest.raises(ValueError):
        builder.step(identity)
    assert embedder.documents == 0 and store.stats(identity)["linked_passages"] == 0


def test_vector_generation_survives_disposable_custom_backup_restore(corpus, database, tmp_path):
    dump_tool, restore_tool = shutil.which("pg_dump"), shutil.which("pg_restore")
    if not dump_tool or not restore_tool:
        if os.environ.get("PAO_REQUIRE_VECTOR") == "1":
            pytest.fail("Required PostgreSQL backup/restore tools unavailable")
        pytest.skip("PostgreSQL client tools unavailable")
    _store, embedder, builder, identity, _reader = prepare(corpus, database)
    builder.step(identity)
    builder.finalize(identity)
    artifact = tmp_path / "synthetic-hybrid.dump"
    dumped = subprocess.run(
        [
            dump_tool,
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(artifact),
            "--dbname",
            corpus.dsn,
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert dumped.returncode == 0, "synthetic custom backup failed"
    admin = os.environ["PAO_TEST_VECTOR_DATABASE_URL"]
    name = "pao_hybrid_restore_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    restored_dsn = make_conninfo(admin, dbname=name)
    try:
        result = subprocess.run(
            [
                restore_tool,
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "--dbname",
                restored_dsn,
                str(artifact),
            ],
            check=False,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 0, "synthetic restore failed"
        restored = HybridStore(restored_dsn)
        assert restored.stats(identity)["state"] == "ready"
        hits = restored.search(
            corpus.mail.scope,
            corpus.manifest.inventory_sha256,
            embedder.spec.fingerprint,
            (1.0,) + (0.0,) * 767,
            limit=1,
        )
        assert hits[0]["message_id"] == corpus.first
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
