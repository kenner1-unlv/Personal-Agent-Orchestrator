"""Fixed SSH intake protocol and separately invoked owner migration/seed/cancel commands."""

import argparse
import base64
import json
import sys
from pathlib import Path

from pao.chat_config import private_text
from pao.export_gate import MAX_BATCH_BYTES, ExportManifest
from pao.intake_models import WIRE_LIMIT, FolderGrant, FolderIdentity, FolderNotice, IntakeError
from pao.intake_store import IntakeStore


def load_intake(path):
    settings = json.loads(private_text(path))
    required = {"database_url_file", "archive_root", "grant_file"}
    if not required <= set(settings) or set(settings) - required - {"rag_settings_file"}:
        raise IntakeError("intake_settings_invalid")

    def current_grant():
        return FolderGrant.model_validate_json(private_text(Path(settings["grant_file"])))

    store = IntakeStore(
        private_text(Path(settings["database_url_file"])),
        Path(settings["archive_root"]),
        current_grant,
    )
    # Trusted server configuration only. Never selected from a notice/document/worker request.
    store.rag_settings_file = settings.get("rag_settings_file")
    return store


def dispatch(store, data):
    if not isinstance(data, dict) or not isinstance(data.get("identity"), dict):
        raise IntakeError("intake_protocol_invalid")
    identity = FolderIdentity.model_validate_json(json.dumps(data["identity"]))
    if not identity.matches(store.grant()):
        raise IntakeError("intake_identity_mismatch")
    action = data.get("action")
    if action in {"rag_status", "rag_step"} and set(data) == {"action", "identity"}:
        from pao.rag_bridge import run_action

        return run_action(
            store, getattr(store, "rag_settings_file", None), process=action == "rag_step"
        )
    if action == "checkpoint" and set(data) == {"action", "identity"}:
        return store.checkpoint()
    if action == "notice" and set(data) == {"action", "identity", "notice"}:
        return store.notice(FolderNotice.model_validate_json(json.dumps(data["notice"])))
    if action in {"status", "plan", "finish"} and set(data) == {"action", "identity", "notice_id"}:
        notice_id = data["notice_id"]
        if (
            not isinstance(notice_id, str)
            or len(notice_id) != 64
            or any(c not in "0123456789abcdef" for c in notice_id)
        ):
            raise IntakeError("intake_notice_invalid")
        return getattr(store, action)(notice_id)
    if action == "accept" and set(data) == {
        "action",
        "identity",
        "notice_id",
        "index",
        "manifest",
        "payloads",
    }:
        encoded = data["payloads"]
        if (
            not isinstance(encoded, dict)
            or len(encoded) > 400
            or any(type(value) is not str for value in encoded.values())
        ):
            raise IntakeError("intake_payload_invalid")
        if sum(map(len, encoded.values())) > (MAX_BATCH_BYTES + 2) // 3 * 4 + 4 * len(encoded):
            raise IntakeError("intake_payload_too_large")
        payloads = {name: base64.b64decode(value, validate=True) for name, value in encoded.items()}
        if sum(map(len, payloads.values())) > MAX_BATCH_BYTES:
            raise IntakeError("intake_payload_too_large")
        manifest = ExportManifest.model_validate_json(json.dumps(data["manifest"]))
        return {"receipt": store.accept(data["notice_id"], data["index"], manifest, payloads)}
    raise IntakeError("intake_protocol_invalid")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("wire")
    commands.add_parser("init")
    seed = commands.add_parser("seed")
    seed.add_argument("--corpus-settings", required=True, type=Path)
    for command in ("status", "cancel"):
        p = commands.add_parser(command)
        p.add_argument("--notice-id", required=True)
    args = parser.parse_args()
    try:
        data = None
        if args.command == "wire":
            raw = sys.stdin.buffer.read(WIRE_LIMIT + 1)
            if len(raw) > WIRE_LIMIT:
                raise IntakeError("intake_request_too_large")
            data = json.loads(raw)
        # Load current scope after bounded stdin, never retain a pre-read authorization.
        store = load_intake(args.settings)
        if args.command == "wire":
            result = dispatch(store, data)
        elif args.command == "init":
            store.initialize()
            result = {"code": "intake_schema_ready"}
        elif args.command == "seed":
            from pao.corpus_cli import verified_sources
            from pao.export_wire import load_server

            baseline, policy = load_server(args.corpus_settings)
            sources = verified_sources(baseline, policy)
            result = store.seed(baseline.inventory, policy.corpus_inventory_sha256, sources)
        elif args.command == "status":
            result = store.status(args.notice_id)
        else:
            store.cancel(args.notice_id)
            result = {"code": "intake_notice_cancelled"}
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- credential/private-payload safe boundary
        print('{"code":"intake_operation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
