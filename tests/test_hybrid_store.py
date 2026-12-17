"""Synthetic exact pgvector candidate tests; explicitly disposable vector DB only."""

import hashlib
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
import test_chat_retrieval as chat_fixtures
import test_email_extract as email_fixtures

from pao import email_extract as ee
from pao import hybrid_store as hs
from pao.corpus import CorpusInventory
from pao.hybrid_store import HybridConflict, HybridError, HybridStore, embedding_key
from pao.rag_process import process_latest
from pao.schema import connect

SPEC = "b" * 64
corpus = chat_fixtures.corpus


@pytest.fixture
def database(monkeypatch):
    admin = os.environ.get("PAO_TEST_VECTOR_DATABASE_URL")
    if not admin:
        if os.environ.get("PAO_REQUIRE_VECTOR") == "1":
            pytest.fail("Required disposable vector PostgreSQL configuration is missing")
        pytest.skip("Explicit disposable pgvector database not configured")
    monkeypatch.setenv("PAO_TEST_DATABASE_URL", admin)
    yield from email_fixtures.database.__wrapped__()


@pytest.fixture
def hybrid(corpus):
    store = HybridStore(corpus.dsn)
    store.initialize()
    hits = store.all_passages(corpus.mail.scope, corpus.manifest.inventory_sha256)
    candidate = store.start_candidate(
        corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, hits, dimensions=3
    )
    return corpus, store, hits, candidate


def add(store, candidate, hit, vector=(1.0, 0.0, 0.0), *, split=False):
    text = hit["text"]
    ranges = [(0, len(text))] if not split else [(0, len(text) // 2), (len(text) // 2, len(text))]
    units = []
    for start, end in ranges:
        window = text[start:end]
        key = embedding_key(window, SPEC)
        store.put_embedding(key, vector, SPEC)
        units.append({"start": start, "end": end, "text": window, "content_key": key})
    store.link_passage(candidate, hit, units)
    return units


@pytest.mark.integration
def test_exact_cosine_complete_readonly_role_and_dedup_windows(hybrid):
    corpus, store, hits, candidate = hybrid
    invoice = next(h for h in hits if h["message_id"] == corpus.first)
    delivery = next(h for h in hits if h["message_id"] == corpus.second)
    add(store, candidate, invoice, split=True)
    add(store, candidate, delivery, (0.0, 1.0, 0.0))
    store.complete_candidate(candidate)
    assert store.stats(candidate)["state"] == "ready"
    assert store.pending_passages(candidate, limit=1) == ()
    with connect(corpus.dsn) as c:
        role = c.execute(
            "SELECT rolname FROM pg_roles WHERE rolname LIKE 'pao_reader_%'"
        ).fetchone()[0]
        from psycopg import sql

        c.execute(sql.SQL("GRANT USAGE ON SCHEMA pao_hybrid TO {}").format(sql.Identifier(role)))
        c.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA pao_hybrid TO {}").format(
                sql.Identifier(role)
            )
        )
    reader = HybridStore(corpus.reader._dsn)
    results = reader.search(
        corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1.0, 0.0, 0.0), limit=20
    )
    assert len(results) == 2 and results[0]["message_id"] == corpus.first
    assert results[0]["semantic_score"] == pytest.approx(1)
    assert results[1]["semantic_score"] == pytest.approx(0)
    assert len({h["passage_id"] for h in results}) == 2


@pytest.mark.integration
def test_partial_resume_exact_retries_and_conflicts(hybrid):
    corpus, store, hits, candidate = hybrid
    units = add(store, candidate, hits[0])
    assert store.link_passage(candidate, hits[0], units) is False
    assert store.put_embedding(units[0]["content_key"], (1, 0, 0), SPEC) is False
    with pytest.raises(HybridConflict, match="embedding_conflict"):
        store.put_embedding(units[0]["content_key"], (0, 1, 0), SPEC)
    with pytest.raises(HybridError):
        store.complete_candidate(candidate)
    assert store.stats(candidate)["state"] == "building"
    with pytest.raises(HybridError, match="candidate_incomplete"):
        store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0))
    assert len(store.pending_passages(candidate, limit=1)) == 1
    add(store, candidate, hits[1])
    store.complete_candidate(candidate)
    assert (
        store.start_candidate(
            corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, hits, dimensions=3
        )
        == candidate
    )


