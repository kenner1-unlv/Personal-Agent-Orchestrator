"""Synthetic filesystem/core tests. No live database, model, SSH or private corpus."""

import hashlib
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao import rag_process as rp
from pao.cleanup_snapshot import make_manifest
from pao.cleanup_trial import TrialLimits, run_trial
from pao.corpus import CorpusFile, CorpusInventory
from pao.intake_models import inventory_sha
from pao.knowledge import Source
from pao.rag_views import view_identity


def digest(value):
    return hashlib.sha256(value).hexdigest()


class Passages:
    def __init__(self):
        self.data = {}
        self.index_calls = []
        self.starts = []

    def seed(self, component, messages):
        self.data[component] = {
            "state": "ready",
            "expected": set(messages),
            "rows": {
                key: (body, source.model_dump(mode="json"))
                for key, (body, source) in messages.items()
            },
        }

    def start_candidate(self, component, ids):
        self.starts.append(component)
        expected = set(ids)
        if component in self.data:
            assert self.data[component]["expected"] == expected
        else:
            self.data[component] = {"state": "building", "expected": expected, "rows": {}}

    def index_message(self, component, message_id, body, source):
        item = self.data[component]
        assert message_id in item["expected"]
        value = (body, source.model_dump(mode="json"))
        assert message_id not in item["rows"] or item["rows"][message_id] == value
        item["rows"][message_id] = value
        self.index_calls.append((component, message_id))

    def stats(self, component):
        item = self.data[component]
        return {
            "state": item["state"],
            "expected_messages": len(item["expected"]),
            "indexed_messages": len(item["rows"]),
        }

    def complete_candidate(self, component, *, deadline=None):
        item = self.data[component]
        assert set(item["rows"]) == item["expected"]
        item["state"] = "ready"


class Views:
    def __init__(self, passages):
        self.passages = passages
        self.views = {}
        self.records = {}
        self.documents = {}
        self.links = {}
        self.active = None
        self.bulk_calls = []
        self.fail_put_once = False
        self.revoke_final = None

    def start_view(self, scope, checkpoint, expected):
        identity = view_identity(scope, checkpoint)
        if identity not in self.views:
            members = {}
            if self.active:
                old = self.views[self.active]
                members = {
                    key: value
                    for key, value in old["members"].items()
                    if key in expected and self.records[value[0]][1] == expected[key]
                }
            self.views[identity] = {
                "expected": dict(expected),
                "members": members,
                "scope": scope,
                "checkpoint": checkpoint,
                "state": "building",
            }
        item = self.views[identity]
        assert item["expected"] == expected
        return {"view_id": identity, "reused_members": len(item["members"])}

    def pending_members(self, view):
        item = self.views[view]
        return tuple(sorted(set(item["expected"]) - set(item["members"])))

    def register_record(self, sha, message_id, fp, source, attachments):
        data = (message_id, fp, source.model_dump(mode="json"), attachments)
        assert sha not in self.records or self.records[sha] == data
        self.records[sha] = data
        for link in attachments:
            value = link["source"]
            self.documents.setdefault(value["sha256"], value["size"])
            self.links[(sha, message_id, link["ordinal"])] = link

    def put_member(self, view, message_id, record, component):
        if self.fail_put_once:
            self.fail_put_once = False
            raise RuntimeError("simulated lost metadata write")
        item = self.views[view]
        record_meta = self.records[record]
        assert record_meta[:2] == (message_id, item["expected"][message_id])
        assert self.passages.data[component]["rows"][message_id][1] == record_meta[2]
        old = item["members"].get(message_id)
        assert old is None or old == (record, component)
        item["members"][message_id] = (record, component)

    def reusable_components(self, scope, bodies):
        self.bulk_calls.append(set(bodies))
        components = {
            component
            for item in self.views.values()
            if item["scope"] == scope
            for _, component in item["members"].values()
        }
        result = {}
        for message_id, source in bodies.items():
            for component in sorted(components):
                data = self.passages.data[component]
                if (
                    data["state"] == "ready"
                    and message_id in data["rows"]
                    and data["rows"][message_id][1] == source.model_dump(mode="json")
                ):
                    result[message_id] = component
                    break
        return result

    def component_candidates(self, view):
        return tuple(sorted({component for _, component in self.views[view]["members"].values()}))

    def complete_view(self, view, *, expected_snapshot_sha, deadline=None, authorize=None):
        if self.revoke_final:
            self.revoke_final()
        if authorize:
            authorize()
        item = self.views[view]
        assert item["checkpoint"] == expected_snapshot_sha
        assert not self.pending_members(view)
        assert all(
            self.passages.data[c]["state"] == "ready" for c in self.component_candidates(view)
        )
        self.active = view
        item["state"] = "ready"


