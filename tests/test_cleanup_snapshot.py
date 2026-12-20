"""Synthetic accepted checkpoint pinning; no live files or connections."""

import hashlib
import json

import pytest

from pao.cleanup_snapshot import make_manifest, pin_snapshot
from pao.schema import connect
from tests.test_intake_postgres import intake  # noqa: F401


@pytest.mark.integration
def test_pin_exact_ready_checkpoint_without_changing_state(intake, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("pao.cleanup_snapshot.load_intake", lambda _: intake.store)
    destination = tmp_path / "manifest.json"
    checkpoint = intake.store.checkpoint()
    stats = intake.knowledge.stats(intake.baseline_sha)
    result = pin_snapshot(None, destination)
    assert result == {
        "status": "pinned",
        "messages": 1,
        "manifest_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
    }
    data = json.loads(destination.read_bytes())
    assert data["inventory_sha256"] == intake.baseline_sha
    assert data["inventory"] == intake.baseline.model_dump(mode="json")
    assert data["messages"][0]["sources"] == intake.baseline_sources[intake.message.name]
    assert intake.store.checkpoint() == checkpoint
    assert intake.knowledge.stats(intake.baseline_sha) == stats
    with pytest.raises(FileExistsError):
        pin_snapshot(None, destination)


@pytest.mark.integration
def test_pin_refuses_partial_knowledge_before_writing(intake, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("pao.cleanup_snapshot.load_intake", lambda _: intake.store)
    with connect(intake.dsn) as c:
        c.execute("UPDATE pao_knowledge.inventories SET ready=false")
    destination = tmp_path / "manifest.json"
    with pytest.raises(ValueError, match="cleanup_snapshot_not_ready"):
        pin_snapshot(None, destination)
    assert not destination.exists()


@pytest.mark.integration
def test_pin_never_writes_an_unreadable_oversized_manifest(intake, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("pao.cleanup_snapshot.load_intake", lambda _: intake.store)
    monkeypatch.setattr("pao.cleanup_trial.MANIFEST_LIMIT", 1)
    destination = tmp_path / "manifest.json"
    with pytest.raises(ValueError, match="cleanup_snapshot_manifest_limit"):
        pin_snapshot(None, destination)
    assert not destination.exists()


@pytest.mark.integration
def test_pin_rejects_omitted_sources_and_wrong_checkpoint(intake):  # noqa: F811
    inventory = intake.baseline.model_dump(mode="json")
    with pytest.raises(ValueError, match="cleanup_snapshot_mismatch"):
        make_manifest(intake.baseline_sha, inventory, {})
    with pytest.raises(ValueError, match="cleanup_snapshot_mismatch"):
        make_manifest("f" * 64, inventory, {})


@pytest.mark.integration
@pytest.mark.parametrize(
    "field,value", [("filename", "other.txt"), ("sha256", "f" * 64), ("size", 9000)]
)
def test_same_membership_with_changed_artifact_binding_is_rejected(intake, field, value):  # noqa: F811
    inventory = intake.baseline.model_dump(mode="json")
    sources = {
        item.relative: dict(
            next(
                source
                for source in intake.baseline_sources[item.message_id]
                if source["filename"] == item.name
            )
        )
        for item in intake.baseline.files
    }
    sources[intake.baseline.files[0].relative][field] = value
    with pytest.raises(ValueError):
        make_manifest(intake.baseline_sha, inventory, sources)
