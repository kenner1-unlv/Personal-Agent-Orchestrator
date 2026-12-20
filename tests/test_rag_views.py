"""Synthetic metadata overlays: no unchanged passage copying or private/live/model access."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.corpus import CorpusFile, CorpusInventory
from pao.intake_store import CHECKSUM as INTAKE_CHECKSUM
from pao.intake_store import SQL as INTAKE_SQL
from pao.knowledge import Source
from pao.passage_store import PassageStore
from pao.rag_views import RagConflict, RagError, ViewStore, source_fingerprint, view_identity
from pao.schema import connect


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def message(label, body, *, attachment=None):
    msgid = sha(label)

    def pointer(filename, content):
        return Source(
            filename=filename,
            sha256=sha(content),
            size=len(content.encode()),
            archive_id=uuid4(),
            object_path="objects/0000",
        )

    sources = [
        pointer("message.msg", "synthetic container " + label + body),
        pointer("body.txt", body),
        pointer("complete.json", "synthetic marker " + label + body + str(attachment)),
    ]
    if attachment is not None:
        sources.append(pointer("attachment-001-invoice.pdf", attachment))
    return {"id": msgid, "body": body, "sources": sources}


def body_ptr(item):
    return next(source for source in item["sources"] if source.filename == "body.txt")


class Harness:
    def __init__(self, dsn):
        self.dsn = dsn
        self.scope = uuid4()
        self.views = ViewStore(dsn)
        self.passages = PassageStore(dsn)
        with connect(dsn) as c:
            c.execute(INTAKE_SQL)
            c.execute("INSERT INTO pao_intake.migrations VALUES(1,%s)", (INTAKE_CHECKSUM,))
        self.passages.initialize()
        self.views.initialize()
        self.current = None

    def snapshot(self, items):
        files = []
        catalog = {}
        for item in items:
            for source in item["sources"]:
                file = CorpusFile(
                    message_id=item["id"],
                    name=source.filename,
                    size=source.size,
                    sha256=source.sha256,
                    mtime_ns=1,
                )
                files.append(file)
                catalog[file.relative] = source.model_dump(mode="json")
        inv = CorpusInventory(
            source_root="/synthetic/enrolled/export",
            incomplete_messages=0,
            files=tuple(sorted(files, key=lambda f: f.relative)),
        )
        snapshot = hashlib.sha256(inv.model_dump_json().encode()).hexdigest()
        with connect(self.dsn) as c:
            c.execute(
                "INSERT INTO pao_intake.folders VALUES(%s,%s,%s) ON CONFLICT(grant_id) DO NOTHING",
                (self.scope, sha("scope"), snapshot),
            )
            c.execute(
                "INSERT INTO pao_intake.snapshots VALUES(%s,%s,%s::jsonb,%s::jsonb) ON CONFLICT DO NOTHING",
                (snapshot, self.scope, inv.model_dump_json(), json.dumps(catalog)),
            )
            c.execute(
                "UPDATE pao_intake.folders SET snapshot_sha256=%s WHERE grant_id=%s",
                (snapshot, self.scope),
            )
        self.current = snapshot
        return snapshot, {item["id"]: source_fingerprint(item["sources"]) for item in items}

    def component(self, items, *, ready=True):
        candidate = sha("component" + str(uuid4()))
        self.passages.start_candidate(candidate, [item["id"] for item in items])
        for item in items:
            self.passages.index_message(candidate, item["id"], item["body"], body_ptr(item))
        if ready:
            self.passages.complete_candidate(candidate)
        return candidate

    def record(self, item, snapshot=None, **changes):
        fp = source_fingerprint(item["sources"])
        record = sha("record" + item["id"] + fp)
        links = []
        for ordinal, source in enumerate(
            (s for s in item["sources"] if s.filename.startswith("attachment-")), 1
        ):
            links.append(
                {
                    "inventory_sha256": snapshot or self.current,
                    "message_id": item["id"],
                    "ordinal": ordinal,
                    "original_name": "Synthetic invoice.pdf",
                    "source": source.model_dump(mode="json"),
                }
            )
        args = {
            "record_sha": record,
            "msgid": item["id"],
            "source_fp": fp,
            "body_source": body_ptr(item),
            "attachments": links,
        }
        args.update(changes)
        self.views.register_record(**args)
        return args["record_sha"]

    def ready(self, items):
        snapshot, expected = self.snapshot(items)
        view = self.views.start_view(self.scope, snapshot, expected)["view_id"]
        component = self.component(items)
        for item in items:
            self.views.put_member(view, item["id"], self.record(item), component)
        self.views.complete_view(view, expected_snapshot_sha=snapshot)
        return view, component


@pytest.fixture
def rig():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_rag_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield Harness(make_conninfo(admin, dbname=name))
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.mark.integration
def test_new_snapshot_reuses_unchanged_metadata_without_passage_row_copies(rig):
    first = message("first", "Synthetic invoice USD 25.00.")
    second = message("second", "Synthetic delivery date tomorrow.")
    _oldview, legacy = rig.ready([first, second])
    old_snapshot = rig.current
    with connect(rig.dsn) as c:
        before = c.execute(
            "SELECT candidate_id,passage_id,body,search::text FROM pao_passages.passages ORDER BY candidate_id,passage_id"
        ).fetchall()
    added = message("new", "New synthetic invoice correction USD 24.00.")
    current, expected = rig.snapshot([first, second, added])
    started = rig.views.start_view(rig.scope, current, expected)
    assert started["reused_members"] == 2 and started["pending_message_ids"] == [added["id"]]
    with connect(rig.dsn) as c:
        assert (
            c.execute(
                "SELECT candidate_id,passage_id,body,search::text FROM pao_passages.passages ORDER BY candidate_id,passage_id"
            ).fetchall()
            == before
        )
    assert rig.views.stats(rig.scope, current)["state"] == "pending"
    delta = rig.component([added])
    rig.views.put_member(started["view_id"], added["id"], rig.record(added), delta)
    result = rig.views.complete_view(started["view_id"], expected_snapshot_sha=current)
    assert result["messages"] == 3 and result["components"] == 2
    assert rig.views.component_candidates(started["view_id"]) == tuple(sorted((legacy, delta)))
    assert rig.views.stats(rig.scope, current)["state"] == "current"
    with pytest.raises(RagError, match="rag_snapshot_stale"):
        rig.views.search(rig.scope, "invoice", expected_snapshot_sha=old_snapshot)


@pytest.mark.integration
def test_changed_parent_filters_old_high_rank_before_limit(rig):
    old = message("first", "obsolete invoice " * 100)
    unchanged = message("other", "warehouse timeline")
    rig.ready([old, unchanged])
    new = message("first", "The corrected invoice amount is USD 31.75.")
    snapshot, expected = rig.snapshot([new, unchanged])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    component = rig.component([new])
    rig.views.put_member(view, new["id"], rig.record(new), component)
    rig.views.complete_view(view, expected_snapshot_sha=snapshot)
    hits = rig.views.search(
        rig.scope, "What is the invoice amount?", expected_snapshot_sha=snapshot, limit=1
    )
    assert len(hits) == 1 and "31.75" in hits[0]["text"] and "obsolete" not in hits[0]["text"]
    assert hits[0]["candidate_id"] == component


@pytest.mark.integration
def test_wrong_or_subset_expected_membership_cannot_claim_current(rig):
    first = message("first", "invoice")
    second = message("second", "shipment")
    snapshot, expected = rig.snapshot([first, second])
    for bad in (
        {first["id"]: expected[first["id"]]},
        {**expected, sha("extra"): sha("fp")},
        {**expected, first["id"]: sha("wrong")},
    ):
        with pytest.raises(RagError, match="rag_expected_mismatch"):
            rig.views.start_view(rig.scope, snapshot, bad)
    with connect(rig.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_rag.views").fetchone()[0] == 0


@pytest.mark.integration
def test_raw_checkpoint_advance_rejects_stale_reads_and_publication(rig):
    first = message("first", "invoice")
    oldview, _ = rig.ready([first])
    old = rig.current
    new = message("new", "shipment")
    current, _expected = rig.snapshot([first, new])
    with pytest.raises(RagError, match="rag_snapshot_stale"):
        rig.views.complete_view(oldview, expected_snapshot_sha=old)
    with pytest.raises(RagError, match="rag_view_stale"):
        rig.views.search(rig.scope, "invoice", expected_snapshot_sha=current)
    assert rig.views.stats(rig.scope, current)["state"] == "stale"


@pytest.mark.integration
def test_building_component_can_stage_but_cannot_publish(rig):
    first = message("first", "invoice")
    snapshot, expected = rig.snapshot([first])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    component = rig.component([first], ready=False)
    record = rig.record(first)
    rig.views.put_member(view, first["id"], record, component)
    assert rig.views.pending_members(view) == ()
    assert rig.views.component_candidates(view) == (component,)
    with pytest.raises(RagError, match="rag_component_incomplete"):
        rig.views.complete_view(view, expected_snapshot_sha=snapshot)
    rig.passages.complete_candidate(component)
    assert rig.views.complete_view(view, expected_snapshot_sha=snapshot)["state"] == "current"


@pytest.mark.integration
def test_attachment_only_change_reuses_same_parent_and_exact_body_source(rig):
    first = message("first", "invoice body", attachment="old attachment")
    _, component = rig.ready([first])
    changed = {
        **first,
        "sources": [
            source for source in first["sources"] if not source.filename.startswith("attachment-")
        ],
    }
    changed["sources"].append(
        Source(
            filename="attachment-001-invoice.pdf",
            sha256=sha("new attachment"),
            size=len("new attachment"),
            archive_id=uuid4(),
            object_path="objects/0002",
        )
    )
    snapshot, expected = rig.snapshot([changed])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    assert rig.views.reusable_component(rig.scope, changed["id"], body_ptr(changed)) == component
    assert rig.views.reusable_components(rig.scope, {changed["id"]: body_ptr(changed)}) == {
        changed["id"]: component
    }
    assert (
        rig.views.reusable_component(rig.scope, sha("unrelated-parent"), body_ptr(changed)) is None
    )
    altered = body_ptr(changed).model_copy(update={"archive_id": uuid4()})
    assert rig.views.reusable_component(rig.scope, changed["id"], altered) is None
    rig.views.put_member(view, changed["id"], rig.record(changed), component)
    assert rig.views.complete_view(view, expected_snapshot_sha=snapshot)["components"] == 1


@pytest.mark.integration
def test_documents_deduplicate_but_every_record_parent_and_ordinal_is_retained(rig):
    a = message("a", "body one", attachment="identical attachment")
    b = message("b", "body two", attachment="identical attachment")
    snapshot, expected = rig.snapshot([a, b])
    rig.views.start_view(rig.scope, snapshot, expected)
    ar = rig.record(a)
    rig.record(b)
    assert rig.record(a) == ar
    with connect(rig.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_rag.documents").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pao_rag.record_attachments").fetchone()[0] == 2
    link = {
        "inventory_sha256": snapshot,
        "message_id": a["id"],
        "ordinal": 2,
        "original_name": "second delivery.pdf",
        "source": a["sources"][-1].model_dump(mode="json"),
    }
    original = {**link, "ordinal": 1}
    extra = sha("two-identical-deliveries")
    rig.views.register_record(extra, a["id"], expected[a["id"]], body_ptr(a), [original, link])
    with connect(rig.dsn) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM pao_rag.record_attachments WHERE record_sha=%s", (extra,)
            ).fetchone()[0]
            == 2
        )


@pytest.mark.integration
def test_record_and_member_conflicts_never_overwrite(rig):
    first = message("first", "invoice")
    snapshot, expected = rig.snapshot([first])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    record = rig.record(first)
    component = rig.component([first])
    with pytest.raises(RagConflict, match="rag_record_conflict"):
        rig.record(first, record_sha=record, source_fp=sha("wrong"))
    wrong = rig.record(first, record_sha=sha("wrong-fp"), source_fp=sha("wrong"))
    with pytest.raises(RagError, match="rag_source_fingerprint_mismatch"):
        rig.views.put_member(view, first["id"], wrong, component)
    rig.views.put_member(view, first["id"], record, component)
    other = rig.record(first, record_sha=sha("other valid record"))
    with pytest.raises(RagConflict, match="rag_member_conflict"):
        rig.views.put_member(view, first["id"], other, component)
    assert rig.views.put_member(view, first["id"], record, component)["record_sha"] == record


@pytest.mark.integration
def test_source_pointer_mismatch_and_cross_parent_remap_are_denied(rig):
    a = message("a", "same body")
    b = message("b", "same body")
    b["sources"] = [body_ptr(a) if s.filename == "body.txt" else s for s in b["sources"]]
    snapshot, expected = rig.snapshot([a, b])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    component = rig.component([a])
    record = rig.record(b)
    with pytest.raises(RagError, match="rag_component_incomplete"):
        rig.views.put_member(view, b["id"], record, component)


@pytest.mark.integration
def test_callback_revocation_rolls_back_publication_and_ready_pointer(rig):
    first = message("first", "invoice")
    snapshot, expected = rig.snapshot([first])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    component = rig.component([first])
    rig.views.put_member(view, first["id"], rig.record(first), component)
    calls = 0

    def authorize():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RagError("synthetic_scope_revoked")

    with pytest.raises(RagError, match="synthetic_scope_revoked"):
        rig.views.complete_view(view, expected_snapshot_sha=snapshot, authorize=authorize)
    with connect(rig.dsn) as c:
        assert c.execute("SELECT ready_view_id FROM pao_rag.scopes").fetchone()[0] is None
        assert c.execute("SELECT state FROM pao_rag.views").fetchone()[0] == "building"


@pytest.mark.integration
def test_concurrent_start_is_idempotent_and_metadata_only(rig):
    first = message("first", "invoice")
    snapshot, expected = rig.snapshot([first])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: rig.views.start_view(rig.scope, snapshot, expected), range(2))
        )
    assert results[0]["view_id"] == results[1]["view_id"] == view_identity(rig.scope, snapshot)
    with connect(rig.dsn) as c:
        assert c.execute("SELECT count(*) FROM pao_rag.members").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pao_passages.passages").fetchone()[0] == 0


@pytest.mark.integration
@pytest.mark.parametrize("tamper", ["member", "record", "source", "passage"])
def test_ready_view_tampering_never_becomes_plain_no_result(rig, tamper):
    first = message("first", "invoice USD 25.00")
    _view, _component = rig.ready([first])
    with connect(rig.dsn) as c:
        if tamper == "member":
            c.execute("UPDATE pao_rag.members SET source_fp=%s", (sha("bad"),))
        elif tamper == "record":
            c.execute("UPDATE pao_rag.records SET fingerprint=%s", (sha("bad"),))
        elif tamper == "source":
            c.execute(
                "UPDATE pao_passages.messages SET source=jsonb_set(source,'{object_path}',to_jsonb('objects/9999'::text))"
            )
        else:
            c.execute("DELETE FROM pao_passages.passages")
    with pytest.raises(RagError):
        rig.views.search(rig.scope, "invoice", expected_snapshot_sha=rig.current)


@pytest.mark.integration
def test_empty_current_view_and_partial_view_are_distinct(rig):
    snapshot, expected = rig.snapshot([])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    with pytest.raises(RagError, match="rag_view_pending"):
        rig.views.search(rig.scope, "anything", expected_snapshot_sha=snapshot)
    assert rig.views.complete_view(view, expected_snapshot_sha=snapshot)["messages"] == 0
    assert rig.views.search(rig.scope, "anything", expected_snapshot_sha=snapshot) == []


@pytest.mark.integration
def test_schema_drift_is_refused(rig):
    with connect(rig.dsn) as c:
        c.execute("ALTER TABLE pao_rag.members ADD COLUMN unrelated text")
    with pytest.raises(RagError, match="rag_schema_incompatible"):
        rig.views.pending_members(sha("view"))


@pytest.mark.integration
def test_claimed_correct_fingerprint_cannot_bind_unadmitted_body_pointer(rig):
    admitted = message("first", "correct invoice USD 25.00")
    other = message("first", "unrelated invoice USD 99.00")
    snapshot, expected = rig.snapshot([admitted])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    component = rig.component([other])
    record = sha("misbound-record")
    rig.views.register_record(record, admitted["id"], expected[admitted["id"]], body_ptr(other), [])
    rig.views.put_member(view, admitted["id"], record, component)
    with pytest.raises(RagError, match="rag_source_fingerprint_mismatch"):
        rig.views.complete_view(view, expected_snapshot_sha=snapshot)
    with connect(rig.dsn) as c:
        assert c.execute("SELECT ready_view_id FROM pao_rag.scopes").fetchone()[0] is None


@pytest.mark.integration
def test_fresh_checkpoint_guard_rejects_corrupt_accepted_source_pointer_map(rig):
    first = message("first", "invoice")
    snapshot, expected = rig.snapshot([first])
    with connect(rig.dsn) as c:
        c.execute("UPDATE pao_intake.snapshots SET sources='{}'::jsonb")
    with pytest.raises(RagError, match="rag_snapshot_corrupt"):
        rig.views.start_view(rig.scope, snapshot, expected)


@pytest.mark.integration
def test_complete_deadline_and_component_count_bound_fail_closed(rig, monkeypatch):
    import time

    import pao.rag_views as module

    first = message("first", "invoice")
    second = message("second", "shipment")
    snapshot, expected = rig.snapshot([first, second])
    view = rig.views.start_view(rig.scope, snapshot, expected)["view_id"]
    one = rig.component([first])
    two = rig.component([second])
    rig.views.put_member(view, first["id"], rig.record(first), one)
    monkeypatch.setattr(module, "MAX_COMPONENTS", 1)
    with pytest.raises(RagError, match="rag_component_limit"):
        rig.views.put_member(view, second["id"], rig.record(second), two)
    with pytest.raises(RagError, match="rag_deadline"):
        rig.views.complete_view(view, expected_snapshot_sha=snapshot, deadline=time.monotonic() - 1)