@pytest.mark.integration
def test_expected_subset_or_dimensions_mismatch_rejected(hybrid):
    corpus, store, hits, _candidate = hybrid
    with pytest.raises(HybridError, match="expected_mismatch"):
        store.start_candidate(
            corpus.mail.scope, corpus.manifest.inventory_sha256, "c" * 64, hits[:1], dimensions=3
        )
    with pytest.raises(HybridConflict, match="dimensions_conflict"):
        store.start_candidate(
            corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, hits, dimensions=2
        )


@pytest.mark.integration
def test_window_gaps_overlap_and_wrong_source_fail(hybrid):
    _corpus, store, hits, candidate = hybrid
    hit = hits[0]
    units = add(store, candidate, hit, split=True)
    wrong = [dict(u) for u in units]
    wrong[1]["start"] -= 1
    with pytest.raises(HybridError, match="windows_invalid"):
        store.link_passage(candidate, hit, wrong)
    fake = dict(hit, source=hit["source"] | {"object_path": "objects/9999"})
    with pytest.raises(ValueError):
        store.link_passage(candidate, fake, units)


@pytest.mark.integration
@pytest.mark.parametrize("corruption", ["window_delete", "passage_delete", "vector", "schema"])
def test_post_ready_corruption_failclosed(hybrid, corruption):
    corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit, split=True)
    store.complete_candidate(candidate)
    with connect(corpus.dsn) as c:
        if corruption == "window_delete":
            c.execute(
                "DELETE FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s AND ordinal=0",
                (candidate, hits[0]["passage_id"]),
            )
        elif corruption == "passage_delete":
            c.execute(
                "DELETE FROM pao_hybrid.windows WHERE candidate_id=%s AND passage_id=%s",
                (candidate, hits[0]["passage_id"]),
            )
            c.execute(
                "DELETE FROM pao_hybrid.passages WHERE candidate_id=%s AND passage_id=%s",
                (candidate, hits[0]["passage_id"]),
            )
        elif corruption == "vector":
            c.execute("UPDATE pao_hybrid.content SET embedding='[0,1,0]'::vector")
        else:
            c.execute("ALTER TABLE pao_hybrid.windows ADD COLUMN drift text")
    with pytest.raises(HybridError):
        store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0))


@pytest.mark.integration
def test_concurrent_embedding_retry_and_deadline_rollback(hybrid):
    _corpus, store, hits, candidate = hybrid
    key = embedding_key(hits[0]["text"], SPEC)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _i: store.put_embedding(key, (1, 0, 0), SPEC), range(2))) == [
            False,
            True,
        ]
    for hit in hits:
        add(store, candidate, hit)
    with pytest.raises(HybridError, match="deadline"):
        store.complete_candidate(candidate, deadline=-1)
    assert store.stats(candidate)["state"] == "building"


@pytest.mark.parametrize(
    "vector", [(), (0, 0, 0), (True, 0, 1), (math.nan, 0, 1), (math.inf, 1, 0), (1e100, 0, 0)]
)
def test_vector_validation_rejects_before_database(vector):
    with pytest.raises(HybridError, match="vector_invalid"):
        HybridStore("unused").put_embedding("a" * 64, vector, SPEC)


def test_embedding_identity_binds_input_and_spec():
    assert embedding_key("Synthetic", SPEC) == embedding_key("Synthetic", SPEC)
    assert embedding_key("Synthetic", SPEC) != embedding_key("Synthetic!", SPEC)
    assert embedding_key("Synthetic", SPEC) != embedding_key("Synthetic", "c" * 64)


def publish(corpus, manifest):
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


