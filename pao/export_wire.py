"""One bounded JSON request per SSH process; install behind an SSH forced command.

Only the operator CLI can migrate, queue or cancel. Wire clients cannot choose identity,
policies, storage locations or executables. Nothing is connected to Telegram.
"""

import argparse
import base64
import json
import sys
from pathlib import Path
from uuid import UUID

from pao.chat_config import private_text
from pao.export_gate import ExportGateError, ExportManifest, ExportPolicy
from pao.export_store import ExportStore

WIRE_LIMIT = 90 * 1024 * 1024


def load_server(path):
    settings = json.loads(private_text(path))
    if set(settings) not in (
        {"database_url_file", "archive_root", "policy_file"},
        {"database_url_file", "archive_root", "policy_file", "inventory_file"},
    ):
        raise ExportGateError("export_settings_invalid")
    policy = ExportPolicy.model_validate_json(private_text(Path(settings["policy_file"])))
    inventory = None
    if "inventory_file" in settings:
        from pao.corpus import load_inventory

        if policy.corpus_inventory_sha256 is None:
            raise ExportGateError("corpus_inventory_required")
        inventory = load_inventory(Path(settings["inventory_file"]), policy.corpus_inventory_sha256)
    elif policy.corpus_inventory_sha256 is not None:
        raise ExportGateError("corpus_inventory_required")
    store = ExportStore(
        private_text(Path(settings["database_url_file"])),
        Path(settings["archive_root"]),
        inventory=inventory,
    )
    return store, policy


def dispatch(store, policy, data):
    if not isinstance(data, dict):
        raise ExportGateError("export_protocol_invalid")
    action = data.get("action")
    if action == "claim" and set(data) == {"action"}:
        request = store.claim(policy)
        return {"request": request.model_dump(mode="json") if request else None}
    if action in {"heartbeat", "receipt", "status"} and set(data) == {"action", "job_id"}:
        job_id = UUID(data["job_id"])
        if action == "heartbeat":
            store.heartbeat(job_id, policy)
            return {"heartbeat": True}
        if action == "status":
            return {"status": store.status(job_id, policy.binding.worker_id)}
        return {"receipt": store.receipt(job_id, policy.binding.worker_id)}
    if action == "accept" and set(data) == {"action", "manifest", "payloads"}:
        manifest = ExportManifest.model_validate_json(json.dumps(data["manifest"]))
        encoded = data["payloads"]
        if not isinstance(encoded, dict) or len(encoded) > policy.max_files:
            raise ExportGateError("export_quota_exceeded")
        if sum(len(value) for value in encoded.values()) > (
            policy.max_bytes + 2
        ) // 3 * 4 + 4 * len(encoded):
            raise ExportGateError("export_quota_exceeded")
        payloads = {name: base64.b64decode(value, validate=True) for name, value in encoded.items()}
        return {"receipt": store.accept(manifest, payloads, policy)}
    raise ExportGateError("export_protocol_invalid")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("wire")
    queue = commands.add_parser("queue")
    queue.add_argument("--key", required=True)
    corpus_queue = commands.add_parser("queue-corpus")
    corpus_queue.add_argument("--retry-failed", action="store_true")
    cancel = commands.add_parser("cancel")
    cancel.add_argument("--job-id", type=UUID, required=True)
    status = commands.add_parser("status")
    status.add_argument("--job-id", type=UUID, required=True)
    args = parser.parse_args()
    try:
        data = None
        if args.command == "wire":
            raw = sys.stdin.buffer.read(WIRE_LIMIT + 1)
            if len(raw) > WIRE_LIMIT:
                raise ExportGateError("export_quota_exceeded")
            data = json.loads(raw)
        # An authenticated SSH peer may delay stdin indefinitely. Never snapshot policy
        # before that wait: a later revoke/config replacement must apply to this request.
        store, policy = load_server(args.settings)
        if args.command == "init":
            store.initialize()
            result = {"code": "export_schema_ready"}
        elif args.command == "queue":
            request = store.enqueue(policy, args.key)
            result = {"job_id": str(request.job_id), "code": "export_queued"}
        elif args.command == "queue-corpus":
            result = store.queue_corpus(policy, retry_failed=args.retry_failed)
        elif args.command == "cancel":
            store.cancel(args.job_id, policy.binding.worker_id)
            result = {"code": "export_cancelled"}
        elif args.command == "status":
            result = store.status(args.job_id, policy.binding.worker_id)
        else:
            result = dispatch(store, policy, data)
        sys.stdout.write(json.dumps(result))
        return 0
    except Exception:  # noqa: BLE001 -- credential-safe CLI boundary, exits nonzero
        # Do not serialize Pydantic inputs, database errors, paths or underlying exceptions.
        sys.stdout.write('{"code":"export_request_rejected"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
