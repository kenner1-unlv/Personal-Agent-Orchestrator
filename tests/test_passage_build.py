"""Synthetic accepted-record adapter tests; actual store/recovery has separate PG coverage."""

import json
import time

import pytest

from pao.cleanup_trial import run_trial
from pao.passage_build import CandidateBuildError, build_candidate
from pao.passage_store import PassageError
from tests.test_cleanup_trial import BODY, fixture
from tests.test_recovery import database  # noqa: F401


class Store:
    def __init__(self, *, completion_error=False):
        self.expected = []
        self.parents = {}
        self.ready = False
        self.completion_error = completion_error
        self.deadline = None

    def start_candidate(self, candidate, expected):
        self.expected = expected

    def index_message(self, candidate, message, body, source):
        self.parents[message] = (body, source)

    def complete_candidate(self, candidate, *, deadline=None):
        self.deadline = deadline
        assert deadline is not None and deadline > time.monotonic()
        if self.completion_error:
            raise PassageError("passage_deadline")
        assert set(self.parents) == set(self.expected)
        self.ready = True

    def stats(self, candidate):
        return {
            "state": "ready" if self.ready else "building",
            "indexed_messages": len(self.parents),
        }


def prepared(tmp_path, *, bodies=None):
    manifest, archive, trial, paths = fixture(tmp_path, bodies=bodies)
    assert run_trial(manifest, archive, trial)["ready"]
    return manifest, archive, trial, paths


def test_full_original_body_and_provenance_enter_candidate_without_touching_originals(tmp_path):
    body = (
        BODY
        + "\n"
        + ("Synthetic previous correspondence. " * 2500)
        + "\nFinal SKU TEST-TAIL price EUR 17.90, not 71.90.\n"
    )
    manifest, archive, trial, paths = prepared(tmp_path, bodies=[body.encode()])
    before = {key: path.read_bytes() for key, path in paths.items()}
    store = Store()
    result = build_candidate(store, manifest, trial, archive, tmp_path / "candidate-report.json")
    assert result["status"] == "candidate_ready" and not result["promoted"]
    message = manifest.messages[0]
    indexed_body, source = store.parents[message.message_id]
    assert (
        indexed_body == body
        and len(indexed_body) > 64000
        and "EUR 17.90, not 71.90" in indexed_body
    )
    assert source.sha256 == message.sources[1].sha256
    assert result["rehashed_body_files"] == result["validated_messages"] == 1
    assert before == {key: path.read_bytes() for key, path in paths.items()}
    assert json.loads((tmp_path / "candidate-report.json").read_bytes())["summary"] == result


@pytest.mark.parametrize("tamper", ["canonical", "sources", "body_bytes"])
def test_changed_private_record_or_original_never_becomes_ready(tmp_path, tamper):
    manifest, archive, trial, paths = prepared(tmp_path)
    path = trial / "messages" / (manifest.messages[0].message_id + ".json")
    value = json.loads(path.read_bytes())
    if tamper == "canonical":
        value["canonical"]["original_text"] += "changed"
    elif tamper == "sources":
        value["sources"] = value["sources"][1:]
    else:
        body_path = paths[(manifest.messages[0].message_id, "body.txt")]
        original = body_path.read_bytes()
        body_path.write_bytes(b"X" + original[1:])
    path.write_text(json.dumps(value), encoding="utf-8")
    store = Store()
    result = build_candidate(store, manifest, trial, archive, tmp_path / "report.json")
    assert result["status"] == "candidate_partial" and result["failed_messages"] == 1
    assert not store.parents and not store.ready


def test_nonready_trial_rejected_before_candidate_admission(tmp_path):
    manifest, archive, trial, _ = prepared(tmp_path)
    path = trial / "report.json"
    value = json.loads(path.read_bytes())
    value["summary"]["ready"] = False
    path.write_text(json.dumps(value))
    store = Store()
    with pytest.raises(CandidateBuildError, match="candidate_trial_not_ready"):
        build_candidate(store, manifest, trial, archive, tmp_path / "report.json")
    assert not store.expected and not store.parents


def test_item_limit_does_not_finalize_partial_candidate(tmp_path):
    manifest, archive, trial, _ = prepared(tmp_path, bodies=[BODY.encode(), BODY.encode()])
    store = Store()
    result = build_candidate(
        store, manifest, trial, archive, tmp_path / "report.json", max_messages=1
    )
    assert result["status"] == "candidate_partial" and result["unprocessed_messages"] == 1
    assert len(store.parents) == 1 and not store.ready and store.deadline is None


def test_finalizer_receives_absolute_deadline_and_failure_cannot_report_ready(tmp_path):
    manifest, archive, trial, _ = prepared(tmp_path)
    store = Store(completion_error=True)
    result = build_candidate(store, manifest, trial, archive, tmp_path / "report.json")
    assert store.deadline is not None and result["completion_failed"]
    assert result["status"] == "candidate_partial" and not store.ready
    assert (
        json.loads((tmp_path / "report.json").read_bytes())["completion_error"]
        == "passage_deadline"
    )


def test_prior_report_or_archive_destination_is_never_overwritten(tmp_path):
    manifest, archive, trial, _ = prepared(tmp_path)
    existing = tmp_path / "report.json"
    existing.write_text("keep prior evidence")
    for path in (existing, trial / "new.json", archive / "new.json"):
        with pytest.raises(CandidateBuildError, match="candidate_report_invalid"):
            build_candidate(Store(), manifest, trial, archive, path)
    assert existing.read_text() == "keep prior evidence"


def test_missing_record_membership_refuses_candidate_before_body_reads(tmp_path):
    manifest, archive, trial, _ = prepared(tmp_path)
    path = trial / "messages" / (manifest.messages[0].message_id + ".json")
    path.unlink()
    store = Store()
    with pytest.raises(CandidateBuildError, match="candidate_trial_membership_mismatch"):
        build_candidate(store, manifest, trial, archive, tmp_path / "report.json")
    assert not store.expected


@pytest.mark.integration
def test_real_candidate_builder_indexes_tail_without_changing_legacy_index(tmp_path, database):  # noqa: F811
    from pao.knowledge import KnowledgeStore
    from pao.passage_store import PassageStore

    body = (
        BODY
        + "\n"
        + "Synthetic previous correspondence. " * 2500
        + "\nSKU SYN-TAIL confirmed USD 18.43, not 81.43.\n"
    )
    manifest, archive, trial, _ = prepared(tmp_path, bodies=[body.encode()])
    dsn, _ = database
    old = KnowledgeStore(dsn)
    old.initialize()
    message = manifest.messages[0]
    old.index_message(
        manifest.inventory_sha256,
        message.message_id,
        "b" * 64,
        {"subject": "synthetic baseline"},
        body,
        [value.model_dump(mode="json") for value in message.sources],
    )
    old.complete_inventory(manifest.inventory_sha256, [message.message_id])
    before = old.stats(manifest.inventory_sha256)
    assert old.search("SYN-TAIL", manifest.inventory_sha256) == []
    candidate = PassageStore(dsn)
    candidate.initialize()
    result = build_candidate(candidate, manifest, trial, archive, tmp_path / "build-report.json")
    assert result["status"] == "candidate_ready" and result["index"]["state"] == "ready"
    matches = candidate.search(result["candidate_id"], "What is the SYN-TAIL confirmed price?")
    assert any("18.43, not 81.43" in hit["text"] and hit["start"] > 64000 for hit in matches)
    assert old.stats(manifest.inventory_sha256) == before
    assert old.search("SYN-TAIL", manifest.inventory_sha256) == []