@pytest.mark.integration
def test_changed_generation_stale_refusal_and_content_reuse(hybrid):
    corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit)
    store.complete_candidate(candidate)
    corpus.mail.add("first", "2027-01-01T12:00:00Z", body="Corrected synthetic invoice USD 88.00.")
    current = corpus.mail.manifest()
    publish(corpus, current)
    with pytest.raises(HybridError, match="snapshot_stale"):
        store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0))
    updated = store.all_passages(corpus.mail.scope, current.inventory_sha256)
    next_candidate = store.start_candidate(
        corpus.mail.scope, current.inventory_sha256, SPEC, updated, dimensions=3
    )
    for hit in updated:
        add(store, next_candidate, hit)
    store.complete_candidate(next_candidate)
    result = store.search(corpus.mail.scope, current.inventory_sha256, SPEC, (1, 0, 0), limit=1)
    assert len(result) == 1
    assert all(
        "25.00" not in h["text"]
        for h in store.search(corpus.mail.scope, current.inventory_sha256, SPEC, (1, 0, 0))
    )
    with connect(corpus.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_hybrid.content").fetchone()[0] == 3


@pytest.mark.integration
def test_empty_current_generation_is_explicitly_complete_not_unknown(hybrid):
    corpus, store, _hits, _candidate = hybrid
    corpus.mail.groups.clear()
    manifest = corpus.mail.manifest()
    assert isinstance(manifest.inventory, CorpusInventory)
    publish(corpus, manifest)
    candidate = store.start_candidate(
        corpus.mail.scope, manifest.inventory_sha256, SPEC, (), dimensions=3
    )
    store.complete_candidate(candidate)
    assert store.search(corpus.mail.scope, manifest.inventory_sha256, SPEC, (1, 0, 0)) == []


@pytest.mark.integration
def test_valid_corruption_outside_top_limit_still_blocks_before_ranking(hybrid):
    corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit)
    store.complete_candidate(candidate)
    with connect(corpus.dsn) as c:
        # Valid nonzero/dimension vector, but corrupt binary hash; should not be
        # hidden merely because this row ranks below a requested top-one result.
        key = embedding_key(hits[1]["text"], SPEC)
        c.execute(
            "UPDATE pao_hybrid.content SET embedding='[-1,0,0]'::vector WHERE content_key=%s",
            (key,),
        )
    with pytest.raises(HybridError, match="embedding_invalid"):
        store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0), limit=1)


@pytest.mark.integration
@pytest.mark.parametrize("corruption", ["valid_content_swap", "range", "ordinal", "eligibility"])
def test_every_mapping_certificate_checked_before_top_limit(hybrid, corruption):
    corpus, store, hits, candidate = hybrid
    units = add(store, candidate, hits[0], (1, 0, 0))
    add(store, candidate, hits[1], (0, 1, 0))
    store.complete_candidate(candidate)
    replacement = embedding_key("Synthetic unrelated valid embedding", SPEC)
    store.put_embedding(replacement, (-1, 0, 0), SPEC)
    with connect(corpus.dsn) as c:
        if corruption == "valid_content_swap":
            c.execute(
                "UPDATE pao_hybrid.windows SET content_key=%s WHERE candidate_id=%s AND passage_id=%s",
                (replacement, candidate, hits[0]["passage_id"]),
            )
        elif corruption == "range":
            c.execute(
                "UPDATE pao_hybrid.windows SET start_offset=start_offset+1 WHERE candidate_id=%s AND passage_id=%s",
                (candidate, hits[0]["passage_id"]),
            )
        elif corruption == "ordinal":
            c.execute(
                "UPDATE pao_hybrid.windows SET ordinal=ordinal+9 WHERE candidate_id=%s AND passage_id=%s",
                (candidate, hits[0]["passage_id"]),
            )
        else:
            c.execute(
                "UPDATE pao_hybrid.windows SET eligible=NOT eligible WHERE candidate_id=%s AND passage_id=%s",
                (candidate, hits[0]["passage_id"]),
            )
    assert units
    with pytest.raises(HybridError, match="candidate_incomplete"):
        store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0), limit=1)


@pytest.mark.integration
def test_blank_units_preserve_coverage_but_never_win_max_or_top_limit(hybrid):
    corpus, store, _hits, _candidate = hybrid
    first = corpus.mail.add(
        "first", "2027-01-01T12:00:00Z", body=" \u2003\t\nFactual synthetic text."
    )
    blank = corpus.mail.add("blank-only", "2027-01-03T12:00:00Z", body=" \u2003\t\n")
    current = corpus.mail.manifest()
    publish(corpus, current)
    hits = store.all_passages(corpus.mail.scope, current.inventory_sha256)
    candidate = store.start_candidate(
        corpus.mail.scope, current.inventory_sha256, SPEC, hits, dimensions=3
    )
    for hit in hits:
        if hit["message_id"] == first:
            units = []
            for start, end, vector in ((0, 4, (1, 0, 0)), (4, len(hit["text"]), (0, 1, 0))):
                text = hit["text"][start:end]
                key = embedding_key(text, SPEC)
                store.put_embedding(key, vector, SPEC)
                units.append({"start": start, "end": end, "text": text, "content_key": key})
            store.link_passage(candidate, hit, units)
        elif hit["message_id"] == blank:
            add(store, candidate, hit, (1, 0, 0))
        else:
            add(store, candidate, hit, (0.6, 0.8, 0))
    store.complete_candidate(candidate)
    assert store.stats(candidate)["linked_passages"] == 3
    result = store.search(corpus.mail.scope, current.inventory_sha256, SPEC, (1, 0, 0), limit=1)
    assert len(result) == 1 and result[0]["message_id"] == corpus.second
    all_hits = store.search(corpus.mail.scope, current.inventory_sha256, SPEC, (1, 0, 0))
    assert {h["message_id"] for h in all_hits} == {first, corpus.second}
    mixed = next(h for h in all_hits if h["message_id"] == first)
    assert mixed["semantic_score"] == pytest.approx(0)


