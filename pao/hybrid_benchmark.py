"""Finite synthetic-only embedding retrieval benchmark, not Bolt answer evaluation.

Creates/drops only its own child database, reader role and temporary synthetic archive.
CLI output is aggregate-only. No private corpus, transport, model pulls or generation.
"""

import argparse
import hashlib
import json
import re
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import BaseModel, ConfigDict, Field

from pao.chat_config import private_text
from pao.chat_retrieval import RagReader
from pao.corpus import CorpusFile, CorpusInventory
from pao.embedding_provider import EmbeddingSpec, OllamaEmbeddingProvider
from pao.hybrid_eval import run_retrieval_evaluation, synthetic_cases, synthetic_documents
from pao.hybrid_reader import HybridRagReader, HybridSettings
from pao.hybrid_store import HybridStore
from pao.intake_store import CHECKSUM as INTAKE_CHECKSUM
from pao.intake_store import SQL as INTAKE_SQL
from pao.knowledge import Source
from pao.passage_store import PassageStore
from pao.rag_process import process_latest
from pao.rag_views import ViewStore
from pao.schema import connect

ADMIN_NAME = re.compile(r"pao_hybrid_eval_admin_[a-z0-9_]{1,32}")


class HybridBenchmarkError(ValueError):
    """Fixed aggregate-safe error codes only, never exceptions from private inputs."""


class BenchmarkSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    database_url_file: str
    embedding: EmbeddingSpec
    min_semantic_similarity: float = Field(ge=-1, le=1, allow_inf_nan=False)
    max_steps: int = Field(default=10, ge=1, le=100)
    deadline_seconds: int = Field(default=1200, ge=1, le=1800)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _remaining(deadline, maximum):
    remaining = int(deadline - time.monotonic())
    if remaining < 1:
        raise HybridBenchmarkError("hybrid_benchmark_deadline")
    return min(maximum, remaining)


def _seed(dsn, root):
    archive, cache = root / "archive", root / "cache"
    archive.mkdir(mode=0o700)
    cache.mkdir(mode=0o700)
    files, catalog = [], {}
    documents = synthetic_documents()
    if len(documents) != 36 or len(synthetic_cases()) != 42:
        raise HybridBenchmarkError("hybrid_benchmark_fixture_changed")
    for document in documents:
        marker = {
            "schemaVersion": 1,
            "id": document.message_id,
            "sender": "Synthetic Riley <riley@example.test>",
            "receivedUtc": "2027-01-01T12:00:00Z",
            "subject": "Synthetic retrieval benchmark",
            "attachments": [],
        }
        values = {
            "body.txt": document.body.encode(),
            "message.msg": b"synthetic original container " + document.message_id.encode(),
            "complete.json": json.dumps(marker).encode(),
        }
        for name, raw in values.items():
            archive_id = uuid4()
            directory = archive / str(archive_id) / "files" / "objects"
            directory.mkdir(mode=0o700, parents=True)
            target = directory / "0000"
            target.write_bytes(raw)
            target.chmod(0o600)
            source = Source(
                filename=name,
                sha256=_sha(raw),
                size=len(raw),
                archive_id=archive_id,
                object_path="objects/0000",
            )
            item = CorpusFile(
                message_id=document.message_id,
                name=name,
                sha256=source.sha256,
                size=source.size,
                mtime_ns=1,
            )
            files.append(item)
            catalog[item.relative] = source.model_dump(mode="json")
    inventory = CorpusInventory(
        source_root="/synthetic/hybrid-retrieval",
        incomplete_messages=0,
        files=tuple(sorted(files, key=lambda f: f.relative)),
    )
    snapshot = _sha(inventory.model_dump_json().encode())
    scope, scope_sha = uuid4(), "a" * 64
    with connect(dsn) as c:
        c.execute(INTAKE_SQL)
        c.execute("INSERT INTO pao_intake.migrations VALUES(1,%s)", (INTAKE_CHECKSUM,))
        c.execute("INSERT INTO pao_intake.folders VALUES(%s,%s,%s)", (scope, scope_sha, snapshot))
        c.execute(
            "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb)",
            (snapshot, scope, inventory.model_dump_json(), json.dumps(catalog)),
        )
    passages, views = PassageStore(dsn), ViewStore(dsn)
    passages.initialize()
    views.initialize()
    grant = SimpleNamespace(grant_id=scope, scope_sha256=lambda: scope_sha)
    intake = SimpleNamespace(dsn=dsn, archive=archive, grant=lambda: grant)
    if (
        process_latest(intake, views, passages, cache, max_messages=64, deadline_seconds=120)[
            "state"
        ]
        != "current"
    ):
        raise HybridBenchmarkError("hybrid_benchmark_seed_failed")
    return scope, snapshot, archive


class _CountedEmbedder:
    def __init__(self, base, deadline, max_document_requests):
        self.base, self.deadline, self.max_document_requests = base, deadline, max_document_requests
        self.document_requests = self.query_requests = 0
        self.closed = False

    @property
    def spec(self):
        return self.base.spec

    def embed_documents(self, texts, *, deadline=None):
        _remaining(self.deadline, 1800)
        if self.document_requests >= self.max_document_requests:
            raise HybridBenchmarkError("hybrid_benchmark_call_limit")
        self.document_requests += 1
        result = self.base.embed_documents(
            texts, deadline=min(self.deadline, deadline) if deadline is not None else self.deadline
        )
        _remaining(self.deadline, 1800)
        return result

    def embed_query(self, question, *, deadline=None):
        _remaining(self.deadline, 1800)
        if self.query_requests >= 42:
            raise HybridBenchmarkError("hybrid_benchmark_call_limit")
        self.query_requests += 1
        result = self.base.embed_query(
            question,
            deadline=min(self.deadline, deadline) if deadline is not None else self.deadline,
        )
        _remaining(self.deadline, 1800)
        return result

    def close(self):
        if not self.closed:
            self.closed = True
            self.base.close()


