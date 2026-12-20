import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from tests import test_chat_postgres as chat_tests
from tests import test_intake_postgres as intake_tests


@pytest.fixture
def chat_store():
    yield from chat_tests.store.__wrapped__()


@pytest.fixture
def intake_fixture(tmp_path):
    yield from intake_tests.intake.__wrapped__(tmp_path)


from pao.chat import Conversation
from pao.ingestion_report import enqueue, render, verified_report
from pao.intake_models import IntakeError
from pao.intake_worker import intake_once


def receipt(**change):
    return {
        "code": "no_observed_changes",
        "notice_id": "a" * 64,
        "snapshot_sha256": "b" * 64,
        "accepted_changed_files": 0,
        "checkpoint_advanced": False,
        "observed_missing_files": 0,
        "incomplete_exports": 0,
        **change,
    }


def test_nothing_new_is_explicitly_folder_only_not_filing_or_sync_success():
    text = render(receipt())
    assert "Nothing new" in text and "exported-folder" in text and "filing has not run" in text
    text = render(receipt(code="intake_ready", checkpoint_advanced=True, accepted_changed_files=7))
    assert "7 new or updated files" in text and "not Outlook mailbox freshness" in text


@pytest.mark.parametrize(
    "patch",
    [
        {"observed_missing_files": 1},
        {"incomplete_exports": 1},
        {"body_decode_failures": 1},
        {"body_read_truncated": 1},
        {"code": "observed_source_gaps"},
        {"code": "incomplete_exports"},
    ],
)
def test_partial_results_never_claim_all_caught_up(patch):
    assert "attention" in render(receipt(**patch)) and "all caught up" not in render(
        receipt(**patch)
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"code": "intake_pending"},
        {"accepted_changed_files": True},
        {"accepted_changed_files": 3},
        {"incomplete_exports": -1},
        {"code": "intake_ready"},
        {"observed_missing_files": None},
    ],
)
def test_malformed_or_unfinished_receipts_refused(patch):
    with pytest.raises(IntakeError):
        render(receipt(**patch))


class Intake:
    data = receipt()
    state = "observed"
    snapshot = "b" * 64
    revoked = False

    @contextmanager
    def connection(self):
        class Connection:
            def execute(self, sql, params):
                self.row = (True,) if "SELECT ready" in sql else (0, 0, 0)
                return self

            def fetchone(self):
                return self.row

        yield Connection()

    def grant(self):
        return object()

    def _notice(self, c, notice_id, grant):
        return object(), None, self.state, None, self.data

    def _authorize(self, c, notice):
        if self.revoked:
            raise IntakeError("intake_not_authorized")

    def _folder(self, c, grant):
        from types import SimpleNamespace

        return self.snapshot, SimpleNamespace(files=()), None


def test_canonical_receipt_must_be_terminal_current_and_authorized():
    intake = Intake()
    assert verified_report(intake, "a" * 64) == render(receipt())
    for attr, value in [("state", "receiving"), ("snapshot", "c" * 64), ("revoked", True)]:
        old = getattr(intake, attr)
        setattr(intake, attr, value)
        with pytest.raises(IntakeError):
            verified_report(intake, "a" * 64)
        setattr(intake, attr, old)


@pytest.mark.integration
def test_existing_queue_sends_fixed_report_once_without_inference(chat_store):
    store = chat_store

    class NoModel:
        def authorize_delivery(self, text):
            pytest.fail("control report must not reach evidence/model provider")

    class Telegram:
        calls = 0

        def send(self, chat_id, text):
            assert chat_id == store.owner.chat_id and text == render(receipt())
            self.calls += 1
            return 123

    text = render(receipt())
    assert enqueue(store, "a" * 64, text)["code"] == "report_queued"
    assert enqueue(store, "a" * 64, text)["state"] == "ready"
    telegram = Telegram()
    app = Conversation(store, NoModel(), telegram)
    assert app.send_once()
    assert not app.send_once() and telegram.calls == 1
    assert enqueue(store, "a" * 64, text)["state"] == "sent"
    assert store.offset() == 0 and store.claim() is None


@pytest.mark.integration
def test_uncertain_delivery_cannot_be_requeued_after_restart(chat_store):
    store = chat_store
    text = render(receipt())
    enqueue(store, "a" * 64, text)
    assert store.outgoing() is not None
    store.recover()
    assert enqueue(store, "a" * 64, text)["state"] == "uncertain"
    assert store.outgoing() is None
    with pytest.raises(IntakeError, match="identity_conflict"):
        enqueue(store, "a" * 64, "different report")


@pytest.mark.integration
def test_pause_and_owner_binding_block_report_admission(chat_store):
    store = chat_store
    from pao.chat_identity import Owner
    from pao.chat_store import ChatStore

    with store.connect() as c:
        c.execute("UPDATE pao_chat.settings SET paused=true")
    assert enqueue(store, "a" * 64, render(receipt()))["code"] == "report_paused"
    wrong = ChatStore(store._dsn, Owner(999, 888))
    with pytest.raises(ValueError, match="owner_mismatch"):
        enqueue(wrong, "a" * 64, render(receipt()))


@pytest.mark.integration
def test_real_no_change_intake_receipt_reaches_existing_report_queue(intake_fixture, chat_store):
    from pao.intake_worker import intake_once

    h = intake_fixture
    result = intake_once(h.settings, h)
    assert result["code"] == "no_observed_changes" and h.uploaded == []
    text = verified_report(h.store, result["notice_id"])
    assert "Nothing new" in text
    assert enqueue(chat_store, result["notice_id"], text)["code"] == "report_queued"
    h.grant = h.grant.model_copy(update={"enabled": False})
    with pytest.raises(IntakeError):
        verified_report(h.store, result["notice_id"])


@pytest.mark.integration
def test_concurrent_report_requests_reserve_one_existing_queue_row(chat_store):
    def request(_):
        return enqueue(chat_store, "a" * 64, render(receipt()))["code"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(request, range(2)))
    assert sorted(results) == ["report_already_recorded", "report_queued"]
    with chat_store.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 1


@pytest.mark.integration
@pytest.mark.parametrize("flag", ["body_decode_failed", "body_read_truncated"])
def test_prior_checkpoint_warning_survives_no_change_then_fresh_checkpoint(intake_fixture, flag):
    h = intake_fixture
    # Seed canonical per-message warning, as recorded by the actual body indexer.
    with h.store.connection() as c:
        c.execute(
            "UPDATE pao_knowledge.documents SET metadata=metadata||%s::jsonb WHERE inventory_sha256=%s",
            (json.dumps({flag: True}), h.baseline_sha),
        )
    result = intake_once(h.settings, h)
    assert result["code"] == "no_observed_changes" and "body_decode_failures" not in result
    assert "warnings need attention" in verified_report(h.store, result["notice_id"])
    # A clean changed message advances the checkpoint but reuses the older warned document.
    from tests.test_export_worker import legacy_fixture

    legacy_fixture(h.source, "b" * 64)
    new_notice = h.scan()
    h.upload(new_notice)
    h.store.finish(new_notice.notice_id())
    assert "attention" in verified_report(h.store, new_notice.notice_id())
