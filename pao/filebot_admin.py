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
    args = parser.parse_args()
    try:
        store, _, _ = load_server(args.settings)
        if args.command == "init":
            store.initialize()
            result = {"code": "filebot_schema_ready", "schedule_state": "not_installed"}
        else:
            result = store.status(args.run_id)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private runtime errors never cross the process boundary
        print('{"code":"filebot_admin_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