@pytest.mark.integration
@pytest.mark.parametrize("phase", ["start", "complete"])
def test_heavy_candidate_work_never_blocks_raw_intake_checkpoint(hybrid, monkeypatch, phase):
    corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit)
    paused, release = Event(), Event()
    target = "_actual_hits" if phase == "start" else "_windows"
    original = getattr(store, target)

    def wait(*args, **kwargs):
        result = original(*args, **kwargs)
        paused.set()
        assert release.wait(timeout=5)
        return result

    monkeypatch.setattr(store, target, wait)

    def work():
        if phase == "start":
            return store.start_candidate(
                corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, hits, dimensions=3
            )
        return store.complete_candidate(candidate)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(work)
        try:
            assert paused.wait(timeout=5)
            changed = corpus.manifest.inventory.model_copy(update={"incomplete_messages": 1})
            digest = hashlib.sha256(changed.model_dump_json().encode()).hexdigest()
            with connect(corpus.dsn) as c:
                c.execute("SET LOCAL lock_timeout='1s'")
                c.execute(
                    "INSERT INTO pao_intake.snapshots SELECT %s,grant_id,%s::jsonb,sources FROM pao_intake.snapshots WHERE grant_id=%s AND sha256=%s",
                    (
                        digest,
                        changed.model_dump_json(),
                        corpus.mail.scope,
                        corpus.manifest.inventory_sha256,
                    ),
                )
                c.execute(
                    "UPDATE pao_intake.folders SET snapshot_sha256=%s WHERE grant_id=%s",
                    (digest, corpus.mail.scope),
                )
        finally:
            release.set()
        with pytest.raises(HybridError, match="snapshot_stale"):
            future.result(timeout=5)
    with connect(corpus.dsn) as c:
        assert (
            c.execute(
                "SELECT state FROM pao_hybrid.candidates WHERE candidate_id=%s", (candidate,)
            ).fetchone()[0]
            == "building"
        )


@pytest.mark.integration
def test_deadline_after_ready_update_rolls_back_publication(hybrid, monkeypatch):
    _corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit)
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    observed = []
    execute = hs._BudgetConnection.execute

    def expires(connection, statement, parameters=None):
        result = execute(connection, statement, parameters)
        if statement.startswith("UPDATE pao_hybrid.candidates SET state='ready'"):
            observed.append(True)
            clock[0] = 1011.0
        return result

    monkeypatch.setattr(hs._BudgetConnection, "execute", expires)
    with pytest.raises(HybridError, match="deadline"):
        store.complete_candidate(candidate, deadline=1010.0)
    assert observed == [True]
    assert store.stats(candidate)["state"] == "building"