@pytest.fixture
def environment(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    archive, root = tmp_path / "archive", tmp_path / "derived"
    archive.mkdir(mode=0o700)
    root.mkdir(mode=0o700)
    intake = SimpleNamespace(archive=archive, current=None, scope=uuid4())
    passages = Passages()
    views = Views(passages)
    monkeypatch.setattr(rp, "capture_snapshot", lambda store: store.current)

    def current(store, snapshot):
        if store.current.checkpoint != snapshot.checkpoint:
            raise rp.RagProcessError("rag_checkpoint_moved")

    monkeypatch.setattr(rp, "assert_current", current)
    return intake, views, passages, root


def artifacts(
    archive,
    message_id,
    body=b"Invoice is NOT paid. Due 2027-04-19.\n",
    *,
    attachments=None,
    reused=None,
    historical=(),
):
    attachments = {} if attachments is None else attachments
    values = {"body.txt": body, "message.msg": b"synthetic original msg"}
    marker = {
        "schemaVersion": 1,
        "id": message_id,
        "attachments": [
            {"file": name, "originalName": name, "sha256": digest(content)}
            for name, content in attachments.items()
        ],
    }
    values.update(attachments)
    values["complete.json"] = json.dumps(marker).encode()
    sources = []
    for name, content in values.items():
        if reused and name in reused and reused[name].sha256 == digest(content):
            source = reused[name]
        else:
            identity = uuid4()
            path = archive / str(identity) / "files" / "objects"
            path.mkdir(parents=True, mode=0o700)
            target = path / "0000"
            target.write_bytes(content)
            target.chmod(0o600)
            source = Source(
                filename=name,
                sha256=digest(content),
                size=len(content),
                archive_id=identity,
                object_path="objects/0000",
            )
        sources.append(source)
    return tuple(sorted((*sources, *historical), key=lambda s: s.filename))


def snapshot(intake, groups, *, incomplete=0):
    files, catalog = [], {}
    for message_id, sources in groups.items():
        for source in sources:
            item = CorpusFile(
                message_id=message_id,
                name=source.filename,
                size=source.size,
                sha256=source.sha256,
                mtime_ns=1,
            )
            files.append(item)
            catalog[item.relative] = source.model_dump(mode="json")
    inventory = CorpusInventory(
        source_root="C:/synthetic-export",
        incomplete_messages=incomplete,
        files=tuple(sorted(files, key=lambda f: f.relative)),
    )
    manifest = make_manifest(inventory_sha(inventory), inventory.model_dump(mode="json"), catalog)
    return rp.AcceptedSnapshot(intake.scope, "a" * 64, manifest)


def test_incremental_resume_uses_one_original_delta_plan(environment):
    intake, views, passages, root = environment
    groups = {
        digest(str(i).encode()): artifacts(intake.archive, digest(str(i).encode()))
        for i in range(3)
    }
    intake.current = snapshot(intake, groups)
    first = rp.process_latest(intake, views, passages, root, max_messages=1)
    assert first["state"] == "pending" and first["pending_messages"] == 2
    assert len(passages.data) == 1
    second = rp.process_latest(intake, views, passages, root, max_messages=1)
    final = rp.process_latest(intake, views, passages, root, max_messages=1)
    assert second["state"] == "pending" and final["state"] == "current"
    assert len(passages.data) == 1 and len(passages.index_calls) == 3
    assert len(views.bulk_calls) == 1
    assert set(views.bulk_calls[0]) == set(groups)


def test_unchanged_members_do_not_read_or_copy_bodies(environment, monkeypatch):
    intake, views, passages, root = environment
    mid = digest(b"unchanged")
    sources = artifacts(intake.archive, mid)
    intake.current = snapshot(intake, {mid: sources})
    rp.process_latest(intake, views, passages, root)
    count = len(passages.index_calls)
    old_records = set((root / "records").iterdir())
    intake.current = snapshot(intake, {mid: sources}, incomplete=1)
    monkeypatch.setattr(rp, "_derive", lambda *_: pytest.fail("No unchanged body derive"))
    monkeypatch.setattr(
        rp, "_read_source", lambda *_args, **_kwargs: pytest.fail("No old artifact reads")
    )
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "current" and result["attempted_messages"] == 0
    assert len(passages.index_calls) == count
    assert set((root / "records").iterdir()) == old_records


def test_attachments_only_change_reuses_body_component_and_preserves_historical_extra(environment):
    intake, views, passages, root = environment
    mid = digest(b"attachments")
    old = artifacts(intake.archive, mid, attachments={"attachment-001-old.txt": b"old"})
    intake.current = snapshot(intake, {mid: old})
    rp.process_latest(intake, views, passages, root)
    old_component = views.component_candidates(views.active)[0]
    old_by_name = {s.filename: s for s in old}
    updated = artifacts(
        intake.archive,
        mid,
        attachments={"attachment-001-new.txt": b"new"},
        reused=old_by_name,
        historical=(old_by_name["attachment-001-old.txt"],),
    )
    intake.current = snapshot(intake, {mid: updated})
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "current"
    assert views.component_candidates(views.active) == (old_component,)
    assert len(passages.index_calls) == 1
    record = views.views[views.active]["members"][mid][0]
    value = rp.read_record(root, mid, record)
    assert [s["filename"] for s in value["historical_sources"]] == ["attachment-001-old.txt"]
    assert len(value["attachments"]) == 1
    assert value["attachments"][0]["link"]["ordinal"] == 1
    assert len(views.documents) == 2 and len(views.links) == 2


def test_duplicate_attachment_bytes_keep_all_parent_delivery_links(environment):
    intake, views, passages, root = environment
    groups = {
        digest(str(i).encode()): artifacts(
            intake.archive,
            digest(str(i).encode()),
            attachments={"attachment-001-fixture.txt": b"same verified bytes"},
        )
        for i in range(2)
    }
    intake.current = snapshot(intake, groups)
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "current"
    assert len(views.documents) == 1 and len(views.links) == 2


def test_record_publish_before_metadata_failure_resumes_without_corrupting_cache(environment):
    intake, views, passages, root = environment
    mid = digest(b"crash")
    intake.current = snapshot(intake, {mid: artifacts(intake.archive, mid)})
    views.fail_put_once = True
    first = rp.process_latest(intake, views, passages, root)
    records = {p.name: p.read_bytes() for p in (root / "records").iterdir()}
    assert first["state"] == "pending" and first["failed_messages"] == 1
    final = rp.process_latest(intake, views, passages, root)
    assert final["state"] == "current"
    assert {p.name: p.read_bytes() for p in (root / "records").iterdir()} == records


def test_lost_or_corrupt_plan_fails_closed_after_partial_staging(environment):
    intake, views, passages, root = environment
    groups = {
        digest(str(i).encode()): artifacts(intake.archive, digest(str(i).encode()))
        for i in range(2)
    }
    intake.current = snapshot(intake, groups)
    first = rp.process_latest(intake, views, passages, root, max_messages=1)
    plan = root / "plans" / (first["view_id"] + ".json")
    original = plan.read_bytes()
    plan.unlink()
    with pytest.raises(rp.RagProcessError, match="rag_plan_missing"):
        rp.process_latest(intake, views, passages, root, max_messages=1)
    plan.write_bytes(original + b"bad")
    plan.chmod(0o600)
    with pytest.raises(rp.RagProcessError):
        rp.process_latest(intake, views, passages, root, max_messages=1)
    assert views.active is None and len(passages.index_calls) == 1


def test_corrupt_changed_archive_never_becomes_current_or_leaks_names(environment):
    intake, views, passages, root = environment
    mid = digest(b"bad")
    sources = artifacts(intake.archive, mid)
    intake.current = snapshot(intake, {mid: sources})
    body = next(s for s in sources if s.filename == "body.txt")
    path = intake.archive / str(body.archive_id) / "files" / body.object_path
    path.write_bytes(b"corrupt")
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "pending" and result["failed_messages"] == 1
    assert not passages.index_calls and views.active is None
    assert "body.txt" not in json.dumps(result) and str(path) not in json.dumps(result)


def test_checkpoint_move_after_publish_prevents_current_view(environment, monkeypatch):
    intake, views, passages, root = environment
    mid = digest(b"stale")
    groups = {mid: artifacts(intake.archive, mid)}
    initial = snapshot(intake, groups)
    intake.current = initial
    real = rp._publish

    def move(*args):
        value = real(*args)
        intake.current = snapshot(intake, groups, incomplete=1)
        return value

    monkeypatch.setattr(rp, "_publish", move)
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "stale" and not result["registered_messages"]
    assert views.active is None


def test_revocation_inside_final_view_lock_prevents_readiness(environment):
    intake, views, passages, root = environment
    mid = digest(b"auth")
    intake.current = snapshot(intake, {mid: artifacts(intake.archive, mid)})
    state = {"allowed": True}

    def authorize():
        if not state["allowed"]:
            raise PermissionError("private scope")

    views.revoke_final = lambda: state.update(allowed=False)
    result = rp.process_latest(intake, views, passages, root, authorize=authorize)
    assert result["state"] == "pending" and views.active is None
    assert "rag_not_authorized" in result["failure_codes"]


def test_bootstrap_references_old_json_and_components_without_copy(environment, tmp_path):
    intake, views, passages, root = environment
    old_id, new_id = digest(b"old"), digest(b"new")
    old_sources = artifacts(intake.archive, old_id)
    old = snapshot(intake, {old_id: old_sources})
    trial = tmp_path / "legacy-trial"
    result = run_trial(old.manifest, intake.archive, trial, limits=TrialLimits(max_messages=10))
    assert result["ready"]
    pin = tmp_path / "legacy-pin.json"
    pin.write_bytes(old.manifest.model_dump_json().encode())
    pin.chmod(0o600)
    component = "b" * 64
    body_source = next(s for s in old_sources if s.filename == "body.txt")
    body = (
        (intake.archive / str(body_source.archive_id) / "files" / body_source.object_path)
        .read_bytes()
        .decode()
    )
    passages.seed(component, {old_id: (body, body_source)})
    new_sources = artifacts(intake.archive, new_id)
    intake.current = snapshot(intake, {old_id: old_sources, new_id: new_sources})
    bootstrap = {
        "manifest_file": str(pin),
        "manifest_sha256": digest(pin.read_bytes()),
        "trial_root": str(trial),
        "component_candidate_id": component,
    }
    first = rp.process_latest(intake, views, passages, root, max_messages=1, bootstrap=bootstrap)
    assert first["reused_records"] == 1 and first["state"] == "pending"
    assert not (root / "records").exists()
    assert passages.index_calls == []
    old_record = next(iter(views.records))
    assert old_record == digest((trial / "messages" / (old_id + ".json")).read_bytes())
    assert rp.read_record(root, old_id, old_record, bootstrap=bootstrap)["message_id"] == old_id
    final = rp.process_latest(intake, views, passages, root, max_messages=1, bootstrap=bootstrap)
    assert final["state"] == "current" and len(passages.index_calls) == 1
    assert len(list((root / "records").iterdir())) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"max_messages": 65},
        {"max_messages": True},
        {"deadline_seconds": 121},
        {"max_input_bytes": 128 * 1024 * 1024 + 1},
        {"authorize": False},
    ],
)
def test_normal_limits_reject_expansion(environment, change):
    intake, views, passages, root = environment
    with pytest.raises(rp.RagProcessError, match="rag_limits_invalid"):
        rp.process_latest(intake, views, passages, root, **change)
    assert not views.views and not passages.data


