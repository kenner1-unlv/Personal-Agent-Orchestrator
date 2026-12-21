"""Fixed, disabled-by-default SSH admission for the enrolled Windows worker; no inference."""

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

from pao.automation_queue import AutomationQueue, hourly_slot
from pao.chat_config import private_text
from pao.filebot_contracts import WorkflowError
from pao.filebot_wire import load_server


def load_automation(path):
    settings = json.loads(private_text(path))
    if not {"filebot_settings_file", "schedule_enabled"} <= set(settings) or set(settings) - {
        "filebot_settings_file",
        "schedule_enabled",
        "worker_dispatch_enabled",
    }:
        raise WorkflowError("automation_settings_invalid")
    if (
        type(settings["schedule_enabled"]) is not bool
        or type(settings.get("worker_dispatch_enabled", False)) is not bool
    ):
        raise WorkflowError("automation_settings_invalid")
    workflows, policy, _ = load_server(Path(settings["filebot_settings_file"]))
    return AutomationQueue(workflows.dsn), workflows, policy, settings


def dispatch(queue, workflows, policy, data, *, worker_dispatch_enabled=False):
    identity = {"action", "policy_sha256", "worker_binding"}
    if (
        not isinstance(data, dict)
        or data.get("policy_sha256") != policy.digest
        or data.get("worker_binding") != policy.worker_binding
        or not policy.collection_enabled
    ):
        raise WorkflowError("automation_identity_mismatch")
    if policy.websites:
        raise WorkflowError("automation_hourly_source_scope_invalid")
    if worker_dispatch_enabled is not True:
        return {"code": "automation_worker_disabled", "job": None}

    def active(run_id=None):
        with workflows.connection() as c:
            queue._verify(c)
            rows = c.execute(
                "SELECT r.id,r.state,r.lease_fence,i.manual FROM pao_filebot.runs r "
                "JOIN pao_automation.intents i ON i.run_id=r.id WHERE i.policy_sha=%s "
                "AND i.worker_binding=%s AND r.policy_sha=%s AND "
                "r.state IN ('queued','collecting','handoff_pending','handoff_uncertain','handoff_accepted')",
                (policy.digest, policy.worker_binding, policy.digest),
            ).fetchall()
            if len(rows) > 1:
                raise WorkflowError("automation_multiple_active_jobs")
            if not rows or (run_id is not None and rows[0][0] != run_id):
                return None
            row = rows[0]
            if (
                row[1] == "queued"
                and not row[3]
                and hourly_slot(
                    c.execute("SELECT clock_timestamp()").fetchone()[0],
                    start_hour=policy.schedule.start_hour,
                    end_hour=policy.schedule.end_hour,
                )
                is None
            ):
                return None
            return row

    action = data.get("action")
    if action == "poll" and set(data) == identity:
        row = active()
        if row is None:
            queue.dispatch(policy, workflows, worker_available=True)
            row = active()
        return {
            "code": "automation_job" if row else "automation_idle",
            "job": None
            if row is None
            else {
                "run_id": str(row[0]),
                "state": row[1],
                "lease_fence": row[2],
                "kind": "outlook_filebot_hourly",
                "policy_sha256": policy.digest,
                "min_sync_seconds": policy.min_sync_seconds,
                "sync_timeout_seconds": policy.sync_timeout_seconds,
                "export_timeout_seconds": policy.export_timeout_seconds,
            },
        }
    if action not in {"claim", "heartbeat"} or set(data) != identity | {"run_id", "lease_fence"}:
        raise WorkflowError("automation_protocol_invalid")
    run = UUID(data["run_id"])
    row = active(run)
    if row is None or type(data["lease_fence"]) is not int or row[2] != data["lease_fence"]:
        raise WorkflowError("automation_job_mismatch")
    if action == "claim":
        fence = workflows.claim(run, policy.digest)
        return {"code": "automation_claimed", "run_id": str(run), "lease_fence": fence}
    workflows.heartbeat(run, data["lease_fence"])
    return {"code": "automation_heartbeat"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(4097)
        if len(raw) > 4096:
            raise WorkflowError("automation_request_quota")
        queue, workflows, policy, settings = load_automation(args.settings)
        result = dispatch(
            queue,
            workflows,
            policy,
            json.loads(raw),
            worker_dispatch_enabled=settings.get("worker_dispatch_enabled", False),
        )
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private configuration and exceptions never cross this boundary
        print('{"code":"automation_operation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