def test_remaining_sql_timeout_shrinks_against_one_absolute_deadline(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(hs, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    timeouts = []

    class Connection:
        def execute(self, statement, parameters=None):
            if "set_config" in statement:
                timeouts.append(int(parameters[0][:-2]))
            else:
                clock[0] += 0.4
            return SimpleNamespace()

    bounded = hs._BudgetConnection(Connection(), 1001.0)
    bounded.execute("WORK")
    bounded.execute("WORK")
    with pytest.raises(HybridError, match="deadline"):
        bounded.execute("WORK")
    assert 990 <= timeouts[0] <= 1000
    assert 590 <= timeouts[1] <= 600
    assert 190 <= timeouts[2] <= 200


def test_each_window_charges_the_same_absolute_deadline(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(hs, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    units = [
        {"start": i, "end": i + 1, "text": text, "content_key": embedding_key(text, SPEC)}
        for i, text in enumerate("ab")
    ]
    calls = []

    class Connection:
        def execute(self, _statement, parameters=None):
            if "set_config" in _statement:
                return SimpleNamespace()
            calls.append(parameters)
            clock[0] += 0.6
            return SimpleNamespace(
                fetchone=lambda: (SPEC, 3, "[1,0,0]", hs._vector_hash((1.0, 0.0, 0.0)))
            )

    with pytest.raises(HybridError, match="deadline"):
        HybridStore("unused")._windows(
            Connection(), "a" * 64, {"text": "ab"}, units, SPEC, 3, deadline=1001.0
        )
    assert len(calls) == 2


@pytest.mark.integration
def test_search_deadline_expiring_during_selected_validation_returns_no_results(
    hybrid, monkeypatch
):
    corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit)
    store.complete_candidate(candidate)
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    original = store._windows

    def expire(*args, **kwargs):
        clock[0] = 1011.0
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_windows", expire)
    with pytest.raises(HybridError, match="deadline"):
        store.search(
            corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0), deadline=1010.0
        )
    assert store.stats(candidate)["state"] == "ready"


@pytest.mark.integration
def test_search_checks_deadline_immediately_after_metadata_capture(hybrid, monkeypatch):
    corpus, store, _hits, _candidate = hybrid
    clock = [1000.0]
    monkeypatch.setattr(hs, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    def capture(*_args, **_kwargs):
        clock[0] = 1011.0
        return corpus.manifest, {}

    monkeypatch.setattr(hs, "_capture", capture)
    with pytest.raises(HybridError, match="deadline"):
        store.search(
            corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0), deadline=1010.0
        )


@pytest.mark.integration
def test_finalizer_shares_deadline_through_stats_capture_and_each_slow_window(hybrid, monkeypatch):
    _corpus, store, hits, candidate = hybrid
    for hit in hits:
        add(store, candidate, hit, split=True)
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    seen = {"stats": [], "capture": [], "windows": [], "timeouts": []}
    stats, capture, windows = store.stats, hs._capture, store._windows

    def info(*args, **kwargs):
        seen["stats"].append(kwargs.get("deadline"))
        return stats(*args, **kwargs)

    def catalog(*args, **kwargs):
        seen["capture"].append(kwargs.get("deadline"))
        return capture(*args, **kwargs)

    def units(*args, **kwargs):
        seen["windows"].append(kwargs.get("deadline"))
        return windows(*args, **kwargs)

    monkeypatch.setattr(store, "stats", info)
    monkeypatch.setattr(hs, "_capture", catalog)
    monkeypatch.setattr(store, "_windows", units)
    execute = hs._BudgetConnection.execute

    def slow(connection, statement, parameters=None):
        result = execute(connection, statement, parameters)
        if statement.startswith("SELECT spec_fingerprint,dimensions,embedding::text,vector_sha256"):
            configured = connection.connection.execute("SHOW statement_timeout").fetchone()[0]
            milliseconds = (
                float(configured[:-2])
                if configured.endswith("ms")
                else float(configured[:-1]) * 1000
            )
            seen["timeouts"].append(milliseconds)
            clock[0] += 0.6
        return result

    monkeypatch.setattr(hs._BudgetConnection, "execute", slow)
    with pytest.raises(HybridError, match="deadline"):
        store.complete_candidate(candidate, deadline=1001.0)
    assert seen["stats"] == [1001.0]
    assert seen["capture"] == [1001.0]
    assert seen["windows"] == [1001.0]
    assert seen["timeouts"][0] == 1000
    assert 390 <= seen["timeouts"][1] <= 400
    assert stats(candidate)["state"] == "building"


@pytest.mark.integration
@pytest.mark.parametrize("phase", ["all_passages", "start_candidate"])
def test_heavy_admission_deadline_stops_before_return_or_commit(hybrid, monkeypatch, phase):
    corpus, store, hits, _candidate = hybrid
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    execute = hs._BudgetConnection.execute
    observed = []

    def expire(connection, statement, parameters=None):
        result = execute(connection, statement, parameters)
        if (
            phase == "all_passages" and statement.startswith("SELECT p.candidate_id,p.passage_id")
        ) or (
            phase == "start_candidate" and statement.startswith("INSERT INTO pao_hybrid.passages")
        ):
            observed.append(True)
            clock[0] = 1011.0
        return result

    monkeypatch.setattr(hs._BudgetConnection, "execute", expire)
    with pytest.raises(HybridError, match="deadline"):
        if phase == "all_passages":
            store.all_passages(corpus.mail.scope, corpus.manifest.inventory_sha256, deadline=1010.0)
        else:
            store.start_candidate(
                corpus.mail.scope,
                corpus.manifest.inventory_sha256,
                "c" * 64,
                hits,
                dimensions=3,
                deadline=1010.0,
            )
    assert observed
    with connect(corpus.dsn) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM pao_hybrid.candidates WHERE spec_fingerprint=%s", ("c" * 64,)
            ).fetchone()[0]
            == 0
        )


