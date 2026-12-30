"""One Orin-admitted Windows export/intake/filing/report pass; disabled by default.

No local recurrence, arbitrary job command, new ledger or outbox. Pending export and
cycle outcome are the existing private hourly journal. Retire it only on a verified
Orin finish receipt. Lost external responses never trigger exporter/upload replay.
"""

import argparse
import hashlib
import json
import threading
from pathlib import Path
from uuid import UUID, uuid4

from pao.chat_config import private_text
from pao.export_gate import ExportContract
from pao.export_store import private_root, sync_directory
from pao.filebot_candidates import CandidateQueue
from pao.filebot_contracts import WorkflowError, fingerprint
from pao.filebot_cycle_finish import CycleFinishReport, ReportedCounts, report_key
from pao.filebot_cycle_worker import CycleWorkerSettings, run_worker
from pao.filebot_notify_wire import OUTAGE_TEXT, NotificationSSHClient, NotificationSSHSettings
from pao.hourly_worker import HourlyClient, HourlySettings, LocalExportProof, run_once
from pao.intake_models import FolderSettings
from pao.intake_worker import _read_private, _write_private, worker_lock


class HourlyCycleSettings(ExportContract):
    enabled: bool = False
    hourly_settings_file: str
    filing_settings_file: str
    notification: NotificationSSHSettings
    control_root: str


