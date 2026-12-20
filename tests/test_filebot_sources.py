"""Only synthetic mail fixtures in an explicitly disposable PostgreSQL database."""

from datetime import UTC, datetime

import pytest

from pao.filebot_contracts import WorkflowError
from pao.filebot_sources import resolve_message as resolve_original
from tests.test_export_worker import legacy_fixture

pytest_plugins = ["tests.test_intake_postgres"]

pytestmark = pytest.mark.integration


def resolve_message(store, notice_id, message_id):
    # A controller supplies its persisted run timestamp, not the wall clock on every lookup.
    return resolve_original(
        store, notice_id, message_id, collected_at=datetime(2026, 1, 1, tzinfo=UTC)
    )


def ready(h):
    legacy_fixture(h.source, "b" * 64)
    notice = h.scan()
    h.upload(notice)
    return notice


def test_receiving_prefix_is_not_admitted(intake):
    notice = ready(intake)
    with pytest.raises(WorkflowError, match="not_ready"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)


def test_ready_message_has_exact_original_and_attachment_refs(intake):
    notice = ready(intake)
    receipt = intake.store.finish(notice.notice_id())
    assert receipt["code"] == "intake_ready"
    objects = resolve_message(intake.store, notice.notice_id(), "b" * 64)
    assert len(objects) == 4
    assert [o.reference for o in resolve_message(intake.store, notice.notice_id(), "b" * 64)] == [
        o.reference for o in objects
    ]
    assert len({o.reference.reference_id for o in objects}) == 4
    assert all(o.path.is_file() and o.reference.receipt_verified for o in objects)
    assert all(o.reference.source_date is None for o in objects)
    objects[0].path.write_bytes(b"synthetic tampering")
    with pytest.raises(WorkflowError, match="original_changed"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)


def test_missing_receipt_and_revoked_scope_fail_closed(intake):
    notice = ready(intake)
    intake.store.finish(notice.notice_id())
    with intake.store.connection() as c:
        c.execute("DELETE FROM pao_intake.batches WHERE notice_id=%s", (notice.notice_id(),))
    with pytest.raises(WorkflowError, match="receipt_required"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)
    intake.grant = intake.grant.model_copy(update={"enabled": False})
    with pytest.raises(ValueError, match="not_authorized"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)


def test_stale_snapshot_is_not_substituted_and_manifest_changes_fail(intake):
    notice = ready(intake)
    intake.store.finish(notice.notice_id())
    objects = resolve_message(intake.store, notice.notice_id(), "b" * 64)
    legacy_fixture(intake.source, "c" * 64)
    newer = intake.scan()
    intake.upload(newer)
    intake.store.finish(newer.notice_id())
    with pytest.raises(WorkflowError, match="receipt_mismatch"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)
    manifest = intake.archive / str(objects[0].reference.archive_id) / "manifest.json"
    manifest.write_bytes(b"synthetic corrupt manifest")
    with pytest.raises(WorkflowError, match="original_changed"):
        resolve_message(intake.store, newer.notice_id(), "b" * 64)


def test_receipt_batch_membership_cannot_be_forged(intake):
    notice = ready(intake)
    intake.store.finish(notice.notice_id())
    with intake.store.connection() as c:
        c.execute(
            "UPDATE pao_intake.batches SET receipt=jsonb_set(receipt,'{batch_index}','999') WHERE notice_id=%s",
            (notice.notice_id(),),
        )
    with pytest.raises(WorkflowError, match="batch_membership"):
        resolve_message(intake.store, notice.notice_id(), "b" * 64)


def test_missing_original_never_exposes_private_path_in_error(intake):
    notice = ready(intake)
    intake.store.finish(notice.notice_id())
    objects = resolve_message(intake.store, notice.notice_id(), "b" * 64)
    objects[0].path.unlink()
    with pytest.raises(WorkflowError) as result:
        resolve_message(intake.store, notice.notice_id(), "b" * 64)
    assert str(result.value) == "filebot_source_unavailable"