@pytest.mark.integration
@pytest.mark.parametrize(
    "operation",
    [
        "get_embedding",
        "put_embedding",
        "link_passage",
        "pending_passages",
        "stats",
        "candidate_info",
    ],
)
def test_builder_store_operations_respect_shared_sql_budget(hybrid, monkeypatch, operation):
    _corpus, store, hits, candidate = hybrid
    hit = hits[0]
    key = embedding_key(hit["text"], SPEC)
    store.put_embedding(key, (1, 0, 0), SPEC)
    unit = {"start": 0, "end": len(hit["text"]), "text": hit["text"], "content_key": key}
    new_key = embedding_key("Fresh synthetic cache input", SPEC)
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    execute = hs._BudgetConnection.execute
    prefixes = {
        "get_embedding": "SELECT dimensions,embedding::text",
        "put_embedding": "INSERT INTO pao_hybrid.content",
        "link_passage": "UPDATE pao_hybrid.passages SET linked=true",
        "pending_passages": "SELECT passage_id FROM pao_hybrid.passages",
        "stats": "SELECT count(*) FROM pao_hybrid.passages",
        "candidate_info": "SELECT count(*) FROM pao_hybrid.passages",
    }
    observed = []

    def expires(connection, statement, parameters=None):
        assert connection.deadline == 1001.0
        result = execute(connection, statement, parameters)
        if statement.startswith(prefixes[operation]):
            observed.append(True)
            clock[0] = 1002.0
        return result

    monkeypatch.setattr(hs._BudgetConnection, "execute", expires)
    with pytest.raises(HybridError, match="deadline"):
        if operation == "get_embedding":
            store.get_embedding(key, SPEC, deadline=1001.0)
        elif operation == "put_embedding":
            store.put_embedding(new_key, (1, 0, 0), SPEC, deadline=1001.0)
        elif operation == "link_passage":
            store.link_passage(candidate, hit, [unit], deadline=1001.0)
        else:
            getattr(store, operation)(candidate, deadline=1001.0)
    assert observed == [True]
    # No request may publish partial write progress after expiration.
    assert store.stats(candidate)["linked_passages"] == 0
    assert store.get_embedding(new_key, SPEC) is None


def bulk_items(hits):
    embeddings, links = [], []
    for index, hit in enumerate(hits):
        key = embedding_key(hit["text"], SPEC)
        vector = (1, 0, 0) if index == 0 else (0, 1, 0)
        embeddings.append((key, vector))
        links.append(
            (hit, [{"start": 0, "end": len(hit["text"]), "text": hit["text"], "content_key": key}])
        )
    return embeddings, links


@pytest.mark.integration
def test_bulk_scalar_equivalence_and_one_connection_per_operation(hybrid, monkeypatch):
    corpus, store, hits, candidate = hybrid
    embeddings, links = bulk_items(hits)
    connections = []
    original = hs.connect

    def counted(dsn):
        connections.append(True)
        return original(dsn)

    monkeypatch.setattr(hs, "connect", counted)
    assert store.put_embeddings(embeddings, SPEC) == 2
    assert len(connections) == 1
    connections.clear()
    cached = store.get_embeddings([key for key, _vec in embeddings], SPEC)
    assert len(connections) == 1
    assert cached == {key: store.get_embedding(key, SPEC) for key, _vec in embeddings}
    assert store.put_embeddings(embeddings, SPEC) == 0
    assert store.put_embedding(*embeddings[0], SPEC) is False
    assert store.link_passage(candidate, *links[0]) is True
    connections.clear()
    assert store.link_passages(candidate, links) == 1
    assert len(connections) == 1
    assert store.link_passages(candidate, links) == 0
    assert store.link_passage(candidate, *links[1]) is False
    store.complete_candidate(candidate)
    assert (
        len(store.search(corpus.mail.scope, corpus.manifest.inventory_sha256, SPEC, (1, 0, 0))) == 2
    )


