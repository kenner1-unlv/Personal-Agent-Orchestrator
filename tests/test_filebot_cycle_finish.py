"""Finite finish validation and disposable PostgreSQL lifecycle; synthetic sources only."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.filebot_contracts import WorkflowError
from pao.filebot_cycle_finish import CycleFinishReport, finish_cycle, report_key
from pao.filebot_notify_wire import OUTAGE_TEXT
from pao.filebot_store import FilebotStore
from pao.ingestion_report import enqueue_control
from tests import test_intake_postgres as intake_tests
from tests.test_filebot_contracts import policy

COUNTS = {
    "candidates": 1,
    "verified_uploads": 0,
    "duplicates": 0,
    "held": 0,
    "uncertain": 0,
    "pending_auth": 1,
    "processed": 0,
}


def report_values():
    run = uuid4()
    return {
        "run_id": str(run),
        "lease_fence": 1,
        "intake_notice_id": "a" * 64,
        "inventory_sha256": "b" * 64,
        "queue_snapshot_sha256": "c" * 64,
        "owner_report_key": report_key(run),
        "status": "authentication_required",
        "counts": dict(COUNTS),
        "source_refs": ["d" * 64],
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("lease_fence", 0),
        ("lease_fence", True),
        ("run_id", "invalid"),
        ("intake_notice_id", "invalid"),
        ("queue_snapshot_sha256", "invalid"),
        ("owner_report_key", "untrusted"),
        ("status", "completed"),
        ("source_refs", ["d" * 64] * 26),
    ],
)
def test_report_strict_finite_validation(field, value):
    report = report_values()
    report[field] = value
    with pytest.raises(ValueError):
        CycleFinishReport.model_validate_json(json.dumps(report))


def test_report_disallows_model_completion_claim_and_unbounded_counts():
    report = report_values()
    report["business_filing_completed"] = True
    with pytest.raises(ValueError):
        CycleFinishReport.model_validate_json(json.dumps(report))
    del report["business_filing_completed"]
    report["counts"]["verified_uploads"] = 100001
    with pytest.raises(ValueError):
        CycleFinishReport.model_validate_json(json.dumps(report))


@pytest.fixture
def cycle(tmp_path):
    yield from intake_tests.intake.__wrapped__(tmp_path)


def setup_cycle(cycle):
    workflows = FilebotStore(cycle.dsn)
    workflows.initialize()
    chat = ChatStore(cycle.dsn, Owner(101, 202))
    chat.install()
    p = policy()
    run = workflows.enqueue(p, "synthetic-finite-cycle")
    fence = workflows.claim(run, p.digest)
    notice = cycle.scan()
    receipt = cycle.store.notice(notice)["receipt"]
    key = report_key(run)
    enqueue_control(chat, key, OUTAGE_TEXT)
    digest = next(
        item.sha256 for item in cycle.baseline.files if item.name.startswith("attachment-")
    )
    report = CycleFinishReport.model_validate_json(
        json.dumps(
            {
                "run_id": str(run),
                "lease_fence": fence,
                "intake_notice_id": notice.notice_id(),
                "inventory_sha256": receipt["snapshot_sha256"],
                "queue_snapshot_sha256": "c" * 64,
                "owner_report_key": key,
                "status": "authentication_required",
                "counts": COUNTS,
                "source_refs": [digest],
            }
        )
    )
    return workflows, chat, p, report


@pytest.mark.integration
def test_finite_collection_stops_without_filing_claim_and_exact_lost_ack_replay(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    result = finish_cycle(workflows, cycle.store, chat, p, report)
    event = result["outcome"]
    assert result["code"] == "finite_cycle_recorded"
    assert event["evidence_level"] == "reported_worker_not_verified_final"
    assert event["collection_loop_finished"] and not event["business_filing_completed"]
    assert not event["delivery_verified"] and event["owner_review_required"]
    assert event["source_bindings"][0]["sha256"] == report.source_refs[0]
    assert event["receipt"]["code"] == "no_observed_changes"
    replay = finish_cycle(workflows, cycle.store, chat, p, report)
    assert replay["code"] == "finite_cycle_already_recorded" and replay["outcome"] == event
    with workflows.connection() as c:
        row = c.execute(
            "SELECT state,events,lease_until FROM pao_filebot.runs WHERE id=%s", (report.run_id,)
        ).fetchone()
    assert row[0] == "authentication_required" and row[2] is None
    assert len([e for e in row[1] if isinstance(e, dict)]) == 1
    assert workflows.enqueue(p, "synthetic-next-week") != report.run_id
    changed = report.model_copy(update={"queue_snapshot_sha256": "f" * 64})
    with pytest.raises(WorkflowError, match="finite_cycle_finish_conflict"):
        finish_cycle(workflows, cycle.store, chat, p, changed)


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind",
    [
        "expired_lease",
        "expired_total",
        "wrong_fence",
        "revoked",
        "expired_grant",
        "stale_inventory",
        "wrong_source",
        "report_missing",
        "report_failed",
        "wrong_owner",
    ],
)
def test_finite_finish_gates_do_not_terminalize_workflow(cycle, kind):
    workflows, chat, p, report = setup_cycle(cycle)
    if kind in {"expired_lease", "expired_total"}:
        expression = (
            "lease_until=now()-interval '1 second'"
            if kind == "expired_lease"
            else "collection_started_at=now()-interval '1 day'"
        )
        with workflows.connection() as c:
            c.execute(
                "UPDATE pao_filebot.runs SET " + expression + " WHERE id=%s", (report.run_id,)
            )
    elif kind == "wrong_fence":
        report = report.model_copy(update={"lease_fence": report.lease_fence + 1})
    elif kind == "revoked":
        cycle.grant = cycle.grant.model_copy(update={"enabled": False})
    elif kind == "expired_grant":
        cycle.grant = cycle.grant.model_copy(
            update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)}
        )
    elif kind == "stale_inventory":
        report = report.model_copy(update={"inventory_sha256": "f" * 64})
    elif kind == "wrong_source":
        report = report.model_copy(update={"source_refs": ("f" * 64,)})
    else:
        with chat.connect() as c:
            if kind == "report_missing":
                c.execute("DELETE FROM pao_chat.inbox")
                c.execute("UPDATE pao_chat.settings SET paused=true")
            elif kind == "report_failed":
                c.execute("UPDATE pao_chat.inbox SET state='failed'")
            else:
                c.execute("UPDATE pao_chat.settings SET user_id=999")
    with pytest.raises(ValueError):
        finish_cycle(workflows, cycle.store, chat, p, report)
    with workflows.connection() as c:
        assert c.execute(
            "SELECT state,summary FROM pao_filebot.runs WHERE id=%s", (report.run_id,)
        ).fetchone() == ("collecting", None)


@pytest.mark.integration
def test_exact_replay_still_rechecks_current_authority_and_owner_receipt(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    finish_cycle(workflows, cycle.store, chat, p, report)
    cycle.grant = cycle.grant.model_copy(update={"enabled": False})
    with pytest.raises(ValueError):
        finish_cycle(workflows, cycle.store, chat, p, report)
    cycle.grant = cycle.grant.model_copy(update={"enabled": True})
    with chat.connect() as c:
        c.execute("UPDATE pao_chat.inbox SET state='cancelled'")
    with pytest.raises(ValueError):
        finish_cycle(workflows, cycle.store, chat, p, report)


@pytest.mark.integration
@pytest.mark.parametrize("state", ["ready", "sending", "sent", "uncertain"])
def test_existing_outbox_receipt_states_do_not_claim_delivery(cycle, state):
    workflows, chat, p, report = setup_cycle(cycle)
    with chat.connect() as c:
        c.execute("UPDATE pao_chat.inbox SET state=%s", (state,))
    result = finish_cycle(workflows, cycle.store, chat, p, report)
    assert result["outcome"]["owner_report_state_observed"] == state
    assert result["outcome"]["delivery_verified"] is False


@pytest.mark.integration
def test_ready_archive_receipt_and_original_refs_are_preserved(cycle):
    from tests.test_export_worker import legacy_fixture

    workflows, chat, p, report = setup_cycle(cycle)
    legacy_fixture(cycle.source, "e" * 64)
    notice = cycle.scan()
    cycle.upload(notice)
    receipt = cycle.store.finish(notice.notice_id())
    report = report.model_copy(
        update={
            "intake_notice_id": notice.notice_id(),
            "inventory_sha256": receipt["snapshot_sha256"],
        }
    )
    result = finish_cycle(workflows, cycle.store, chat, p, report)
    assert result["outcome"]["receipt"]["code"] == "intake_ready"
    assert len(result["outcome"]["source_bindings"]) == 2
    assert not result["outcome"]["business_filing_completed"]


@pytest.mark.integration
def test_grant_revoked_during_checks_does_not_finish(cycle, monkeypatch):
    import pao.filebot_cycle_finish as module

    workflows, chat, p, report = setup_cycle(cycle)
    actual = module._outbox

    def revoke(*args):
        result = actual(*args)
        cycle.grant = cycle.grant.model_copy(update={"enabled": False})
        return result

    monkeypatch.setattr(module, "_outbox", revoke)
    with pytest.raises(ValueError):
        finish_cycle(workflows, cycle.store, chat, p, report)
    with workflows.connection() as c:
        assert (
            c.execute(
                "SELECT state FROM pao_filebot.runs WHERE id=%s", (report.run_id,)
            ).fetchone()[0]
            == "collecting"
        )


@pytest.mark.integration
def test_auth_wait_reuses_existing_transition_notification_no_per_run_alert(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    stable_key = "pao-filebot-summary:" + "e" * 64
    with chat.connect() as c:
        c.execute("DELETE FROM pao_chat.inbox")
    enqueue_control(chat, stable_key, OUTAGE_TEXT)
    report = report.model_copy(update={"owner_report_key": stable_key})
    result = finish_cycle(workflows, cycle.store, chat, p, report)
    assert result["outcome"]["report"]["owner_report_key"] == stable_key
    with chat.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 1


@pytest.mark.integration
def test_auth_cannot_reuse_arbitrary_prior_summary(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    stable_key = "pao-filebot-summary:" + "e" * 64
    enqueue_control(chat, stable_key, "Unrelated prior owner summary")
    report = report.model_copy(update={"owner_report_key": stable_key})
    with pytest.raises(WorkflowError, match="finite_cycle_auth_report_mismatch"):
        finish_cycle(workflows, cycle.store, chat, p, report)


@pytest.mark.integration
def test_normal_finish_requires_run_specific_owner_report_key(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    changed = report.model_copy(
        update={
            "status": "awaiting_owner_review",
            "owner_report_key": "pao-filebot-summary:" + "e" * 64,
        }
    )
    with pytest.raises(WorkflowError, match="finite_cycle_policy_or_report_key_invalid"):
        finish_cycle(workflows, cycle.store, chat, p, changed)


@pytest.mark.integration
def test_normal_finite_finish_is_owner_review_not_filing_completion(cycle):
    workflows, chat, p, report = setup_cycle(cycle)
    report = report.model_copy(update={"status": "awaiting_owner_review"})
    outcome = finish_cycle(workflows, cycle.store, chat, p, report)["outcome"]
    assert outcome["status"] == "awaiting_owner_review"
    assert outcome["business_filing_completed"] is False


@pytest.mark.integration
def test_lease_expiry_during_transaction_checked_against_real_clock(cycle, monkeypatch):
    import time

    import pao.filebot_cycle_finish as module

    workflows, chat, p, report = setup_cycle(cycle)
    actual = module._outbox

    def delay(*args):
        result = actual(*args)
        with workflows.connection() as c:
            c.execute(
                "UPDATE pao_filebot.runs SET lease_until=clock_timestamp()+interval '100 milliseconds' "
                "WHERE id=%s",
                (report.run_id,),
            )
        time.sleep(0.15)
        return result

    monkeypatch.setattr(module, "_outbox", delay)
    with pytest.raises(WorkflowError, match="filebot_lease_invalid"):
        finish_cycle(workflows, cycle.store, chat, p, report)
    with workflows.connection() as c:
        assert (
            c.execute(
                "SELECT state FROM pao_filebot.runs WHERE id=%s", (report.run_id,)
            ).fetchone()[0]
            == "collecting"
        )


@pytest.mark.integration
def test_lost_finish_ack_replays_exact_receipt_after_later_real_intake(cycle):
    from tests.test_export_worker import legacy_fixture

    workflows, chat, p, report = setup_cycle(cycle)
    first = finish_cycle(workflows, cycle.store, chat, p, report)
    with workflows.connection() as c:
        before = c.execute(
            "SELECT state,events,summary,lease_until,updated_at FROM pao_filebot.runs WHERE id=%s",
            (report.run_id,),
        ).fetchone()
    legacy_fixture(cycle.source, "e" * 64)
    later = cycle.scan()
    cycle.upload(later)
    receipt = cycle.store.finish(later.notice_id())
    assert receipt["snapshot_sha256"] != report.inventory_sha256
    replay = finish_cycle(workflows, cycle.store, chat, p, report)
    assert replay == {"code": "finite_cycle_already_recorded", "outcome": first["outcome"]}
    with workflows.connection() as c:
        assert (
            c.execute(
                "SELECT state,events,summary,lease_until,updated_at FROM pao_filebot.runs "
                "WHERE id=%s",
                (report.run_id,),
            ).fetchone()
            == before
        )
    with chat.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 1
    changed = report.model_copy(update={"queue_snapshot_sha256": "f" * 64})
    with pytest.raises(WorkflowError, match="finite_cycle_finish_conflict"):
        finish_cycle(workflows, cycle.store, chat, p, changed)


@pytest.mark.integration
@pytest.mark.parametrize("change", ["revoked", "scope_changed", "wrong_owner"])
def test_historical_finish_replay_still_requires_current_same_authority(cycle, change):
    from tests.test_export_worker import legacy_fixture

    workflows, chat, p, report = setup_cycle(cycle)
    finish_cycle(workflows, cycle.store, chat, p, report)
    legacy_fixture(cycle.source, "e" * 64)
    later = cycle.scan()
    cycle.upload(later)
    cycle.store.finish(later.notice_id())
    if change == "revoked":
        cycle.grant = cycle.grant.model_copy(update={"enabled": False})
    elif change == "scope_changed":
        cycle.grant = cycle.grant.model_copy(
            update={"max_changed_bytes": cycle.grant.max_changed_bytes + 1}
        )
    else:
        with chat.connect() as c:
            c.execute("UPDATE pao_chat.settings SET chat_id=999")
    with pytest.raises(ValueError):
        finish_cycle(workflows, cycle.store, chat, p, report)
    with workflows.connection() as c:
        events = c.execute(
            "SELECT events FROM pao_filebot.runs WHERE id=%s", (report.run_id,)
        ).fetchone()[0]
    assert (
        len(
            [
                event
                for event in events
                if isinstance(event, dict) and event.get("type") == "finite_cycle_outcome"
            ]
        )
        == 1
    )
