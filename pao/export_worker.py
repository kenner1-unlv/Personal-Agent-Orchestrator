"""One supervised Windows export job over outbound, restricted SSH. No daemon/schedule."""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from pydantic import Field

from pao.chat_config import private_text
from pao.export_gate import (
    MAX_BATCH_BYTES,
    CorpusRequest,
    ExportBinding,
    ExportContract,
    ExportFile,
    ExportGateError,
    ExportManifest,
    parse_export_request,
)
from pao.export_store import private_root, sync_directory
from pao.processes import background_options


class WorkerConfig(ExportContract):
    ssh_alias: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    spool_root: str
    exporter_path: str
    exporter_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    store_name: str = Field(min_length=1, max_length=256)
    worker_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    profile_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    scope_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    days_back: int = Field(ge=1, le=30)
    max_files: int = Field(ge=1, le=10000)
    max_bytes: int = Field(ge=1, le=MAX_BATCH_BYTES)
    mode: str = Field(pattern=r"^(synthetic|outlook_snapshot|existing_exports|corpus)$")
    allow_local_snapshot: bool = False
    export_source: str = ""
    max_messages: int = Field(default=1, ge=1, le=100)
    inventory_file: str = ""
    inventory_sha256: str = Field(default="0" * 64, pattern=r"^[a-f0-9]{64}$")

    def binding(self):
        return ExportBinding(
            worker_id=self.worker_id,
            profile_id=self.profile_id,
            scope_id=self.scope_id,
            exporter_sha256=self.exporter_sha256,
            configuration_sha256=hashlib.sha256(self.model_dump_json().encode()).hexdigest(),
        )


class SSHClient:
    def __init__(self, alias):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", alias):
            raise ExportGateError("export_ssh_alias_invalid")
        self.alias = alias

    def call(self, data):
        raw = json.dumps(data).encode()
        if len(raw) > 90 * 1024 * 1024:
            raise ExportGateError("export_quota_exceeded")
        # Server-side authorized_keys forced command determines identity and executable.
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
                self.alias,
                "pao-export-wire",
            ],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
            **background_options(),
        )
        if result.returncode or len(result.stdout) > 16384:
            raise ExportGateError("export_transport_failed")
        return json.loads(result.stdout)


def existing_exports(config):
    """Read selected complete legacy messages without writing to the existing export tree.

    This first supervised import selects the most recently completed messages, not all mail.
    It never launches Outlook or reruns the exporter; no cursor/freshness claim is made.
    """
    source = private_root(Path(config.export_source))
    spool = Path(config.spool_root).resolve()
    if source == spool or source in spool.parents or spool in source.parents:
        raise ExportGateError("export_source_spool_overlap")
    candidates = []
    for directory in source.iterdir():
        if not re.fullmatch(r"[a-f0-9]{64}", directory.name):
            continue
        info = directory.lstat()
        if directory.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ExportGateError("export_link_rejected")
        marker = directory / "complete.json"
        if marker.is_file() and not marker.is_symlink():
            candidates.append((marker.stat().st_mtime_ns, directory.name, directory))
        if len(candidates) > 50000:
            raise ExportGateError("export_scope_too_large")
    chosen = sorted(candidates, reverse=True)[: config.max_messages]
    if not chosen:
        raise ExportGateError("export_no_completed_messages")
    payloads, mapping = {}, {}
    total = 0
    for _, _, directory in chosen:
        marker = directory / "complete.json"
        with marker.open("rb") as handle:
            marker_bytes = handle.read(65537)
        if len(marker_bytes) > 65536:
            raise ExportGateError("export_metadata_too_large")
        record = json.loads(marker_bytes.decode("utf-8-sig"))
        if record.get("schemaVersion") != 1 or record.get("id") != directory.name:
            raise ExportGateError("export_metadata_invalid")
        attachments = record.get("attachments")
        if not isinstance(attachments, list) or len(attachments) > config.max_files:
            raise ExportGateError("export_metadata_invalid")
        names = {"message.msg": None, "body.txt": None, "complete.json": None}
        for item in attachments:
            name, digest = item["file"], item["sha256"]
            if (
                not isinstance(name, str)
                or name in names
                or any(c in name for c in "/\\:")
                or not name.startswith("attachment-")
                or not re.fullmatch(r"[a-f0-9]{64}", digest)
            ):
                raise ExportGateError("export_metadata_invalid")
            names[name] = digest
        for name, expected_digest in names.items():
            path = directory / name
            info = path.lstat()
            if (
                path.is_symlink()
                or getattr(info, "st_file_attributes", 0) & 0x400
                or info.st_nlink != 1
            ):
                raise ExportGateError("export_link_rejected")
            total += info.st_size
            if total > config.max_bytes or len(payloads) + 2 > config.max_files:
                raise ExportGateError("export_quota_exceeded")
            with path.open("rb") as handle:
                content = handle.read(config.max_bytes + 1)
            if len(content) != info.st_size or path.stat().st_mtime_ns != info.st_mtime_ns:
                raise ExportGateError("export_changed_during_read")
            if name == "complete.json" and content != marker_bytes:
                raise ExportGateError("export_changed_during_read")
            if expected_digest and hashlib.sha256(content).hexdigest() != expected_digest:
                raise ExportGateError("export_hash_mismatch")
            opaque = f"objects/{len(payloads):08d}"
            payloads[opaque] = content
            mapping[opaque] = directory.name + "/" + name
    payloads["provenance.json"] = json.dumps(
        {"coverage": "existing_export_subset", "selected_messages": len(chosen), "files": mapping},
        sort_keys=True,
    ).encode()
    if sum(map(len, payloads.values())) > config.max_bytes:
        raise ExportGateError("export_quota_exceeded")
    return payloads


