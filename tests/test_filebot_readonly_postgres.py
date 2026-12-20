import json
from pathlib import Path

import pytest

from pao.filebot_contracts import WorkflowError
from pao.filebot_exec import run_once
from pao.filebot_review import notify, prepare
from pao.filebot_wire import dispatch
from pao.intake_models import IntakeError
from tests import test_chat_postgres as chat_tests
from tests import test_filebot_postgres as workflow_tests
from tests import test_intake_postgres as intake_tests
from tests.test_export_worker import legacy_fixture
from tests.test_filebot_contracts import policy
from tests.test_filebot_exec import events, fixture, metadata, private

pytestmark = pytest.mark.integration


@pytest.fixture
def workflows():
    yield from workflow_tests.store.__wrapped__()


@pytest.fixture
def intake(tmp_path):
    yield from intake_tests.intake.__wrapped__(tmp_path)


@pytest.fixture
def chat():
    yield from chat_tests.store.__wrapped__()


def enrolled(tmp_path, workflows, intake):
    settings, sample, _ = fixture(tmp_path)
    p = policy(
        session_uri=None, agent_profile=sample.agent_profile, worker_binding=settings.worker_binding
    )
    settings = settings.model_copy(update={"policy_sha256": p.digest})
    message = "b" * 64
    legacy_fixture(intake.source, message)
    notice = intake.scan()
    intake.upload(notice)
    intake.store.finish(notice.notice_id())
    grant_path = private(tmp_path / "grant.json", intake.grant.model_dump_json())
    dsn = private(tmp_path / "intake-dsn", intake.dsn)
    config = private(
        tmp_path / "intake-settings.json",
        json.dumps(
            {
                "database_url_file": str(dsn),
                "archive_root": str(intake.archive),
                "grant_file": str(grant_path),
            }
        ),
    )
    workflows.intake_settings_file = str(config)
    result = prepare(workflows, p, intake.store, notice.notice_id(), [message])
    h, _ = workflows.pending_handoff(result["run_id"])
    return settings, p, h, notice, grant_path


def test_verified_packet_fresh_worker_to_existing_owner_report_queue(
    tmp_path, workflows, intake, chat, monkeypatch
):
    settings, p, h, notice, _ = enrolled(tmp_path, workflows, intake)
    assert h.documents and h.documents[0].text
    assert (
        prepare(workflows, p, intake.store, notice.notice_id(), ["b" * 64])["code"]
        == "filebot_review_already_recorded"
    )
    with pytest.raises(WorkflowError, match="summary_not_ready"):
        notify(workflows, chat, h.run_id)
    calls = []

    class Wire:
        def call(self, action, **fields):
            calls.append(action)
            return dispatch(
                workflows,
                p,
                {
                    **fields,
                    "action": action,
                    "worker_binding": p.worker_binding,
                    "policy_sha256": p.digest,
                },
                dispatch_enabled=True,
            )

    result = {
        "run_id": str(h.run_id),
        "handoff_sha256": h.digest,
        "items": [
            {
                "kind": "missing_detail",
                "text": "Synthetic attachment contents need a separate review.",
                "source_refs": [h.documents[0].source_ref],
                "source_date": None,
                "deadline": "2027-01-09T17:00:00Z",
            }
        ],
        "duplicates_skipped": 0,
        "ledger_reused": True,
        "external_replies_sent": False,
        "inventory_upload_recorded": False,
        "owner_review_required": True,
    }
    monkeypatch.setattr(
        "pao.filebot_exec.subprocess.run",
        metadata,
    )

    class Child:
        returncode = 0

        def __init__(self, args, **kwargs):
            assert calls[-1] == "begin"
            Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(result))
            kwargs["stdout"].write("\n".join(map(json.dumps, events(result))).encode())

        def poll(self):
            return 0

    monkeypatch.setattr("pao.filebot_exec.subprocess.Popen", Child)
    assert run_once(settings, Wire())["code"] == "filebot_readonly_summary_received"
    assert workflows.status(h.run_id)["state"] == "awaiting_owner_review"
    assert notify(workflows, chat, h.run_id)["code"] == "report_queued"
    assert notify(workflows, chat, h.run_id)["state"] == "ready"
    with chat.connect() as c:
        rows = c.execute("SELECT reply,kind FROM pao_chat.inbox").fetchall()
    assert len(rows) == 1 and rows[0]["kind"] == "control"
    assert "draft review" in rows[0]["reply"] and "no filing performed" in rows[0]["reply"]
    assert "Proposed deadline: 2027-01-09 09:00 PST" in rows[0]["reply"]
    with pytest.raises(WorkflowError, match="ack_conflict"):
        workflows.acknowledge_handoff(
            h.run_id, h.digest, h.turn_id, "host_turn_accepted", ledger_snapshot_sha256="f" * 64
        )


