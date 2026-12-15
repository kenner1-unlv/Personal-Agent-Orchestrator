"""One-shot completed-export observation producer. No network, Outlook or acceptance side effects.

An observation is untrusted input for future authenticated intake, not a receipt or policy grant.
Full fingerprints/paths stay in private runtime; stdout contains counts/fixed status codes only.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from pao.chat_config import private_text
from pao.corpus import build_inventory, load_inventory
from pao.export_gate import ExportGateError
from pao.export_store import private_root, sync_directory
from pao.export_worker import WorkerConfig


def observe(config: WorkerConfig):
    source = private_root(Path(config.export_source))
    baseline = load_inventory(Path(config.inventory_file), config.inventory_sha256)
    if str(source) != baseline.source_root:
        raise ExportGateError("folder_check_source_mismatch")
    current = build_inventory(source)
    known = {item.relative: item for item in baseline.files}
    present = {item.relative: item for item in current.files}
    changed = tuple(
        item
        for path, item in present.items()
        if path not in known or (item.size, item.sha256) != (known[path].size, known[path].sha256)
    )
    missing = tuple(item for path, item in known.items() if path not in present)
    state = (
        "changes_detected"
        if changed
        else "incomplete_exports"
        if current.incomplete_messages
        else "observed_source_gaps"
        if missing
        else "no_observed_changes"
    )
    raw = current.model_dump_json().encode()
    observation = {
        "kind": "folder_observation",
        "scan_id": str(uuid4()),
        "worker_id": config.worker_id,
        "profile_id": config.profile_id,
        "baseline_inventory_sha256": config.inventory_sha256,
        "candidate_inventory_sha256": hashlib.sha256(raw).hexdigest(),
        "state": state,
        "inventory": current.model_dump(mode="json"),
        "changed": [item.model_dump() for item in changed],
        "missing": [item.model_dump() for item in missing],
        "accepted": False,
    }
    summary = {
        "code": state,
        "completed_messages": len({f.message_id for f in current.files}),
        "changed_files": len(changed),
        "changed_messages": len({f.message_id for f in changed}),
        "observed_missing_files": len(missing),
        "incomplete_exports": current.incomplete_messages,
        "accepted": False,
        "notification_sent": False,
    }
    return observation, summary


def check_once(config: WorkerConfig):
    control = private_root(Path(config.spool_root))
    source = Path(config.export_source).resolve()
    if control == source or source in control.parents or control in source.parents:
        raise ExportGateError("folder_check_control_source_overlap")
    observation, summary = observe(config)
    # Quiet/no-change checks create no payload or local acknowledgement. Changed/incomplete
    # observations are private evidence only and never advance the authoritative baseline.
    if summary["code"] != "no_observed_changes":
        path = control / ("observation-" + observation["scan_id"] + ".json")
        raw = json.dumps(observation, ensure_ascii=True, separators=(",", ":")).encode()
        if len(raw) > 64 * 1024 * 1024:
            raise ExportGateError("folder_check_observation_too_large")
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        sync_directory(control)
        summary["observation_saved"] = True
    else:
        summary["observation_saved"] = False
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    args = parser.parse_args()
    try:
        config = WorkerConfig.model_validate_json(private_text(args.settings))
        print(json.dumps(check_once(config)), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- never print private paths, payloads or validation inputs
        print('{"code":"folder_check_failed","accepted":false,"notification_sent":false}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