@pytest.mark.integration
def test_bulk_cache_checks_wrong_spec_dimensions_and_corrupt_hash(hybrid):
    corpus, store, hits, _candidate = hybrid
    embeddings, _links = bulk_items(hits)
    store.put_embeddings(embeddings, SPEC)
    store.start_candidate(
        corpus.mail.scope, corpus.manifest.inventory_sha256, "c" * 64, hits, dimensions=3
    )
    with pytest.raises(HybridError):
        store.get_embeddings([embeddings[0][0]], "c" * 64)
    with pytest.raises(HybridError):
        store.put_embeddings([("d" * 64, (1, 0))], SPEC)
    with connect(corpus.dsn) as c:
        c.execute(
            "UPDATE pao_hybrid.content SET vector_sha256=%s WHERE content_key=%s",
            ("0" * 64, embeddings[1][0]),
        )
    with pytest.raises(HybridError, match="embedding_invalid"):
        store.get_embeddings([key for key, _vec in embeddings], SPEC)


@pytest.mark.integration
def test_bulk_duplicate_and_existing_conflict_never_partially_commit(hybrid):
    _corpus, store, hits, _candidate = hybrid
    embeddings, _links = bulk_items(hits)
    key = embeddings[0][0]
    with pytest.raises(HybridConflict):
        store.put_embeddings([(key, (1, 0, 0)), (key, (0, 1, 0))], SPEC)
    assert store.get_embedding(key, SPEC) is None
    assert store.put_embeddings([(key, (1, 0, 0)), (key, (1, 0, 0))], SPEC) == 1
    with pytest.raises(HybridConflict):
        store.put_embeddings([embeddings[1], (key, (0, 1, 0))], SPEC)
    assert store.get_embedding(embeddings[1][0], SPEC) is None


@pytest.mark.integration
def test_concurrent_bulk_conflict_rolls_back_losing_batch(hybrid):
    corpus, store, _hits, _candidate = hybrid
    common = embedding_key("Common synthetic input", SPEC)
    sides = [embedding_key("Distinct synthetic side " + str(i), SPEC) for i in range(2)]

    def work(index):
        vector = (1, 0, 0) if index == 0 else (0, 1, 0)
        try:
            return store.put_embeddings([(sides[index], vector), (common, vector)], SPEC)
        except HybridConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(work, range(2)))
    assert results.count(2) == 1 and results.count("conflict") == 1
    loser = results.index("conflict")
    assert store.get_embedding(sides[loser], SPEC) is None
    with connect(corpus.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_hybrid.content").fetchone()[0] == 2


@pytest.mark.integration
def test_postinsert_bulk_reread_detects_noncooperating_writer_conflict(hybrid, monkeypatch):
    corpus, store, _hits, _candidate = hybrid
    common = embedding_key("Racing synthetic input", SPEC)
    side = embedding_key("Racing independent side", SPEC)
    original = store._get_embeddings
    raced = []

    def race(*args, **kwargs):
        result = original(*args, **kwargs)
        if not raced:
            raced.append(True)
            vector = (0.0, 1.0, 0.0)
            with connect(corpus.dsn) as c:
                c.execute(
                    "INSERT INTO pao_hybrid.content VALUES(%s,%s,3,'[0,1,0]'::vector,%s)",
                    (common, SPEC, hs._vector_hash(vector)),
                )
        return result

    monkeypatch.setattr(store, "_get_embeddings", race)
    with pytest.raises(HybridConflict):
        store.put_embeddings([(common, (1, 0, 0)), (side, (1, 0, 0))], SPEC)
    assert store.get_embedding(common, SPEC) == (0.0, 1.0, 0.0)
    assert store.get_embedding(side, SPEC) is None


@pytest.mark.integration
def test_second_parent_mapping_failure_does_not_link_first_parent(hybrid):
    _corpus, store, hits, candidate = hybrid
    embeddings, links = bulk_items(hits)
    store.put_embeddings(embeddings, SPEC)
    links[1][1][0]["start"] = 1
    with pytest.raises(HybridError, match="windows_invalid"):
        store.link_passages(candidate, links)
    assert store.stats(candidate)["linked_passages"] == 0


@pytest.mark.integration
def test_bulk_mapping_conflicting_duplicate_refuses_before_any_link(hybrid):
    _corpus, store, hits, candidate = hybrid
    embeddings, links = bulk_items(hits)
    store.put_embeddings(embeddings, SPEC)
    forged = [dict(unit) for unit in links[0][1]]
    forged[0]["start"] = 1
    with pytest.raises(HybridConflict):
        store.link_passages(candidate, [links[0], (links[0][0], forged)])
    assert store.stats(candidate)["linked_passages"] == 0


@pytest.mark.integration
def test_bulk_link_final_source_cas_rolls_back_all_members(hybrid, monkeypatch):
    corpus, store, hits, candidate = hybrid
    embeddings, links = bulk_items(hits)
    store.put_embeddings(embeddings, SPEC)
    paused, release = Event(), Event()
    original = store._windows

    def wait(*args, **kwargs):
        value = original(*args, **kwargs)
        paused.set()
        assert release.wait(timeout=5)
        return value

    monkeypatch.setattr(store, "_windows", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(store.link_passages, candidate, links)
        try:
            assert paused.wait(timeout=5)
            changed = corpus.manifest.inventory.model_copy(update={"incomplete_messages": 1})
            digest = hashlib.sha256(changed.model_dump_json().encode()).hexdigest()
            with connect(corpus.dsn) as c:
                c.execute("SET LOCAL lock_timeout='1s'")
                c.execute(
                    "INSERT INTO pao_intake.snapshots SELECT %s,grant_id,%s::jsonb,sources FROM pao_intake.snapshots WHERE grant_id=%s AND sha256=%s",
                    (
                        digest,
                        changed.model_dump_json(),
                        corpus.mail.scope,
                        corpus.manifest.inventory_sha256,
                    ),
                )
                c.execute(
                    "UPDATE pao_intake.folders SET snapshot_sha256=%s WHERE grant_id=%s",
                    (digest, corpus.mail.scope),
                )
        finally:
            release.set()
        with pytest.raises(HybridError, match="snapshot_stale"):
            future.result(timeout=5)
    with connect(corpus.dsn) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM pao_hybrid.windows WHERE candidate_id=%s", (candidate,)
            ).fetchone()[0]
            == 0
        )
        assert (
            c.execute(
                "SELECT count(*) FROM pao_hybrid.passages WHERE candidate_id=%s AND linked",
                (candidate,),
            ).fetchone()[0]
            == 0
        )