def test_revoked_or_changed_material_never_reaches_worker(tmp_path, workflows, intake):
    _, p, h, _, grant_path = enrolled(tmp_path, workflows, intake)
    request = {"action": "pending", "worker_binding": p.worker_binding, "policy_sha256": p.digest}
    packet = dispatch(workflows, p, request, dispatch_enabled=True)
    assert packet["handoff"]["documents"]
    private(grant_path, intake.grant.model_copy(update={"enabled": False}).model_dump_json())
    with pytest.raises(IntakeError, match="authorized"):
        dispatch(workflows, p, request, dispatch_enabled=True)
    private(grant_path, intake.grant.model_dump_json())
    # Direct original corruption is separately covered by the existing source-resolver suite;
    # here the persisted packet is tampered without updating its original source bytes.
    with workflows.connection() as c:
        c.execute(
            "UPDATE pao_filebot.handoffs SET handoff=jsonb_set(handoff,'{documents,0,text}','\"forged text\"') WHERE run_id=%s",
            (h.run_id,),
        )
    with pytest.raises(WorkflowError, match="handoff_corrupt"):
        dispatch(workflows, p, request, dispatch_enabled=True)


@pytest.mark.parametrize(
    "raw,expected",
    [
        (b"password: synthetic-not-real", "source_requires_owner_review"),
        (b"\xff\xfe", "body_encoding_invalid"),
    ],
)
def test_credential_markers_and_invalid_encoding_block_model_material(intake, raw, expected):
    from datetime import UTC, datetime

    from pao.filebot_material import body_document

    message = "b" * 64
    legacy_fixture(intake.source, message)
    (intake.source / message / "body.txt").write_bytes(raw)
    notice = intake.scan()
    intake.upload(notice)
    intake.store.finish(notice.notice_id())
    with pytest.raises(WorkflowError, match=expected):
        body_document(intake.store, notice.notice_id(), message, collected_at=datetime.now(UTC))


def test_utf8_prefix_boundary_is_declared_truncated_not_corrupted(intake):
    from datetime import UTC, datetime

    from pao.filebot_material import body_document

    message = "b" * 64
    legacy_fixture(intake.source, message)
    (intake.source / message / "body.txt").write_text("x" * 11999 + "€" * 2, encoding="utf-8")
    notice = intake.scan()
    intake.upload(notice)
    intake.store.finish(notice.notice_id())
    document, _ = body_document(
        intake.store, notice.notice_id(), message, collected_at=datetime.now(UTC)
    )
    assert document.truncated and document.text == "x" * 11999


@pytest.mark.parametrize("case", ["empty", "encoding", "credential", "revoked", "stale"])
def test_rejected_material_never_reserves_a_collection_slot(tmp_path, workflows, intake, case):
    _, sample, _ = fixture(tmp_path)
    p = policy(session_uri=None, agent_profile=sample.agent_profile)
    message = "b" * 64
    legacy_fixture(intake.source, message)
    raw = {"empty": b"", "encoding": b"\xff", "credential": b"password: example"}.get(case)
    if raw is not None:
        (intake.source / message / "body.txt").write_bytes(raw)
    notice = intake.scan()
    intake.upload(notice)
    intake.store.finish(notice.notice_id())
    if case == "revoked":
        intake.grant = intake.grant.model_copy(update={"enabled": False})
    if case == "stale":
        legacy_fixture(intake.source, "c" * 64)
        latest = intake.scan()
        intake.upload(latest)
        intake.store.finish(latest.notice_id())
    with pytest.raises((WorkflowError, IntakeError)):
        prepare(workflows, p, intake.store, notice.notice_id(), [message])
    with workflows.connection() as c:
        assert c.execute("SELECT count(*) FROM pao_filebot.runs").fetchone()[0] == 0
    intake.grant = intake.grant.model_copy(update={"enabled": True})
    legacy_fixture(intake.source, "d" * 64)
    good = intake.scan()
    intake.upload(good)
    intake.store.finish(good.notice_id())
    assert (
        prepare(workflows, p, intake.store, good.notice_id(), ["d" * 64])["code"]
        == "filebot_review_pending"
    )
