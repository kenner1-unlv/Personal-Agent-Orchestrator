"""Owner/controller queue entry point; never exposed as a worker/model tool."""

import argparse
import json
from pathlib import Path

from pao.automation_wire import load_automation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("command", choices=["init", "tick", "run-now", "status"])
    args = parser.parse_args()
    try:
        queue, workflows, policy, settings = load_automation(args.settings)
        if args.command == "init":
            workflows.initialize()
            queue.initialize()
            result = {"code": "automation_schema_ready"}
        elif args.command == "status":
            pending = queue.pending(policy)
            result = {
                "code": "automation_status",
                "pending_intent": str(pending[0]) if pending else None,
                "schedule_enabled": settings["schedule_enabled"],
            }
        else:
            intent = queue.request(
                policy,
                manual=args.command == "run-now",
                schedule_enabled=settings["schedule_enabled"],
            )
            result = {
                "code": "automation_waiting" if intent else "automation_not_due",
                "intent_id": str(intent) if intent else None,
                "execution_started": False,
            }
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private configuration/DSN and exceptions stay out of logs
        print('{"code":"automation_operation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
