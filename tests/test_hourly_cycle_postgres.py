"""Scheduled-equivalent finite pipeline on disposable PG and invented source bytes only.

The exporter is synthetic, Trello has no network transport, and the model must never
be called. This tests durable integration/recovery, not Outlook/hardware/live filing.
"""

import hashlib
import json
import sqlite3
from pathlib import Path
from uuid import UUID

import pytest

from pao import hourly_worker
from pao.automation_queue import AutomationQueue
from pao.automation_wire import dispatch
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.filebot_candidates import CandidateQueue
from pao.filebot_cycle_finish import finish_cycle, report_key
from pao.filebot_cycle_worker import CycleWorkerSettings, TrelloSSHSettings, run_worker
from pao.filebot_notify_wire import NotificationSSHSettings, NotifyWireSettings, load_broker
from pao.filebot_planner import CodexPlannerSettings
from pao.filebot_store import FilebotStore
from pao.hourly_cycle import HourlyCycleSettings, run
from pao.hourly_worker import HourlySettings, run_once
from pao.intake_worker import _write_private
from pao.trello_client import TrelloItem, TrelloResult, TrelloState
from tests import test_intake_postgres as intake_tests
from tests.test_export_worker import legacy_fixture
from tests.test_filebot_contracts import policy

pytestmark = pytest.mark.integration


@pytest.fixture
def intake(tmp_path):
    yield from intake_tests.intake.__wrapped__(tmp_path)


def private(path, data):
    path.write_text(data, encoding="utf-8")
    path.chmod(0o600)
    return str(path)


def save(path, value):
    return private(
        path, value.model_dump_json() if hasattr(value, "model_dump_json") else json.dumps(value)
    )


