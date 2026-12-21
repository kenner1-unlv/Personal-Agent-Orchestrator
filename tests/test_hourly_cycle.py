"""Finite job lifecycle only; no real Outlook, SSH, model, sender or private source."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pao import hourly_cycle as cycle
from pao.filebot_contracts import WorkflowError, fingerprint
from pao.filebot_notify_wire import NotificationSSHSettings
from pao.hourly_worker import run_once
from pao.intake_models import inventory_sha
from tests.test_filebot_cycle_worker import private, runtime
from tests.test_hourly_worker import Client, executor, settings


@pytest.fixture
def h(tmp_path):
    export_base = tmp_path / "export-settings"
    export_base.mkdir(mode=0o700)
    hourly = settings(export_base)
    worker_base = tmp_path / "worker-settings"
    worker_base.mkdir(mode=0o700)
    w = runtime.__wrapped__(worker_base)
    # These unit tests replace filing; production run_worker validates the actual receipt.
    folder = w.folder.model_copy(update={"export_source": str(hourly.export_root)})
    private(Path(w.config.intake_settings_file), folder.model_dump(mode="json"))
    pipeline = tmp_path / "pipeline"
    pipeline.mkdir(mode=0o700)
    config = cycle.HourlyCycleSettings(
        enabled=True,
        hourly_settings_file=private(tmp_path / "hourly.json", hourly.model_dump(mode="json")),
        filing_settings_file=private(tmp_path / "filing.json", w.config.model_dump(mode="json")),
        control_root=str(pipeline),
        notification=NotificationSSHSettings(ssh_alias="notify-test", worker_binding="f" * 64),
    )
    exports, filings = [], []

    class Controller(Client):
        lost_finish = 0
        finish = None
        recoveries = 0

        def call(self, action, **fields):
            if action == "recover":
                self.recoveries += 1
                return {"code": "automation_recovered", "run_id": self.id, "lease_fence": 1}
            if action == "cycle_finish":
                report = fields["report"]
                if self.finish is not None:
                    assert self.finish == report
                self.finish = report
                if self.lost_finish:
                    self.lost_finish -= 1
                    raise WorkflowError("synthetic_ack_lost")
                return {
                    "code": "finite_cycle_already_recorded",
                    "run_id": self.id,
                    "finish_key": fingerprint(report),
                    "business_filing_completed": False,
                    "delivery_verified": False,
                }
            return super().call(action, **fields)

    class Reports:
        rows = None
        paused = False

        def __init__(self):
            self.rows = {}

        def probe(self):
            return {"code": "notification_ready"}

        def enqueue(self, key, text):
            self.rows.setdefault(key, text)
            return {"code": "report_queued"}

        def summary(self, key, **fields):
            if self.paused:
                return {"code": "report_paused"}
            self.rows.setdefault(key, fields)
            assert self.rows[key] == fields
            return {"code": "report_queued"}

    def export(c, client):
        def fixed(*args):
            exports.append(True)
            executor(*args)

        return run_once(c, client, fixed)

    def file(settings, **kwargs):
        filings.append(True)
        kwargs["before_action"]()
        return {
            "code": "filebot_pass_finished",
            "run_id": str(kwargs["run_id"]),
            "intake_notice_id": "d" * 64,
            "inventory_sha256": inventory_sha(w.inventory),
            "queue_snapshot_sha256": "e" * 64,
            "counts": {},
            "verified": 0,
            "source_refs": (),
            "report_cards": (),
        }

    return SimpleNamespace(
        config=config,
        controller=Controller(hourly),
        reports=Reports(),
        exports=exports,
        filings=filings,
        exporter=export,
        filing=file,
        pending=hourly.control_root / "hourly-pending.json",
    )


def invoke(h):
    return cycle.run(
        h.config, client=h.controller, notifications=h.reports, exporter=h.exporter, filing=h.filing
    )


def test_single_fixed_export_report_and_controller_receipt_retire_pending(h):
    result = invoke(h)
    assert result["code"] == "hourly_cycle_recorded"
    assert not result["business_filing_completed"] and not result["delivery_verified"]
    assert len(h.exports) == len(h.filings) == len(h.reports.rows) == 1
    assert not h.pending.exists()
    assert len(list(h.pending.parent.glob("hourly-completed-*.json"))) == 1


def test_lost_finish_ack_restart_never_reexports_replans_or_duplicates_report(h):
    h.controller.lost_finish = 2
    with pytest.raises(WorkflowError):
        invoke(h)
    assert h.pending.exists() and "cycle_result" in json.loads(h.pending.read_text())
    assert invoke(h)["code"] == "hourly_cycle_recorded"
    assert len(h.exports) == len(h.filings) == len(h.reports.rows) == 1


def test_paused_report_preserves_outcome_and_retries_only_existing_key(h):
    h.reports.paused = True
    assert invoke(h)["code"] == "hourly_cycle_report_pending"
    assert h.pending.exists() and not h.reports.rows
    h.reports.paused = False
    assert invoke(h)["code"] == "hourly_cycle_recorded"
    assert len(h.exports) == len(h.filings) == len(h.reports.rows) == 1


def test_default_disabled_never_reads_runtime(monkeypatch):
    monkeypatch.setattr(cycle, "private_text", lambda *a: pytest.fail("no private read"))
    cfg = cycle.HourlyCycleSettings(
        hourly_settings_file="unused",
        filing_settings_file="unused",
        control_root="unused",
        notification=NotificationSSHSettings(ssh_alias="test", worker_binding="a" * 64),
    )
    assert cycle.run(cfg)["code"] == "hourly_cycle_disabled"


def test_initial_admission_checks_current_lease_without_waiting_for_background_timer(h):
    class Denied:
        def call(self, action, **fields):
            return {"code": "automation_operation_failed"}

    lease = cycle.LeaseHeartbeat(Denied(), "synthetic", 2)
    with pytest.raises(WorkflowError, match="heartbeat_refused"):
        lease.confirm()


def test_owner_pause_is_rechecked_between_guarded_actions(h):
    probes = []

    def probe():
        probes.append(True)
        return {"code": "notification_ready" if len(probes) == 1 else "notification_paused"}

    h.reports.probe = probe

    def filing(settings, **kwargs):
        kwargs["before_action"]()
        kwargs["before_action"]()
        pytest.fail("a stale readiness probe cannot authorize another action")

    h.filing = filing
    with pytest.raises(WorkflowError, match="notification_not_ready"):
        invoke(h)
    assert h.pending.exists() and "cycle_result" not in json.loads(h.pending.read_text())