@pytest.mark.parametrize("operation", ["get", "put", "link"])
def test_bulk_bounds_fail_before_database(operation):
    store = HybridStore("unused")
    with pytest.raises(HybridError, match="batch_invalid"):
        if operation == "get":
            store.get_embeddings(["a" * 64] * 513, SPEC)
        elif operation == "put":
            store.put_embeddings([("a" * 64, (1, 0, 0))] * 129, SPEC)
        else:
            store.link_passages("a" * 64, [({}, [])] * 17)


@pytest.mark.integration
@pytest.mark.parametrize("operation", ["get", "put", "link"])
def test_bulk_deadline_expiration_never_returns_or_commits_partial_batch(
    hybrid, monkeypatch, operation
):
    _corpus, store, hits, candidate = hybrid
    embeddings, links = bulk_items(hits)
    store.put_embeddings(embeddings, SPEC)
    new_key = embedding_key("Synthetic deadline batch", SPEC)
    clock = [1000.0]
    runtime = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(hs, "time", runtime)
    monkeypatch.setattr(ee, "time", runtime)
    execute = hs._BudgetConnection.execute
    prefixes = {
        "get": "SELECT content_key,dimensions,embedding::text",
        "put": "INSERT INTO pao_hybrid.content",
        "link": "UPDATE pao_hybrid.passages e SET",
    }
    observed = []

    def expire(connection, statement, parameters=None):
        assert connection.deadline == 1010.0
        result = execute(connection, statement, parameters)
        if statement.startswith(prefixes[operation]):
            observed.append(True)
            clock[0] = 1011.0
        return result

    monkeypatch.setattr(hs._BudgetConnection, "execute", expire)
    with pytest.raises(HybridError, match="deadline"):
        if operation == "get":
            store.get_embeddings([key for key, _vector in embeddings], SPEC, deadline=1010.0)
        elif operation == "put":
            store.put_embeddings([(new_key, (1, 0, 0))], SPEC, deadline=1010.0)
        else:
            store.link_passages(candidate, links, deadline=1010.0)
    assert observed == [True]
    assert store.get_embedding(new_key, SPEC) is None
    assert store.stats(candidate)["linked_passages"] == 0
