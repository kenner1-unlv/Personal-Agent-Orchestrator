"""Real disposable PG + synthetic completed exports; no model/network/private corpus."""
# ruff: noqa: F811 -- imported pytest fixture is intentionally injected by name

import pytest

from pao.intake_worker import follow_rag, intake_once
from pao.passage_store import PassageStore
from pao.rag_bridge import RagPolicy
from pao.rag_process import process_latest
from pao.rag_views import RagError, ViewStore
from pao.schema import connect
from tests.test_export_worker import legacy_fixture
from tests.test_intake_postgres import intake  # noqa: F401


@pytest.mark.integration
def test_raw_delta_processes_incrementally_and_never_serves_obsolete_members(intake, tmp_path):
    root = tmp_path / "processing"
    root.mkdir(mode=0o700)
    passages, views = PassageStore(intake.dsn), ViewStore(intake.dsn)
    passages.initialize()
    views.initialize()
    initial = process_latest(intake.store, views, passages, root)
    assert initial["state"] == "current" and initial["derived_records"] == 1
    old_snapshot = intake.store.checkpoint()["snapshot_sha256"]
    with connect(intake.dsn) as c:
        old_rows = c.execute(
            "SELECT candidate_id,message_id,passage_id,body,search FROM pao_passages.passages"
        ).fetchall()
    old_cache = set((root / "records").iterdir())

    legacy_fixture(intake.source, "b" * 64)
    (intake.message / "body.txt").write_bytes(b"Revised arrival is now confirmed for July 29.")
    raw = intake_once(intake.settings, intake)
    assert raw["code"] == "intake_ready" and raw["indexed_changed_messages"] == 2
    target = intake.store.checkpoint()["snapshot_sha256"]
    assert target != old_snapshot
    assert views.stats(intake.grant.grant_id, target)["state"] != "current"
    with pytest.raises(RagError):
        views.search(intake.grant.grant_id, "body", expected_snapshot_sha=target)

    first = process_latest(intake.store, views, passages, root, max_messages=1)
    assert first["state"] == "pending" and first["attempted_messages"] == 1
    with pytest.raises(RagError):
        views.search(intake.grant.grant_id, "body", expected_snapshot_sha=target)
    second = process_latest(intake.store, views, passages, root, max_messages=1)
    assert second["state"] == "current" and second["attempted_messages"] == 1
    assert {
        hit["message_id"]
        for hit in views.search(intake.grant.grant_id, "body", expected_snapshot_sha=target)
    } == {"b" * 64}
    assert {
        hit["message_id"]
        for hit in views.search(
            intake.grant.grant_id, "Revised arrival", expected_snapshot_sha=target
        )
    } == {"a" * 64}
    with connect(intake.dsn) as c:
        assert (
            c.execute("SELECT count(*) FROM pao_passages.passages").fetchone()[0]
            == len(old_rows) + 2
        )
        for candidate, message, passage, body, vector in old_rows:
            assert c.execute(
                "SELECT body,search FROM pao_passages.passages WHERE candidate_id=%s AND message_id=%s AND passage_id=%s",
                (candidate, message, passage),
            ).fetchone() == (body, vector)
        assert c.execute("SELECT count(*) FROM pao_rag.documents").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pao_rag.record_attachments").fetchone()[0] == 3
    assert old_cache <= set((root / "records").iterdir())
    assert len(set((root / "records").iterdir()) - old_cache) == 2
    unchanged = process_latest(intake.store, views, passages, root)
    assert unchanged["state"] == "current" and unchanged["attempted_messages"] == 0


@pytest.mark.integration
def test_finite_authenticated_followthrough_uses_same_enrollment_and_no_upload_on_no_change(
    intake, tmp_path
):
    root = tmp_path / "processing"
    root.mkdir(mode=0o700)
    passages, views = PassageStore(intake.dsn), ViewStore(intake.dsn)
    passages.initialize()
    views.initialize()
    path = tmp_path / "rag-policy.json"
    path.write_text(
        RagPolicy(enabled=True, scope_id=intake.grant.grant_id, root=str(root)).model_dump_json()
    )
    path.chmod(0o600)
    intake.store.rag_settings_file = path
    digest = intake.settings.configuration_sha256()
    raw = intake_once(intake.settings, intake)
    assert raw["code"] == "no_observed_changes" and not raw["accepted"]
    result = follow_rag(intake.settings, intake, raw)
    assert result["code"] == "no_observed_changes" and not result["accepted"]
    assert result["rag"]["code"] == "rag_current" and result["rag"]["current"]
    assert result["rag"]["view"]["messages"] == 1
    assert intake.uploaded == [] and "accept" not in intake.actions
    assert intake.actions.count("rag_step") == 1
    assert intake.settings.configuration_sha256() == digest
    assert (
        views.stats(intake.grant.grant_id, intake.store.checkpoint()["snapshot_sha256"])["state"]
        == "current"
    )