def collect_files(root, config):
    """Seal private bytes using opaque portable names; preserve names in private mapping."""
    payloads, mapping = {}, {}
    total = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in dirs:
            path = Path(directory) / name
            if path.is_symlink() or (getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
                raise ExportGateError("export_link_rejected")
        for name in sorted(files):
            if name == ".export.lock":
                continue
            path = Path(directory) / name
            info = path.lstat()
            if path.is_symlink() or (getattr(info, "st_file_attributes", 0) & 0x400):
                raise ExportGateError("export_link_rejected")
            total += info.st_size
            if total > config.max_bytes or len(payloads) + 2 > config.max_files:
                raise ExportGateError("export_quota_exceeded")
            with path.open("rb") as handle:
                content = handle.read(config.max_bytes + 1)
            if len(content) != info.st_size:
                raise ExportGateError("export_changed_during_read")
            opaque = f"objects/{len(payloads):08d}"
            payloads[opaque] = content
            mapping[opaque] = path.relative_to(root).as_posix()
    payloads["provenance.json"] = json.dumps(mapping, sort_keys=True).encode()
    if sum(map(len, payloads.values())) > config.max_bytes:
        raise ExportGateError("export_quota_exceeded")
    return payloads


def make_manifest(request, payloads):
    return ExportManifest(
        request=request,
        export_complete=True,
        files=tuple(
            ExportFile(path=name, size=len(content), sha256=hashlib.sha256(content).hexdigest())
            for name, content in sorted(payloads.items())
        ),
    )


def run_process(command, env, client, request, timeout, config):
    """Discard private application output; renew lease and bound the worker-owned process."""
    with subprocess.Popen(
        command,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **background_options(),
    ) as process:
        start = time.monotonic()
        try:
            while process.poll() is None:
                if time.monotonic() - start > timeout:
                    raise ExportGateError("export_process_timeout")
                # Sampling is not a hard filesystem quota: unattended mode is not enabled.
                sizes = count = 0
                for directory, _, files in os.walk(env["PAO_WORKER_DEST"]):
                    for name in files:
                        sizes += (Path(directory) / name).lstat().st_size
                        count += 1
                if sizes > config.max_bytes or count > config.max_files:
                    raise ExportGateError("export_quota_exceeded")
                client.call({"action": "heartbeat", "job_id": str(request.job_id)})
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
            if process.returncode:
                raise ExportGateError("export_process_failed")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def run_once(config, client):
    root = private_root(Path(config.spool_root))
    # OS-level lock prevents two local processes claiming distinct jobs concurrently.
    lock_path = root / ".worker.lock"
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            lock.write(b"0")
            lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pending = root / "pending.json"
        if pending.exists():
            saved = json.loads(pending.read_text())
            receipt = client.call({"action": "receipt", "job_id": saved["job_id"]})["receipt"]
            if not receipt and config.mode == "corpus" and "request" in saved:
                status = client.call({"action": "status", "job_id": saved["job_id"]})["status"]
                if status["state"] == "cancelled" and not status["archive_verified"]:
                    # Explicit owner replacement leaves an authoritative cancelled state.
                    # Preserve the uncertain evidence; receipt absence alone never retires it.
                    pending.rename(root / ("retired-" + saved["job_id"] + ".json"))
                    sync_directory(root)
                    return {"code": "export_cancelled_pending_retired"}
                # Receipt lookup precedes one idempotent redelivery on explicit process
                # resume. Never rerun Outlook or change the request/bytes after uncertainty.
                from pao.corpus import batch_payloads, load_inventory

                request = parse_export_request(json.dumps(saved["request"]))
                if (
                    not isinstance(request, CorpusRequest)
                    or request.binding != config.binding()
                    or request.inventory_sha256 != config.inventory_sha256
                ):
                    raise ExportGateError("corpus_request_mismatch")
                client.call({"action": "heartbeat", "job_id": str(request.job_id)})
                inventory = load_inventory(Path(config.inventory_file), config.inventory_sha256)
                payloads = batch_payloads(inventory, request, config.export_source)
                manifest = make_manifest(request, payloads)
                if (
                    hashlib.sha256(manifest.model_dump_json().encode()).hexdigest()
                    != saved["manifest_sha256"]
                ):
                    raise ExportGateError("export_reconciliation_required")
                response = client.call(
                    {
                        "action": "accept",
                        "manifest": manifest.model_dump(mode="json"),
                        "payloads": {k: base64.b64encode(v).decode() for k, v in payloads.items()},
                    }
                )
                receipt = response["receipt"]
            if not receipt or receipt["manifest_sha256"] != saved["manifest_sha256"]:
                raise ExportGateError("export_reconciliation_required")
            pending.rename(root / ("ack-" + saved["job_id"] + ".json"))
            sync_directory(root)
            return {"code": "export_receipt_reconciled", "receipt": receipt}
        response = client.call({"action": "claim"})
        if response["request"] is None:
            return {"code": "export_no_job"}
        request = parse_export_request(json.dumps(response["request"]))
        if request.binding != config.binding():
            raise ExportGateError("export_binding_mismatch")
        if config.mode == "corpus":
            from pao.corpus import batch_payloads, load_inventory

            if (
                not isinstance(request, CorpusRequest)
                or request.inventory_sha256 != config.inventory_sha256
            ):
                raise ExportGateError("corpus_request_mismatch")
            inventory = load_inventory(Path(config.inventory_file), config.inventory_sha256)
            client.call({"action": "heartbeat", "job_id": str(request.job_id)})
            payloads = batch_payloads(inventory, request, config.export_source)
            client.call({"action": "heartbeat", "job_id": str(request.job_id)})
        elif config.mode == "existing_exports":
            payloads = existing_exports(config)
        else:
            job = root / str(request.batch_id)
            job.mkdir(mode=0o700)  # never replay a partially executed job into an existing spool
            exported = job / "export"
            exported.mkdir(mode=0o700)
        if config.mode == "synthetic":
            (exported / "synthetic.txt").write_bytes(b"synthetic worker trial; no mailbox access")
        elif config.mode == "outlook_snapshot":
            if os.name != "nt" or not config.allow_local_snapshot:
                raise ExportGateError("export_snapshot_not_authorized")
            original = Path(config.exporter_path)
            if (
                original.is_symlink()
                or hashlib.sha256(original.read_bytes()).hexdigest() != config.exporter_sha256
            ):
                raise ExportGateError("export_script_mismatch")
            pinned = job / "approved.ps1"
            pinned.write_bytes(original.read_bytes())
            if hashlib.sha256(pinned.read_bytes()).hexdigest() != config.exporter_sha256:
                raise ExportGateError("export_script_mismatch")
            env = {
                **os.environ,
                "PAO_WORKER_STORE": config.store_name,
                "PAO_WORKER_DAYS": str(config.days_back),
                "PAO_WORKER_DEST": str(exported),
                "PAO_WORKER_SCRIPT": str(pinned),
                "PAO_WORKER_JOB": str(job),
            }
            script = Path(__file__).with_name("outlook_snapshot.ps1")
            powershell = str(
                Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            )
            run_process(
                [powershell, "-NoProfile", "-NonInteractive", "-File", str(script)],
                env,
                client,
                request,
                1800,
                config,
            )
        if config.mode not in {"existing_exports", "corpus"}:
            payloads = collect_files(exported, config)
        manifest = make_manifest(request, payloads)
        digest = hashlib.sha256(manifest.model_dump_json().encode()).hexdigest()
        # Persist uncertainty BEFORE transfer; a restart looks up receipt, never re-exports.
        with pending.open("x", encoding="utf-8") as handle:
            json.dump(
                {
                    "job_id": str(request.job_id),
                    "manifest_sha256": digest,
                    "request": request.model_dump(mode="json"),
                },
                handle,
            )
            handle.flush()
            os.fsync(handle.fileno())
        sync_directory(root)
        response = client.call(
            {
                "action": "accept",
                "manifest": manifest.model_dump(mode="json"),
                "payloads": {k: base64.b64encode(v).decode() for k, v in payloads.items()},
            }
        )
        receipt = response["receipt"]
        if receipt["manifest_sha256"] != digest:
            raise ExportGateError("export_receipt_mismatch")
        pending.rename(root / ("ack-" + str(request.job_id) + ".json"))
        sync_directory(root)
        return {"code": "export_archive_verified", "receipt": receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--binding", action="store_true", help="Print opaque binding digests only")
    parser.add_argument("--max-batches", type=int, default=1)
    args = parser.parse_args()
    try:
        config = WorkerConfig.model_validate_json(private_text(args.settings))
        if not 1 <= args.max_batches <= 1000:
            raise ExportGateError("corpus_run_limit_invalid")
        if args.binding:
            print(json.dumps(config.binding().model_dump()))
        else:
            for _ in range(args.max_batches):
                result = run_once(config, SSHClient(config.ssh_alias))
                print(json.dumps(result), flush=True)
                if result["code"] == "export_no_job":
                    break
        return 0
    except Exception:  # noqa: BLE001 -- private runtime boundary, exits nonzero
        print('{"code":"export_worker_stopped"}')
        return 1


if __name__ == "__main__":
    sys.exit(main())