class LeaseHeartbeat:
    def __init__(self, client, run_id, fence):
        self.client, self.run, self.fence = client, run_id, fence
        self.stop = threading.Event()
        self.failed = threading.Event()

    def check(self):
        if self.failed.is_set():
            raise WorkflowError("hourly_cycle_lease_unavailable")

    def confirm(self):
        self.check()
        if (
            self.client.call("heartbeat", run_id=str(self.run), lease_fence=self.fence).get("code")
            != "automation_heartbeat"
        ):
            self.failed.set()
            raise WorkflowError("hourly_cycle_heartbeat_refused")

    def _beat(self):
        while not self.stop.wait(20):
            try:
                if (
                    self.client.call("heartbeat", run_id=str(self.run), lease_fence=self.fence).get(
                        "code"
                    )
                    != "automation_heartbeat"
                ):
                    raise WorkflowError("hourly_cycle_heartbeat_refused")
            except Exception:  # noqa: BLE001 -- a stopped heartbeat is fail-closed, never retried here
                self.failed.set()
                return

    def __enter__(self):
        self.thread = threading.Thread(target=self._beat, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join(timeout=35)
        if self.thread.is_alive():
            self.failed.set()


def _resume(client, saved, pending):
    if "recovery_request_id" not in saved:
        saved["recovery_request_id"] = str(uuid4())
        _write_private(pending, saved)
    result = client.call(
        "recover",
        run_id=saved["run_id"],
        lease_fence=saved["lease_fence"],
        request_id=saved["recovery_request_id"],
    )
    if result.get("code") == "automation_recovery_waiting":
        return False
    if (
        result.get("code") != "automation_recovered"
        or result.get("run_id") != saved["run_id"]
        or type(result.get("lease_fence")) is not int
        or result["lease_fence"] < saved["lease_fence"]
    ):
        raise WorkflowError("hourly_cycle_recovery_refused")
    saved["lease_fence"] = result["lease_fence"]
    saved.pop("recovery_request_id")
    _write_private(pending, saved)
    return True


def _report(saved):
    result = saved["cycle_result"]
    counts = result["counts"]
    return CycleFinishReport(
        run_id=UUID(saved["run_id"]),
        lease_fence=saved["lease_fence"],
        intake_notice_id=result["intake_notice_id"],
        inventory_sha256=result["inventory_sha256"],
        queue_snapshot_sha256=result["queue_snapshot_sha256"],
        owner_report_key=saved["owner_report_key"],
        status="authentication_required"
        if result["code"] == "filebot_waiting_trello" and not result.get("verified")
        else "awaiting_owner_review",
        counts=ReportedCounts(
            candidates=sum(counts.values()),
            verified_uploads=counts.get("uploaded_verified", 0),
            duplicates=counts.get("duplicate_verified", 0),
            held=counts.get("held_review", 0),
            uncertain=counts.get("upload_uncertain", 0),
            pending_auth=sum(
                counts.get(s, 0) for s in ("waiting_trello", "classified", "discovered")
            ),
            processed=result.get("verified", 0),
        ),
        source_refs=tuple(result.get("source_refs", ())),
    )


def _finish(client, saved):
    report = _report(saved)
    receipt = client.call("cycle_finish", report=report.model_dump(mode="json"))
    if (
        receipt.get("code") not in {"finite_cycle_recorded", "finite_cycle_already_recorded"}
        or receipt.get("run_id") != saved["run_id"]
        or receipt.get("finish_key") != fingerprint(report.model_dump(mode="json"))
        or receipt.get("business_filing_completed") is not False
        or receipt.get("delivery_verified") is not False
    ):
        raise WorkflowError("hourly_cycle_finish_unverified")
    return receipt


def run(settings, *, client=None, notifications=None, exporter=run_once, filing=run_worker):
    if not settings.enabled:
        return {"code": "hourly_cycle_disabled"}
    control = private_root(Path(settings.control_root))
    hourly = HourlySettings.model_validate_json(private_text(Path(settings.hourly_settings_file)))
    worker = CycleWorkerSettings.model_validate_json(
        private_text(Path(settings.filing_settings_file))
    )
    folder = FolderSettings.model_validate_json(private_text(Path(worker.intake_settings_file)))
    if (
        Path(folder.export_source) != hourly.export_root
        or not hourly.execute_enabled
        or not worker.enabled
        or not worker.planner.enabled
        or control in {hourly.control_root, Path(worker.cycle_root)}
    ):
        raise WorkflowError("hourly_cycle_scope_invalid")
    client = client or HourlyClient(hourly)
    notifications = notifications or NotificationSSHClient(settings.notification)
    with worker_lock(control):
        exported = exporter(hourly, client)
        if exported.get("code") != "hourly_export_pending_intake":
            return exported
        pending = hourly.control_root / "hourly-pending.json"
        saved = _read_private(pending)
        if (
            saved.get("state") != "exported"
            or saved.get("worker_binding") != hourly.worker_binding
            or saved.get("policy_sha256") != hourly.policy_sha256
        ):
            raise WorkflowError("hourly_cycle_export_unverified")
        run_id = UUID(saved["run_id"])
        proof_path = hourly.control_root / ("export-proof-" + run_id.hex + ".json")
        if hashlib.sha256(proof_path.read_bytes()).hexdigest() != saved["proof_sha256"]:
            raise WorkflowError("hourly_cycle_export_changed")
        proof = LocalExportProof.model_validate_json(json.dumps(_read_private(proof_path)))
        if proof.run_id != run_id:
            raise WorkflowError("hourly_cycle_export_scope_mismatch")
        configuration = fingerprint(
            {
                # Preserve already-exported journal bindings for the original no-route policy.
                "worker": worker.model_dump(
                    mode="json",
                    exclude={"financial_routes"} if not worker.financial_routes else set(),
                ),
                "notification": settings.notification.model_dump(mode="json"),
                "hourly": hourly.binding_digest,
            }
        )
        if (
            "cycle_configuration_sha256" in saved
            and saved["cycle_configuration_sha256"] != configuration
        ):
            raise WorkflowError("hourly_cycle_configuration_changed")
        if "cycle_configuration_sha256" not in saved:
            saved["cycle_configuration_sha256"] = configuration
            _write_private(pending, saved)
        if "cycle_result" not in saved:
            if not _resume(client, saved, pending):
                return {"code": "hourly_cycle_waiting_window"}
            with LeaseHeartbeat(client, run_id, saved["lease_fence"]) as lease:

                def admission():
                    lease.confirm()
                    if notifications.probe().get("code") != "notification_ready":
                        raise WorkflowError("hourly_cycle_notification_not_ready")

                result = filing(
                    worker,
                    notify=notifications.enqueue,
                    run_id=run_id,
                    before_action=admission,
                    eligible_message_ids=frozenset(proof.message_ids),
                )
                if result.get("code") not in {"filebot_waiting_trello", "filebot_pass_finished"}:
                    return {"code": "hourly_cycle_pending"}
                if result.get("run_id") != str(run_id):
                    raise WorkflowError("hourly_cycle_result_scope_invalid")
                saved["cycle_result"] = result
                saved["owner_report_key"] = (
                    result.get("owner_report_key")
                    if result["code"] == "filebot_waiting_trello" and not result.get("verified")
                    else report_key(run_id)
                )
                _write_private(pending, saved)  # Existing job checkpoint, NOT a second outbox.
        result = saved["cycle_result"]
        key = saved["owner_report_key"]
        if result["code"] == "filebot_waiting_trello" and not result.get("verified"):
            queued = notifications.enqueue(key, OUTAGE_TEXT)
            if queued.get("code") not in {"report_queued", "report_already_recorded"}:
                return {"code": "hourly_cycle_report_pending"}
        if result["code"] != "filebot_waiting_trello" or result.get("verified"):
            counts = result["counts"]
            queued = notifications.summary(
                key,
                cards=tuple(result.get("report_cards", ())),
                held=counts.get("held_review", 0),
                waiting=sum(
                    counts.get(s, 0) for s in ("waiting_trello", "classified", "discovered")
                ),
                uncertain=counts.get("upload_uncertain", 0),
            )
            if queued.get("code") not in {"report_queued", "report_already_recorded"}:
                return {"code": "hourly_cycle_report_pending"}
        try:
            receipt = _finish(client, saved)
        except WorkflowError:
            # Only idempotent controller recovery; no re-export, inference or upload.
            if not _resume(client, saved, pending):
                return {"code": "hourly_cycle_waiting_window"}
            receipt = _finish(client, saved)
        saved["controller_receipt"] = receipt
        _write_private(hourly.control_root / ("hourly-completed-" + run_id.hex + ".json"), saved)
        pending.unlink()
        sync_directory(hourly.control_root)
        return {
            "code": "hourly_cycle_recorded",
            "run_id": str(run_id),
            "business_filing_completed": False,
            "delivery_verified": False,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument(
        "--init-candidates",
        action="store_true",
        help="Explicit operator migration of namespaced tables in the EXISTING index only",
    )
    args = parser.parse_args()
    try:
        settings = HourlyCycleSettings.model_validate_json(private_text(args.settings))
        if args.init_candidates:
            worker = CycleWorkerSettings.model_validate_json(
                private_text(Path(settings.filing_settings_file))
            )
            CandidateQueue(Path(worker.existing_index), worker.scope).install()
            result = {"code": "candidate_state_ready", "schedule_changed": False}
        else:
            result = run(settings)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private profile, source, report and configuration stay private
        print('{"code":"hourly_cycle_stopped","pending_preserved":true}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
