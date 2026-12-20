"""Explicit operator migration/status only. Not a scheduler and not reachable from the worker wire."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from pao.filebot_wire import load_server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    status = commands.add_parser("status")
    status.add_argument("--run-id", required=True, type=UUID)
    expire = commands.add_parser("expire-collection")
    expire.add_argument("--run-id", required=True, type=UUID)
    abandon = commands.add_parser("abandon-unstarted-agent")
    abandon.add_argument("--run-id", required=True, type=UUID)
    args = parser.parse_args()
    try:
        store, _, _ = load_server(args.settings)
        if args.command == "init":
            store.initialize()
            result = {"code": "filebot_schema_ready", "schedule_state": "not_installed"}
        elif args.command == "expire-collection":
            store.expire_collection(args.run_id)
            result = {"code": "collection_expired", "export_replayed": False}
        elif args.command == "abandon-unstarted-agent":
            from pao.agent_sessions import abandon_unstarted

            abandon_unstarted(store, args.run_id)
            result = {"code": "unstarted_agent_abandoned", "turn_replayed": False}
        else:
            result = store.status(args.run_id)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private runtime errors never cross the process boundary
        print('{"code":"filebot_admin_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
