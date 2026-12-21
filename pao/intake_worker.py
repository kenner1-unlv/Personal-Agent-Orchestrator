"""Finite PC folder intake caller. No watcher, Outlook, exporter, model or source writes."""

import argparse
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from pao.chat_config import private_text
from pao.corpus import CorpusFile, build_inventory, checked_file, no_link
from pao.export_gate import MAX_BATCH_BYTES, ExportFile, ExportManifest, ExportRequest
from pao.export_store import private_root, sync_directory
from pao.intake_models import (
    WIRE_LIMIT,
    FolderNotice,
    FolderSettings,
    IntakeError,
    notice_from_settings,
)
from pao.processes import background_options


class IntakeClient:
    def __init__(self, settings):
        self.settings = settings

    def call(self, data):
        message = {**data, "identity": self.settings.identity()}
        raw = json.dumps(message, separators=(",", ":")).encode()
        if len(raw) > WIRE_LIMIT:
            raise IntakeError("intake_request_too_large")
        result = subprocess.run(
            [
                "ssh",
                "-T",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "ConnectTimeout=10",
                self.settings.ssh_alias,
                "pao-intake-wire",
            ],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
            **background_options(),
        )
        if result.returncode or len(result.stdout) > WIRE_LIMIT:
            raise IntakeError("intake_transport_failed")
        return json.loads(result.stdout)


