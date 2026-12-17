"""Synthetic orchestration/mocked embeddings; no live or private model/corpus access."""

import json
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao import hybrid_benchmark as bench
from pao.embedding_provider import EmbeddingSpec


def settings(**updates):
    value = {
        "database_url_file": "/synthetic/database-url",
        "embedding": {"digest": "a" * 64},
        "min_semantic_similarity": 0.7,
        "max_steps": 10,
        "deadline_seconds": 1200,
    }
    return value | updates


@pytest.mark.parametrize(
    "updates",
    [
        {"max_steps": 0},
        {"max_steps": 101},
        {"max_steps": True},
        {"deadline_seconds": 1801},
        {"min_semantic_similarity": float("nan")},
        {"min_semantic_similarity": 1.1},
    ],
)
def test_settings_bounds_and_mandatory_threshold(updates):
    with pytest.raises(ValueError):
        bench.BenchmarkSettings.model_validate_json(json.dumps(settings(**updates)))


def test_missing_threshold_never_silently_defaults():
    value = settings()
    del value["min_semantic_similarity"]
    with pytest.raises(ValueError):
        bench.BenchmarkSettings.model_validate_json(json.dumps(value))


class Embedder:
    def __init__(self, spec, *, fail=False):
        self.spec = spec
        self.fail = fail
        self.close_calls = 0
        self.calls = 0

    def embed_documents(self, texts, *, deadline=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("synthetic private vector or provider exception")
        return [(1.0,) + (0.0,) * (self.spec.dimensions - 1) for _text in texts]

    def embed_query(self, _question, *, deadline=None):
        self.calls += 1
        return (1.0,) + (0.0,) * (self.spec.dimensions - 1)

    def close(self):
        self.close_calls += 1


def test_counted_embedder_enforces_finite_requests_and_single_close():
    base = Embedder(EmbeddingSpec(digest="a" * 64))
    counted = bench._CountedEmbedder(base, time.monotonic() + 60, 1)
    assert len(counted.embed_documents(["Synthetic"])) == 1
    with pytest.raises(bench.HybridBenchmarkError, match="call_limit"):
        counted.embed_documents(["Synthetic"])
    for _i in range(42):
        counted.embed_query("Synthetic")
    with pytest.raises(bench.HybridBenchmarkError, match="call_limit"):
        counted.embed_query("Synthetic")
    counted.close()
    counted.close()
    assert base.close_calls == 1
    assert base.calls == 43


def test_deadline_blocks_admission_before_provider_call():
    base = Embedder(EmbeddingSpec(digest="a" * 64))
    counted = bench._CountedEmbedder(base, time.monotonic() - 1, 1)
    with pytest.raises(bench.HybridBenchmarkError, match="deadline"):
        counted.embed_query("Synthetic")
    assert base.calls == 0


def test_foreign_database_rejected_before_sql(monkeypatch):
    monkeypatch.setattr(
        bench,
        "private_text",
        lambda path: (
            json.dumps(settings())
            if path.as_posix() == "/synthetic/settings"
            else "dbname=production"
        ),
    )
    monkeypatch.setattr(
        psycopg, "connect", lambda *_args, **_kwargs: pytest.fail("SQL must not run")
    )
    with pytest.raises(bench.HybridBenchmarkError, match="disposable_database_required"):
        bench.run("/synthetic/settings")


def test_custom_factory_requires_explicit_simulation_label(monkeypatch):
    monkeypatch.setattr(bench, "private_text", lambda _path: json.dumps(settings()))
    with pytest.raises(bench.HybridBenchmarkError, match="simulation_label_required"):
        bench.run("/synthetic/settings", embedder_factory=Embedder)


def test_finite_steps_and_aggregate_report_only(monkeypatch):
    state = {"linked_passages": 0, "expected_passages": 20, "state": "building"}

    class Store:
        def candidate_info(self, _id):
            return dict(state)

    class Builder:
        def start(self, _snapshot):
            return "a" * 64

        def step(self, _id, **kwargs):
            assert kwargs["max_passages"] == 16 and kwargs["max_requests"] == 8
            state["linked_passages"] = min(20, state["linked_passages"] + 16)

        def finalize(self, _id, **kwargs):
            state["state"] = "ready"

    monkeypatch.setattr(
        bench,
        "run_retrieval_evaluation",
        lambda *_args, **kwargs: {
            "simulated_embeddings": kwargs["simulated_embeddings"],
            "actual_model_quality": "not_measured",
        },
    )
    result, steps = bench._evaluate(
        Builder(),
        Store(),
        None,
        None,
        None,
        "b" * 64,
        None,
        SimpleNamespace(max_steps=2, simulated_embeddings=True),
        time.monotonic() + 60,
    )
    assert steps == 2 and result == {
        "simulated_embeddings": True,
        "actual_model_quality": "not_measured",
    }
    state["linked_passages"] = 0
    with pytest.raises(bench.HybridBenchmarkError, match="step_limit"):
        bench._evaluate(
            Builder(),
            Store(),
            None,
            None,
            None,
            "b" * 64,
            None,
            SimpleNamespace(max_steps=1, simulated_embeddings=True),
            time.monotonic() + 60,
        )


def test_cli_errors_never_echo_private_settings_or_exception(monkeypatch, capsys):
    def failed(*_args, **_kwargs):
        raise RuntimeError("synthetic private query DSN vector path")

    monkeypatch.setattr(bench, "run", failed)
    assert bench.main(["--settings", "/private/synthetic"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "code": "hybrid_benchmark_failed",
        "completed": False,
    }
    assert bench.main(["--private-unknown", "sensitive"]) == 1
    output = capsys.readouterr()
    assert "sensitive" not in output.out + output.err


@pytest.mark.integration
@pytest.mark.parametrize("fail", [False, True])
def test_disposable_real_pgvector_pipeline_cleanup_and_simulated_metrics(tmp_path, fail):
    admin = os.environ.get("PAO_TEST_VECTOR_DATABASE_URL")
    if not admin:
        pytest.skip("Explicit disposable pgvector database not configured")
    name = "pao_hybrid_eval_admin_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        dsn_file = tmp_path / "database-url"
        dsn_file.write_text(make_conninfo(admin, dbname=name))
        dsn_file.chmod(0o600)
        setting_file = tmp_path / "settings.json"
        setting_file.write_text(json.dumps(settings(database_url_file=str(dsn_file))))
        setting_file.chmod(0o600)
        bases = []

        def factory(spec):
            bases.append(Embedder(spec, fail=fail))
            return bases[-1]

        with psycopg.connect(admin) as c:
            databases = c.execute("SELECT datname FROM pg_database ORDER BY datname").fetchall()
            roles = c.execute("SELECT rolname FROM pg_roles ORDER BY rolname").fetchall()
        if fail:
            with pytest.raises(bench.HybridBenchmarkError):
                bench.run(setting_file, embedder_factory=factory, simulated_embeddings=True)
        else:
            result = bench.run(setting_file, embedder_factory=factory, simulated_embeddings=True)
            assert result["simulated_embeddings"] is True
            assert result["actual_model_quality"] == "not_measured"
            assert result["cleanup_passed"] and result["candidate_ready"]
            assert result["lexical"]["overall"]["answerable_cases"] == 36
            assert result["hybrid"]["overall"]["absent_cases"] == 6
            assert result["embedding_query_requests"] == 42
        assert len(bases) == 1 and bases[0].close_calls == 1
        with psycopg.connect(admin) as c:
            assert (
                c.execute("SELECT datname FROM pg_database ORDER BY datname").fetchall()
                == databases
            )
            assert c.execute("SELECT rolname FROM pg_roles ORDER BY rolname").fetchall() == roles
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
