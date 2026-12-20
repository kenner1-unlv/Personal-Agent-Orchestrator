"""Fixed Windows export stage. No model tools, arbitrary commands, filing or success claims."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from pao.chat_config import private_text
from pao.corpus import CorpusInventory, build_inventory, checked_file, no_link
from pao.export_gate import Digest, ExportContract
from pao.export_store import private_root
from pao.filebot_contracts import WorkflowError, fingerprint
from pao.intake_worker import _read_private, _write_private, worker_lock
from pao.processes import background_options


class HourlySettings(ExportContract):
    control_root: Path
    export_root: Path
    exporter_script: Path
    outlook_executable: Path
    exporter_sha256: Digest
    adapter_sha256: Digest
    ssh_alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    policy_sha256: Digest
    worker_binding: Digest
    profile_name: str = Field(min_length=1, max_length=256)
    store_name: str = Field(min_length=1, max_length=256)
    execute_enabled: bool = False
    sync_seconds: int = Field(default=60, ge=60, le=600)
    readiness_timeout: int = Field(default=600, ge=120, le=1800)
    process_timeout: int = Field(default=1800, ge=120, le=3600)

    @property
    def binding_digest(self):
        return fingerprint(
            self.model_dump(
                mode="json", exclude={"worker_binding", "policy_sha256", "execute_enabled"}
            )
        )

    @model_validator(mode="after")
    def scope(self):
        if (
            any(any(ord(c) < 32 for c in value) for value in (self.profile_name, self.store_name))
            or '"' in self.profile_name
        ):
            raise ValueError("hourly_identity_invalid")
        if (
            self.readiness_timeout < self.sync_seconds + 60
            or self.process_timeout <= self.readiness_timeout
        ):
            raise ValueError("hourly_budget_invalid")
        return self


class HourlyJob(ExportContract):
    run_id: UUID
    state: Literal[
        "queued", "collecting", "handoff_pending", "handoff_uncertain", "handoff_accepted"
    ]
    lease_fence: int = Field(ge=0)
    kind: Literal["outlook_filebot_hourly"]
    policy_sha256: Digest
    min_sync_seconds: int = Field(ge=60, le=600)
    sync_timeout_seconds: int = Field(ge=60, le=1800)
    export_timeout_seconds: int = Field(ge=60, le=3600)


class LocalExportProof(ExportContract):
    run_id: UUID
    lease_fence: int = Field(ge=1)
    export_success: Literal[True]
    profile_verified: Literal[True]
    download_coverage: Literal[True]
    observed_seconds: int = Field(ge=60)
    local_snapshot_sha256: Digest
    coverage: Literal["downloaded_local_allmail_snapshot"]
    message_ids: tuple[Digest, ...] = Field(min_length=1, max_length=50000)


class ExportFailure(ExportContract):
    run_id: UUID
    lease_fence: int = Field(ge=1)
    stage: Literal["initializing", "profile", "readiness", "export", "post_export", "proof_write"]
    error_class: Literal[
        "COMException",
        "IOException",
        "UnauthorizedAccessException",
        "InvalidOperationException",
        "ParameterBindingException",
        "MethodInvocationException",
        "RuntimeException",
        "Other",
    ] = "Other"
    origin: Literal["adapter", "exporter", "unknown"] = "unknown"
    line: int = Field(default=0, ge=0, le=100000)
    code: Literal[
        "user_session_required",
        "outlook_signature_invalid",
        "profile_invalid",
        "outlook_start_unavailable",
        "profile_or_connection_mismatch",
        "store_not_unique",
        "connection_changed",
        "folder_quota",
        "item_quota",
        "readiness_timeout",
        "download_incomplete",
        "mail_changed_during_snapshot",
        "local_sync_not_stable",
        "sealed_exporter_changed",
        "export_completion_unverified",
        "export_reported_failures",
        "mail_changed_during_export",
        "outlook_operation_failed",
    ]


def read_export_failure(proof, job):
    path = Path(str(proof) + ".failure")
    if not path.exists():
        return None
    if no_link(path).st_size > 4096:
        raise WorkflowError("hourly_failure_report_invalid")
    failure = ExportFailure.model_validate_json(json.dumps(_read_private(path)))
    if failure.run_id != job.run_id or failure.lease_fence != job.lease_fence:
        raise WorkflowError("hourly_failure_report_scope_mismatch")
    return failure


class HourlyClient:
    def __init__(self, settings):
        self.settings = settings

    def call(self, action, **fields):
        settings = self.settings
        request = {
            **fields,
            "action": action,
            "worker_binding": settings.worker_binding,
            "policy_sha256": settings.policy_sha256,
        }
        raw = json.dumps(request).encode()
        if len(raw) > 4096:
            raise WorkflowError("hourly_request_quota")
        result = subprocess.run(
            [
                "ssh",
                "-T",
                "-oBatchMode=yes",
                "-oStrictHostKeyChecking=yes",
                "-oIdentitiesOnly=yes",
                "-oConnectTimeout=10",
                settings.ssh_alias,
                "pao-automation-wire",
            ],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
            **background_options(),
        )
        if result.returncode or len(result.stdout) > 16384:
            raise WorkflowError("hourly_transport_unavailable")
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or data.get("code") == "automation_operation_failed":
            raise WorkflowError("hourly_transport_refused")
        return data


def interactive_available():
    if sys.platform != "win32":
        return False
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.OpenInputDesktop.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    desktop = user32.OpenInputDesktop(0, False, 0x0100)
    if not desktop:
        return False
    user32.CloseDesktop(desktop)
    return True


def verify_pins(settings):
    if settings.worker_binding != settings.binding_digest:
        raise WorkflowError("hourly_binding_mismatch")
    for path in (settings.control_root, settings.export_root):
        private_root(path)
    if (
        settings.control_root == settings.export_root
        or settings.control_root.is_relative_to(settings.export_root)
        or settings.export_root.is_relative_to(settings.control_root)
    ):
        raise WorkflowError("hourly_control_export_overlap")
    adapter = Path(__file__).with_name("outlook_hourly.ps1")
    if (
        not settings.outlook_executable.is_absolute()
        or settings.outlook_executable.resolve() != settings.outlook_executable
        or settings.outlook_executable.name.casefold() != "outlook.exe"
    ):
        raise WorkflowError("hourly_outlook_path_invalid")
    no_link(settings.outlook_executable)
    if not settings.outlook_executable.is_file():
        raise WorkflowError("hourly_outlook_path_invalid")
    for path, digest in [
        (settings.exporter_script, settings.exporter_sha256),
        (adapter, settings.adapter_sha256),
    ]:
        if not path.is_absolute() or path.is_symlink() or path.resolve() != path:
            raise WorkflowError("hourly_script_path_invalid")
        if not path.is_file() or path.stat().st_size > 2 * 1024**2:
            raise WorkflowError("hourly_script_invalid")
        no_link(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise WorkflowError("hourly_script_changed")


def execute_export(settings, client, job, proof):
    if sys.platform != "win32":
        raise WorkflowError("hourly_windows_required")
    env = dict(os.environ)
    env.update(
        PAO_HOURLY_PROFILE=settings.profile_name,
        PAO_HOURLY_STORE=settings.store_name,
        PAO_HOURLY_SCRIPT=str(
            settings.control_root / ("sealed-exporter-" + job.run_id.hex + ".ps1")
        ),
        PAO_HOURLY_EXPORTER_SHA=settings.exporter_sha256,
        PAO_HOURLY_DEST=str(settings.export_root),
        PAO_HOURLY_PROOF=str(proof),
        PAO_HOURLY_RUN=str(job.run_id),
        PAO_HOURLY_FENCE=str(job.lease_fence),
        PAO_HOURLY_OUTLOOK=str(settings.outlook_executable),
        PAO_HOURLY_SYNC=str(settings.sync_seconds),
        PAO_HOURLY_READY=str(settings.readiness_timeout),
    )
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [
        str(powershell),
        "-NoProfile",
        "-NonInteractive",
        "-File",
        str(Path(__file__).with_name("outlook_hourly.ps1")),
    ]
    deadline = time.monotonic() + settings.process_timeout
    readiness_deadline = time.monotonic() + settings.readiness_timeout
    ready_file = Path(str(proof) + ".ready")
    if ready_file.exists() or Path(str(ready_file) + ".tmp").exists():
        raise WorkflowError("hourly_readiness_proof_exists")
    with subprocess.Popen(
        command,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **background_options(),
    ) as process:
        heartbeat = time.monotonic() + 20
        ready = False
        try:
            while process.poll() is None:
                now = time.monotonic()
                if now >= deadline:
                    raise WorkflowError("hourly_export_timeout")
                if not ready and now >= readiness_deadline:
                    raise WorkflowError("hourly_readiness_timeout")
                if not ready and ready_file.exists():
                    if no_link(ready_file).st_size > 4096:
                        raise WorkflowError("hourly_readiness_proof_invalid")
                    checkpoint = _read_private(ready_file)
                    if (
                        not isinstance(checkpoint, dict)
                        or set(checkpoint) != {"run_id", "lease_fence", "ready"}
                        or checkpoint.get("run_id") != str(job.run_id)
                        or type(checkpoint.get("lease_fence")) is not int
                        or checkpoint["lease_fence"] != job.lease_fence
                        or checkpoint.get("ready") is not True
                    ):
                        raise WorkflowError("hourly_readiness_proof_invalid")
                    ready = True
                if now >= heartbeat:
                    answer = client.call(
                        "heartbeat", run_id=str(job.run_id), lease_fence=job.lease_fence
                    )
                    if answer.get("code") != "automation_heartbeat":
                        raise WorkflowError("hourly_heartbeat_refused")
                    heartbeat = time.monotonic() + 20
                time.sleep(0.25)
            if process.returncode:
                failure = read_export_failure(proof, job)
                if failure is not None:
                    raise WorkflowError("hourly_" + failure.code)
                raise WorkflowError("hourly_export_failed")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


def run_once(settings, client, executor=execute_export):
    settings = HourlySettings.model_validate_json(settings.model_dump_json())
    if not settings.execute_enabled:
        return {"code": "hourly_execution_disabled"}
    if executor is execute_export and not interactive_available():
        return {"code": "hourly_waiting_user_session"}  # No poll, workflow claim or lease yet.
    verify_pins(settings)
    control = private_root(settings.control_root)
    with worker_lock(control):
        pending = control / "hourly-pending.json"
        if pending.exists():
            saved = _read_private(pending)
            if (
                saved.get("policy_sha256") != settings.policy_sha256
                or saved.get("worker_binding") != settings.worker_binding
            ):
                raise WorkflowError("hourly_pending_scope_changed")
            if saved.get("state") == "exported":
                run = UUID(saved["run_id"])
                for prefix, key, limit in [
                    ("export-proof-", "proof_sha256", 4 * 1024**2),
                    ("export-inventory-", "inventory_sha256", 64 * 1024**2),
                ]:
                    artifact = control / (prefix + run.hex + ".json")
                    if no_link(artifact).st_size > limit or hashlib.sha256(
                        artifact.read_bytes()
                    ).hexdigest() != saved.get(key):
                        raise WorkflowError("hourly_pending_proof_changed")
            # No duplicate claim or export after a lost response/process restart.
            return {
                "code": "hourly_export_pending_intake"
                if saved.get("state") == "exported"
                else "hourly_reconciliation_required"
            }
        packet = client.call("poll")
        if packet.get("code") not in {
            "automation_job",
            "automation_idle",
            "automation_worker_disabled",
        }:
            raise WorkflowError("hourly_protocol_invalid")
        if packet.get("job") is None:
            return {"code": "hourly_waiting"}
        job = HourlyJob.model_validate_json(json.dumps(packet["job"]))
        if job.policy_sha256 != settings.policy_sha256 or job.state != "queued":
            return {"code": "hourly_reconciliation_required"}
        if (
            settings.sync_seconds < job.min_sync_seconds
            or settings.readiness_timeout > job.sync_timeout_seconds
            or settings.process_timeout > job.export_timeout_seconds
        ):
            raise WorkflowError("hourly_granted_budget_mismatch")
        sealed = control / ("sealed-exporter-" + job.run_id.hex + ".ps1")
        raw = settings.exporter_script.read_bytes()
        if hashlib.sha256(raw).hexdigest() != settings.exporter_sha256:
            raise WorkflowError("hourly_script_changed")
        if not sealed.exists():
            with sealed.open("xb") as handle:
                os.chmod(sealed, 0o400)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
        no_link(sealed)
        if (
            sealed.stat().st_size > 2 * 1024**2
            or hashlib.sha256(sealed.read_bytes()).hexdigest() != settings.exporter_sha256
        ):
            raise WorkflowError("hourly_sealed_script_changed")
        saved = {
            "run_id": str(job.run_id),
            "policy_sha256": settings.policy_sha256,
            "worker_binding": settings.worker_binding,
            "state": "claim_requested",
        }
        _write_private(pending, saved)
        accepted = client.call("claim", run_id=str(job.run_id), lease_fence=job.lease_fence)
        if (
            accepted.get("code") != "automation_claimed"
            or accepted.get("run_id") != str(job.run_id)
            or type(accepted.get("lease_fence")) is not int
            or accepted["lease_fence"] != job.lease_fence + 1
        ):
            raise WorkflowError("hourly_claim_invalid")
        job = job.model_copy(update={"state": "collecting", "lease_fence": accepted["lease_fence"]})
        saved.update(state="exporting", lease_fence=job.lease_fence)
        _write_private(pending, saved)
        proof = control / ("export-proof-" + job.run_id.hex + ".json")
        if proof.exists():
            raise WorkflowError("hourly_proof_exists")
        verify_pins(settings)  # Recheck configuration before the only fixed executable action.
        deadline = time.monotonic() + settings.process_timeout
        executor(settings, client, job, proof)
        if (
            client.call("heartbeat", run_id=str(job.run_id), lease_fence=job.lease_fence).get(
                "code"
            )
            != "automation_heartbeat"
        ):
            raise WorkflowError("hourly_heartbeat_refused")
        if no_link(proof).st_size > 4 * 1024**2:
            raise WorkflowError("hourly_proof_quota")
        data = LocalExportProof.model_validate_json(json.dumps(_read_private(proof)))
        if (
            data.run_id != job.run_id
            or data.lease_fence != job.lease_fence
            or data.observed_seconds < settings.sync_seconds
        ):
            raise WorkflowError("hourly_export_proof_invalid")
        heartbeat = time.monotonic() + 20

        def keepalive():
            nonlocal heartbeat
            now = time.monotonic()
            if now >= deadline:
                raise WorkflowError("hourly_export_timeout")
            if now >= heartbeat:
                if (
                    client.call(
                        "heartbeat", run_id=str(job.run_id), lease_fence=job.lease_fence
                    ).get("code")
                    != "automation_heartbeat"
                ):
                    raise WorkflowError("hourly_heartbeat_refused")
                heartbeat = time.monotonic() + 20

        inventory = build_inventory(
            settings.export_root,
            deadline_seconds=max(0, deadline - time.monotonic()),
            progress=keepalive,
        )
        expected = set(data.message_ids)
        present = {item.message_id for item in inventory.files}
        if len(expected) != len(data.message_ids) or not expected <= present:
            raise WorkflowError("hourly_export_membership_incomplete")
        for item in inventory.files:
            if time.monotonic() >= deadline:
                raise WorkflowError("hourly_export_timeout")
            if item.message_id not in expected:
                continue  # Preserve retained originals, do not claim them as this profile's export.
            checked_file(settings.export_root, item, progress=keepalive)
        if (
            client.call("heartbeat", run_id=str(job.run_id), lease_fence=job.lease_fence).get(
                "code"
            )
            != "automation_heartbeat"
        ):
            raise WorkflowError("hourly_heartbeat_refused")
        selected = CorpusInventory(
            source_root=inventory.source_root,
            incomplete_messages=0,
            files=tuple(item for item in inventory.files if item.message_id in expected),
        )
        inventory_path = control / ("export-inventory-" + job.run_id.hex + ".json")
        if inventory_path.exists():
            raise WorkflowError("hourly_inventory_exists")
        _write_private(inventory_path, selected.model_dump(mode="json"))
        saved.update(
            state="exported",
            proof_sha256=hashlib.sha256(proof.read_bytes()).hexdigest(),
            inventory_sha256=hashlib.sha256(inventory_path.read_bytes()).hexdigest(),
        )
        _write_private(pending, saved)
        # This is local export evidence, NOT an archive receipt, filing completion or delivery.
        return {"code": "hourly_export_pending_intake"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    args = parser.parse_args()
    try:
        settings = HourlySettings.model_validate_json(private_text(args.settings))
        print(json.dumps(run_once(settings, HourlyClient(settings))), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- no private profile/path, script output or parser payload
        print('{"code":"hourly_worker_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