def _write_private(path, value):
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    if len(raw) > WIRE_LIMIT:
        raise IntakeError("intake_control_too_large")
    temporary = path.parent / (".write-" + uuid4().hex)
    with temporary.open("xb") as handle:
        os.chmod(temporary, 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    sync_directory(path.parent)


def _read_private(path):
    info = no_link(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > WIRE_LIMIT:
        raise IntakeError("intake_control_invalid")
    with path.open("rb") as handle:
        raw = handle.read(WIRE_LIMIT + 1)
    if len(raw) > WIRE_LIMIT:
        raise IntakeError("intake_control_invalid")
    return json.loads(raw)


@contextmanager
def worker_lock(control, *, filename=".intake.lock"):
    if filename not in {".intake.lock", ".filebot-cycle.lock"}:
        raise IntakeError("intake_lock_invalid")
    path = control / filename
    if path.exists() and not stat.S_ISREG(no_link(path).st_mode):
        raise IntakeError("intake_control_invalid")
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            handle.write(b"0")
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _acknowledge(control, pending, notice, receipt):
    if (
        not isinstance(receipt, dict)
        or receipt.get("notice_id") != notice.notice_id()
        or receipt.get("code")
        not in {"intake_ready", "no_observed_changes", "incomplete_exports", "observed_source_gaps"}
        or not isinstance(receipt.get("snapshot_sha256"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", receipt["snapshot_sha256"])
    ):
        raise IntakeError("intake_receipt_invalid")
    path = control / ("receipt-" + notice.notice_id() + ".json")
    _write_private(path, receipt)
    # Preserve this exact verified scan for finite downstream candidate admission. Retiring
    # the transport attempt must not erase original source refs or require a new snapshot.
    # This is a control journal, not another filing ledger or report outbox.
    _write_private(
        control / ("accepted-notice-" + notice.notice_id() + ".json"),
        notice.model_dump(mode="json"),
    )
    # Only an authenticated durable receipt permits retiring this local pending attempt.
    pending.unlink()
    sync_directory(control)
    return {**receipt, "notification_sent": True, "accepted": receipt["code"] == "intake_ready"}


def _drive(settings, client, control, pending, notice):
    notice_id = notice.notice_id()
    state = client.call({"action": "status", "notice_id": notice_id})
    if state.get("notice_id") != notice_id:
        raise IntakeError("intake_status_invalid")
    if state.get("receipt"):
        return _acknowledge(control, pending, notice, state["receipt"])
    if state.get("state") == "cancelled":
        # Retain the exact candidate as evidence; receipt=None alone NEVER discards it.
        pending.rename(control / ("cancelled-" + notice_id + ".json"))
        sync_directory(control)
        return {"code": "intake_notice_cancelled", "accepted": False, "notification_sent": True}
    plan = (
        client.call({"action": "notice", "notice": notice.model_dump(mode="json")})
        if state.get("state") == "unknown"
        else client.call({"action": "plan", "notice_id": notice_id})
    )
    if plan.get("notice_id") != notice_id:
        raise IntakeError("intake_plan_invalid")
    if plan.get("receipt"):
        return _acknowledge(control, pending, notice, plan["receipt"])
    requests = plan.get("requests")
    if not isinstance(requests, list) or len(requests) > 20000:
        raise IntakeError("intake_batch_run_limit")
    inventory = {f.relative: f for f in notice.inventory.files}
    source = private_root(Path(settings.export_source))
    indices = [item.get("index") for item in requests]
    if any(type(index) is not int or not 0 <= index < 20000 for index in indices) or len(
        set(indices)
    ) != len(indices):
        raise IntakeError("intake_plan_invalid")
    planned_files = set()
    for item in requests[: settings.max_batches_per_run]:
        index = item["index"]
        request = ExportRequest.model_validate_json(json.dumps(item["request"]))
        if (
            request.binding.worker_id != settings.worker_id
            or request.binding.profile_id != settings.profile_id
            or request.binding.scope_id != settings.grant_id.hex
            or request.binding.configuration_sha256 != settings.configuration_sha256()
            or request.policy_version != settings.grant_version
            or request.binding.exporter_sha256 != "0" * 64
            or request.job_id != uuid5(UUID(notice_id[:32]), "intake-notice")
            or request.batch_id != uuid5(UUID(notice_id[:32]), f"batch-{index}")
        ):
            raise IntakeError("intake_plan_invalid")
        files = [CorpusFile.model_validate_json(json.dumps(value)) for value in item["files"]]
        paths = [file.relative for file in files]
        if (
            not files
            or len(files) > 399
            or len(set(paths)) != len(paths)
            or planned_files.intersection(paths)
            or sum(file.size for file in files) > MAX_BATCH_BYTES
        ):
            raise IntakeError("intake_plan_invalid")
        planned_files.update(paths)
        payloads = {}
        for number, file in enumerate(files):
            if inventory.get(file.relative) != file:
                raise IntakeError("intake_plan_membership_mismatch")
            payloads[f"objects/{number:04d}"] = checked_file(source, file, materialize=True)
        manifest = ExportManifest(
            request=request,
            export_complete=True,
            files=tuple(
                ExportFile(path=name, size=len(content), sha256=hashlib.sha256(content).hexdigest())
                for name, content in sorted(payloads.items())
            ),
        )
        digest = hashlib.sha256(manifest.model_dump_json().encode()).hexdigest()
        response = client.call(
            {
                "action": "accept",
                "notice_id": notice_id,
                "index": index,
                "manifest": manifest.model_dump(mode="json"),
                "payloads": {
                    name: base64.b64encode(content).decode() for name, content in payloads.items()
                },
            }
        )
        if response.get("receipt", {}).get("manifest_sha256") != digest:
            raise IntakeError("intake_batch_receipt_invalid")
    if len(requests) > settings.max_batches_per_run:
        return {
            "code": "intake_pending",
            "accepted": False,
            "notification_sent": True,
            "remaining_batches": len(requests) - settings.max_batches_per_run,
        }
    receipt = client.call({"action": "finish", "notice_id": notice_id})
    return _acknowledge(control, pending, notice, receipt)


def intake_once(settings: FolderSettings, client):
    control = private_root(Path(settings.control_root))
    source = private_root(Path(settings.export_source))
    if (
        control == source
        or source in control.parents
        or control in source.parents
        or str(source) != settings.export_source
    ):
        raise IntakeError("intake_source_control_overlap")
    with worker_lock(control):
        pending = control / "intake-pending.json"
        if pending.exists():
            notice = FolderNotice.model_validate_json(json.dumps(_read_private(pending)))
            if (
                notice.configuration_sha256 != settings.configuration_sha256()
                or notice.inventory.source_root != str(source)
            ):
                raise IntakeError("intake_pending_scope_changed")
            return _drive(settings, client, control, pending, notice)
        checkpoint = client.call({"action": "checkpoint"})
        if (
            checkpoint.get("grant_id") != str(settings.grant_id)
            or checkpoint.get("configuration_sha256") != settings.configuration_sha256()
        ):
            raise IntakeError("intake_checkpoint_invalid")
        inventory = build_inventory(source, deadline_seconds=settings.max_scan_seconds)
        for attempt in range(1, 4):
            notice = notice_from_settings(
                settings, checkpoint["snapshot_sha256"], inventory, attempt=attempt
            )
            if not (control / ("cancelled-" + notice.notice_id() + ".json")).exists():
                break
        else:
            raise IntakeError("intake_attempts_exhausted")
        _write_private(pending, notice.model_dump(mode="json"))
        return _drive(settings, client, control, pending, notice)


def follow_rag(settings, client, result, *, max_steps=3):
    """Keep the authenticated raw receipt even if separate derived processing cannot finish."""
    if type(max_steps) is not int or not 1 <= max_steps <= 3:
        raise IntakeError("intake_rag_step_limit")
    if not result.get("notification_sent") or result.get("code") not in {
        "intake_ready",
        "no_observed_changes",
    }:
        return {**result, "rag": {"code": "rag_waiting_for_raw", "current": False}}
    try:
        from pao.rag_bridge import _metadata

        derived = {"code": "rag_pending", "current": False}
        for _ in range(max_steps):
            response = client.call({"action": "rag_step"})
            if not isinstance(response, dict) or not isinstance(response.get("current"), bool):
                raise IntakeError("intake_rag_response_invalid")
            if response["current"] and response.get("code") != "rag_current":
                raise IntakeError("intake_rag_response_invalid")
            derived = _metadata(response)
            for field in ("view", "processing"):
                if field in response:
                    derived[field] = _metadata(response[field])
            if response["current"] or response.get("code") != "rag_pending":
                break
        if re.fullmatch(r"[a-f0-9]{64}", str(result.get("snapshot_sha256", ""))):
            derived["raw_snapshot_sha256"] = result["snapshot_sha256"]
        _write_private(Path(settings.control_root) / "rag-status.json", derived)
        return {**result, "rag": derived}
    except Exception:  # noqa: BLE001 -- raw acceptance survives private processing errors
        failed = {"code": "rag_processing_failed", "current": False}
        if re.fullmatch(r"[a-f0-9]{64}", str(result.get("snapshot_sha256", ""))):
            failed["raw_snapshot_sha256"] = result["snapshot_sha256"]
        try:
            _write_private(Path(settings.control_root) / "rag-status.json", failed)
        except Exception:  # noqa: BLE001 -- report failed persistence, never trust an old cache
            failed["status_persisted"] = False
        return {**result, "rag": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument(
        "--process-rag",
        action="store_true",
        help="Ask the trusted enrolled Orin policy for at most three finite derived-processing steps",
    )
    parser.add_argument(
        "--identity", action="store_true", help="Print enrollment digests only; no folder/mail data"
    )
    args = parser.parse_args()
    try:
        settings = FolderSettings.model_validate_json(private_text(args.settings))
        result = (
            settings.identity() if args.identity else intake_once(settings, IntakeClient(settings))
        )
        if args.process_rag and not args.identity:
            result = follow_rag(settings, IntakeClient(settings), result)
        print(json.dumps(result), flush=True)
        if (
            args.process_rag
            and not args.identity
            and result.get("rag", {}).get("current") is not True
        ):
            return 2
        return 0
    except Exception:  # noqa: BLE001 -- no private payload/configuration/exception output
        print('{"code":"intake_worker_stopped","accepted":false}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