def test_record_cleanup_retains_negation_date_and_full_body(environment):
    intake, views, passages, root = environment
    mid = digest(b"retention")
    body = b"Invoice is NOT paid. Due 2027-04-19.\n> quoted original remains.\n"
    intake.current = snapshot(intake, {mid: artifacts(intake.archive, mid, body)})
    assert rp.process_latest(intake, views, passages, root)["state"] == "current"
    sha = views.views[views.active]["members"][mid][0]
    value = rp.read_record(root, mid, sha)
    assert value["canonical"]["original_text"].encode() == body
    assert value["validation"]["quote_deduplication"] == "not_attempted_empty_reference_set"


def test_delta_only_plan_bulk_lookup_excludes_hundreds_of_carried_parents(environment):
    intake, views, passages, root = environment
    old_groups = {}
    component = "d" * 64
    ready_rows = {}
    for number in range(400):
        mid = digest(("baseline-" + str(number)).encode())
        sources = tuple(
            Source(
                filename=name,
                sha256=digest((mid + name).encode()),
                size=1,
                archive_id=uuid4(),
                object_path="objects/0000",
            )
            for name in ("body.txt", "complete.json", "message.msg")
        )
        old_groups[mid] = sources
        ready_rows[mid] = (
            "previously verified original",
            next(s for s in sources if s.filename == "body.txt"),
        )
    old_snapshot = snapshot(intake, old_groups)
    passages.seed(component, ready_rows)
    old_id = views.start_view(
        intake.scope,
        old_snapshot.checkpoint,
        {mid: rp.source_fingerprint(srcs) for mid, srcs in old_groups.items()},
    )["view_id"]
    for mid, sources in old_groups.items():
        record = digest(("record-" + mid).encode())
        body_source = next(s for s in sources if s.filename == "body.txt")
        views.register_record(record, mid, rp.source_fingerprint(sources), body_source, [])
        views.put_member(old_id, mid, record, component)
    views.complete_view(old_id, expected_snapshot_sha=old_snapshot.checkpoint)
    new = {digest(("delta-" + str(i)).encode()): None for i in range(41)}
    for mid in new:
        new[mid] = artifacts(intake.archive, mid)
    intake.current = snapshot(intake, {**old_groups, **new})
    result = rp.process_latest(intake, views, passages, root)
    assert result["state"] == "current" and result["attempted_messages"] == 41
    assert views.bulk_calls == [set(new)]
    assert len(passages.data) == 2
    assert len(passages.index_calls) == 41
    plan = json.loads((root / "plans" / (result["view_id"] + ".json")).read_text())["plan"]
    assert len(plan["components"]) == 1
    assert set(plan["assignments"]) == set(new)
    assert len(list((root / "records").glob("*.json"))) == 41


def test_content_hash_record_locator_still_requires_logical_parent(environment):
    intake, views, passages, root = environment
    mid = digest(b"one-parent")
    intake.current = snapshot(intake, {mid: artifacts(intake.archive, mid)})
    assert rp.process_latest(intake, views, passages, root)["state"] == "current"
    record_sha = views.views[views.active]["members"][mid][0]
    with pytest.raises(rp.RagProcessError, match="rag_record_identity_mismatch"):
        rp.read_record(root, digest(b"other-parent"), record_sha)