@pytest.mark.parametrize("lose_finish_ack", [False, True])
def test_finite_hourly_intake_hold_owner_report_and_finish_replay(
    intake, tmp_path, lose_finish_ack
):
    h = intake
    export_control = tmp_path / "hourly"
    cycle_control = tmp_path / "cycle-controller"
    model_jobs = tmp_path / "model-jobs"
    for root in (export_control, cycle_control, model_jobs):
        root.mkdir(mode=0o700)
    script = Path(
        private(tmp_path / "synthetic-exporter.ps1", "# invented exporter; never executed")
    )
    outlook = Path(private(tmp_path / "outlook.exe", "invented binary; never executed"))
    hourly = HourlySettings(
        control_root=export_control,
        export_root=h.source,
        exporter_script=script,
        outlook_executable=outlook,
        exporter_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
        adapter_sha256=hashlib.sha256(
            Path(hourly_worker.__file__).with_name("outlook_hourly.ps1").read_bytes()
        ).hexdigest(),
        ssh_alias="synthetic-controller",
        policy_sha256="0" * 64,
        worker_binding="0" * 64,
        profile_name="synthetic-profile",
        store_name="synthetic-store",
        execute_enabled=True,
    )
    trusted = policy(worker_binding=hourly.binding_digest)
    hourly = hourly.model_copy(
        update={"worker_binding": hourly.binding_digest, "policy_sha256": trusted.digest}
    )
    workflows = FilebotStore(h.dsn)
    workflows.initialize()
    queue = AutomationQueue(h.dsn)
    queue.initialize()
    # A manually admitted synthetic intent, not an enabled real schedule or Outlook task.
    intent = queue.request(trusted, manual=True)
    chat = ChatStore(h.dsn, Owner(101, 202))
    chat.install()
    owner_file = save(tmp_path / "owner.json", {"user_id": 101, "chat_id": 202, "next_offset": 0})
    database_file = private(tmp_path / "disposable-database.txt", h.dsn)
    absent_token = tmp_path / "DO-NOT-CREATE-OR-READ-token.txt"
    chat_settings = private(
        tmp_path / "chat.toml",
        "\n".join(
            [
                "owner_file=" + json.dumps(owner_file),
                "database_url_file=" + json.dumps(database_file),
                "token_file=" + json.dumps(str(absent_token)),
            ]
        ),
    )
    notify_settings = NotifyWireSettings(
        enabled=True,
        enrolled_principal="synthetic-worker",
        worker_binding=hourly.worker_binding,
        chat_settings_file=chat_settings,
        allowed_card_ids=("card1",),
    )
    notifications = load_broker(Path(save(tmp_path / "notify.json", notify_settings)))

    class NotifyAdapter:
        def call(self, action, **fields):
            return notifications.dispatch(
                {"action": action, "worker_binding": hourly.worker_binding, **fields},
                authenticated_principal="synthetic-worker",
            )

        def probe(self):
            return self.call("probe")

        def enqueue(self, key, text):
            return self.call("notify", key=key, text=text)

        def summary(self, key, **fields):
            return self.call("summary", key=key, **fields)

    class OrinClient:
        def __init__(self):
            self.drop = lose_finish_ack
            self.calls = []

        def call(self, action, **fields):
            self.calls.append(action)
            result = dispatch(
                queue,
                workflows,
                trusted,
                {
                    "action": action,
                    "worker_binding": hourly.worker_binding,
                    "policy_sha256": trusted.digest,
                    **fields,
                },
                worker_dispatch_enabled=True,
                cycle_finish=lambda report: finish_cycle(workflows, h.store, chat, trusted, report),
            )
            if action == "cycle_finish" and self.drop:
                self.drop = False
                raise OSError("synthetic lost finish acknowledgement after durable commit")
            return result

    index = tmp_path / "existing-filebot-index.sqlite"
    with sqlite3.connect(index) as connection:
        connection.executescript(
            "CREATE TABLE messages(id TEXT);CREATE TABLE attachments(path TEXT);"
            "CREATE TABLE trello_files(sha256 TEXT PRIMARY KEY,supplier TEXT,reference TEXT,"
            "status TEXT,card_url TEXT,attachment_id TEXT,attachment_url TEXT,source_path TEXT,"
            "uploaded_sha256 TEXT,representation TEXT);"
        )
    index.chmod(0o600)
    candidates = CandidateQueue(index, "synthetic-scope")
    candidates.install()
    ledger = save(
        tmp_path / "existing-ledger.json", {"bySha256": {}, "observedRemoteAttachments": {}}
    )
    rules = private(
        tmp_path / "trusted-rules.txt", "Synthetic Example Company routine filing only."
    )
    filing = CycleWorkerSettings(
        enabled=True,
        upload_enabled=True,
        intake_settings_file=save(tmp_path / "intake.json", h.settings),
        existing_index=str(index),
        ledger_file=ledger,
        cycle_root=str(h.control),
        scope="synthetic-scope",
        allowed_board_ids=("board1",),
        trello=TrelloSSHSettings(ssh_alias="synthetic-orin", worker_binding=hourly.worker_binding),
        planner=CodexPlannerSettings(
            codex_executable=str(tmp_path / "not-invoked-codex"),
            executable_sha256="e" * 64,
            job_root=str(model_jobs),
            enabled=True,
        ),
        rules_file=rules,
        rules_sha256=hashlib.sha256(Path(rules).read_bytes()).hexdigest(),
        company_scope="Synthetic Example Company only",
    )
    config = HourlyCycleSettings(
        enabled=True,
        hourly_settings_file=save(tmp_path / "hourly.json", hourly),
        filing_settings_file=save(tmp_path / "filing.json", filing),
        notification=NotificationSSHSettings(
            ssh_alias="synthetic-orin", worker_binding=hourly.worker_binding
        ),
        control_root=str(cycle_control),
    )
    exported, models, remote_calls = [], [], []
    new_message = "b" * 64
    invalid_pdf = b"%PDF-synthetic intentionally invalid evidence"

    def executor(settings, client, job, proof):
        exported.append(job.run_id)
        message = legacy_fixture(h.source, new_message)
        old = message / "attachment-001-fixture.txt"
        old.unlink()
        name = "attachment-001-fixture.pdf"
        (message / name).write_bytes(invalid_pdf)
        (message / "complete.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "id": new_message,
                    "attachments": [
                        {
                            "file": name,
                            "originalName": "Synthetic Invoice.pdf",
                            "sha256": hashlib.sha256(invalid_pdf).hexdigest(),
                        }
                    ],
                }
            )
        )
        _write_private(
            proof,
            {
                "run_id": str(job.run_id),
                "lease_fence": job.lease_fence,
                "export_success": True,
                "profile_verified": True,
                "download_coverage": True,
                "observed_seconds": 70,
                "local_snapshot_sha256": "d" * 64,
                "coverage": "downloaded_local_allmail_snapshot",
                "message_ids": [new_message],
            },
        )

    class Trello:
        def catalog(self):
            remote_calls.append("catalog")
            return TrelloResult(
                TrelloState.READY,
                "synthetic_catalog",
                cards=(
                    TrelloItem(
                        "card1",
                        "Synthetic Supplier",
                        "board1",
                        list_id="list1",
                        list_name="Invoices",
                    ),
                ),
            )

        def verify_upload(self, *args):
            pytest.fail("incomplete evidence must never reach a Trello byte comparison")

        def upload(self, *args):
            pytest.fail("incomplete evidence must never upload")

    def no_model(*args):
        def run(prompt):
            models.append(True)
            pytest.fail("invalid PDF must be held without a model invocation")

        return run

    def filing_stage(settings, **kwargs):
        return run_worker(
            settings, intake_client=h, trello_client=Trello(), runner_factory=no_model, **kwargs
        )

    client = OrinClient()
    options = {
        "client": client,
        "notifications": NotifyAdapter(),
        "exporter": lambda settings, client: run_once(settings, client, executor),
        "filing": filing_stage,
    }
    if lose_finish_ack:
        with pytest.raises(OSError, match="lost finish"):
            run(config, **options)
        assert (export_control / "hourly-pending.json").is_file()
    result = run(config, **options)
    assert result["code"] == "hourly_cycle_recorded"
    assert result["business_filing_completed"] is result["delivery_verified"] is False
    run_id = UUID(result["run_id"])
    assert exported == [run_id] and not models and remote_calls == ["catalog"]
    assert candidates.counts() == {"held_review": 1}
    assert not (export_control / "hourly-pending.json").exists()
    completed = json.loads(
        (export_control / ("hourly-completed-" + run_id.hex + ".json")).read_text()
    )
    assert completed["cycle_result"]["run_id"] == str(run_id)
    assert completed["cycle_result"]["intake_notice_id"]
    assert completed["controller_receipt"]["run_id"] == str(run_id)
    assert completed["cycle_result"]["counts"] == {"held_review": 1}
    with h.store.connection() as connection:
        snapshot, inventory, catalog = h.store._folder(connection, h.store.grant())
        assert snapshot == completed["cycle_result"]["inventory_sha256"]
        source = catalog[new_message + "/attachment-001-fixture.pdf"]
        archived = h.archive / source["archive_id"] / "files" / source["object_path"]
        assert archived.read_bytes() == invalid_pdf
        assert any(
            item.sha256 == hashlib.sha256(invalid_pdf).hexdigest() for item in inventory.files
        )
    with workflows.connection() as connection:
        rows = connection.execute("SELECT id,state,events,summary FROM pao_filebot.runs").fetchall()
        assert len(rows) == 1 and rows[0][0] == run_id and rows[0][1] == "awaiting_owner_review"
        events = [
            event
            for event in rows[0][2]
            if isinstance(event, dict) and event.get("type") == "finite_cycle_outcome"
        ]
        assert len(events) == 1 and events[0]["business_filing_completed"] is False
        assert events[0]["report"]["run_id"] == str(run_id)
        assert events[0]["receipt"]["notice_id"] == completed["cycle_result"]["intake_notice_id"]
        assert rows[0][3]["owner_review_required"] is True
        assert (
            connection.execute(
                "SELECT run_id FROM pao_automation.intents WHERE id=%s", (intent,)
            ).fetchone()[0]
            == run_id
        )
    with chat.connect() as connection:
        outbox = connection.execute(
            "SELECT content,reply,kind,state FROM pao_chat.inbox"
        ).fetchall()
        assert len(outbox) == 1 and outbox[0]["content"] == report_key(run_id)
        assert outbox[0]["kind"] == "control" and outbox[0]["state"] == "ready"
        assert "Held for review: 1" in outbox[0]["reply"]
    assert not absent_token.exists()
    assert not list(model_jobs.iterdir())
    # No new intent was requested: another process sees idle, not a second export.
    assert run(config, **options)["code"] == "hourly_waiting"
    assert exported == [run_id] and not models and remote_calls == ["catalog"]
    assert client.calls.count("cycle_finish") == (2 if lose_finish_ack else 1)
    with chat.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 1