def _evaluate(builder, store, lexical, reader, scope, snapshot, spec, settings, deadline):
    candidate = builder.start(snapshot)
    steps = 0
    while (
        store.candidate_info(candidate)["linked_passages"]
        < store.candidate_info(candidate)["expected_passages"]
    ):
        if steps >= settings.max_steps:
            raise HybridBenchmarkError("hybrid_benchmark_step_limit")
        builder.step(
            candidate, max_passages=16, max_requests=8, deadline_seconds=_remaining(deadline, 90)
        )
        steps += 1
    builder.finalize(candidate, deadline_seconds=_remaining(deadline, 300))
    if store.candidate_info(candidate)["state"] != "ready":
        raise HybridBenchmarkError("hybrid_benchmark_incomplete")
    result = run_retrieval_evaluation(
        lexical,
        reader,
        simulated_embeddings=settings.simulated_embeddings,
        deadline_seconds=_remaining(deadline, 1800),
    )
    return result, steps


def _run(settings_path, embedder_factory, simulated_embeddings):
    started = time.monotonic()
    settings = BenchmarkSettings.model_validate_json(private_text(Path(settings_path)))
    if type(simulated_embeddings) is not bool:
        raise HybridBenchmarkError("hybrid_benchmark_settings_invalid")
    if embedder_factory is not None and not simulated_embeddings:
        raise HybridBenchmarkError("hybrid_benchmark_simulation_label_required")
    deadline = started + settings.deadline_seconds
    admin = private_text(Path(settings.database_url_file))
    admin_name = conninfo_to_dict(admin).get("dbname", "")
    if not ADMIN_NAME.fullmatch(admin_name):
        raise HybridBenchmarkError("hybrid_benchmark_disposable_database_required")
    from pao.hybrid_build import HybridBuilder

    suffix = uuid4().hex
    database, role = "pao_hybrid_eval_" + suffix, "pao_hybrid_reader_" + suffix
    password = "synthetic-eval-" + uuid4().hex
    created_db = created_role = False
    embedder = None
    try:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute("SET statement_timeout='15s'")
            if c.execute("SELECT current_database()").fetchone()[0] != admin_name:
                raise HybridBenchmarkError("hybrid_benchmark_disposable_database_required")
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            created_db = True
            c.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
            created_role = True
        dsn = make_conninfo(admin, dbname=database)
        with tempfile.TemporaryDirectory(prefix="pao-hybrid-benchmark-") as temporary:
            root = Path(temporary)
            root.chmod(0o700)
            scope, snapshot, archive = _seed(dsn, root)
            _remaining(deadline, 1800)
            store = HybridStore(dsn)
            store.initialize()
            with connect(dsn) as c:
                for namespace in ("pao_intake", "pao_rag", "pao_passages", "pao_hybrid"):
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
            reader_dsn = make_conninfo(dsn, user=role, password=password)
            lexical = RagReader(reader_dsn, scope, archive)
            embedder = _CountedEmbedder(
                (embedder_factory or OllamaEmbeddingProvider)(settings.embedding),
                deadline,
                settings.max_steps * 8,
            )
            reader = HybridRagReader(
                lexical,
                HybridStore(reader_dsn),
                embedder,
                HybridSettings(
                    enabled=True,
                    embedding=settings.embedding,
                    min_semantic_similarity=settings.min_semantic_similarity,
                ),
            )
            builder = HybridBuilder(store, lexical, embedder, settings.embedding)
            runtime = SimpleNamespace(
                max_steps=settings.max_steps, simulated_embeddings=simulated_embeddings
            )
            result, steps = _evaluate(
                builder,
                store,
                lexical,
                reader,
                scope,
                snapshot,
                settings.embedding,
                runtime,
                deadline,
            )
            result |= {
                "build_steps": steps,
                "embedding_document_requests": embedder.document_requests,
                "embedding_query_requests": embedder.query_requests,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "candidate_ready": True,
            }
    finally:
        try:
            if embedder is not None:
                embedder.close()
        finally:
            with psycopg.connect(admin, autocommit=True) as c:
                c.execute("SET statement_timeout='15s'")
                if created_db:
                    c.execute(
                        sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database))
                    )
                if created_role:
                    c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
    return result | {
        "cleanup_passed": True,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }


def run(settings_path, *, embedder_factory=None, simulated_embeddings=False):
    try:
        return _run(settings_path, embedder_factory, simulated_embeddings)
    except HybridBenchmarkError:
        raise
    except Exception:  # noqa: BLE001 -- private parser/PG/provider/source errors never escape
        raise HybridBenchmarkError("hybrid_benchmark_failed") from None


class _SafeParser(argparse.ArgumentParser):
    def error(self, message):
        raise HybridBenchmarkError("hybrid_benchmark_arguments_invalid")


def main(argv=None):
    try:
        parser = _SafeParser(
            description="Finite synthetic-only hybrid embedding retrieval benchmark"
        )
        parser.add_argument("--settings", required=True, type=Path)
        args = parser.parse_args(argv)
        result = run(args.settings)
        encoded = json.dumps(result, sort_keys=True, allow_nan=False)
    except Exception:  # noqa: BLE001 -- fixed aggregate-only CLI boundary
        print(json.dumps({"code": "hybrid_benchmark_failed", "completed": False}))
        return 1
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
