"""Create ONE synthetic native Filebot job in an explicitly disposable database.

No model call, production mail, Telegram send, schedule or ledger mutation occurs here.
All paths/configuration inputs are private owner runtime files outside Git.
"""

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from psycopg.conninfo import conninfo_to_dict

from pao.agent_contracts import AgentProfile
from pao.chat_config import private_text
from pao.corpus import CorpusFile, CorpusInventory, build_inventory, checked_file
from pao.export_gate import ExportFile, ExportManifest, ExportRequest
from pao.export_store import private_root
from pao.filebot_contracts import WeeklyPolicy
from pao.filebot_review import prepare
from pao.filebot_store import FilebotStore
from pao.intake_models import FolderGrant, FolderSettings, inventory_sha, notice_from_settings
from pao.intake_store import IntakeStore
from pao.intake_worker import _write_private
from pao.knowledge import KnowledgeStore


def create(root, dsn_file, enrollment_file):
    dsn = private_text(dsn_file)
    if not re.fullmatch(r"pao_test_filebot_[a-f0-9]{12}", conninfo_to_dict(dsn).get("dbname", "")):
        raise ValueError("explicit_disposable_database_required")
    if not root.is_absolute() or root.resolve() != root or root.exists():
        raise ValueError("fresh_private_trial_root_required")
    # Validate existing parent before creating any file or database state.
    private_root(root.parent)
    root.mkdir(mode=0o700)
    private_root(root)
    enrollment = json.loads(private_text(enrollment_file))
    profile = AgentProfile.model_validate_json(json.dumps(enrollment["agent_profile"]))
    if profile.transport != "codex_exec" or profile.profile_id != "filebot-readonly-synthetic":
        raise ValueError("synthetic_profile_required")
    policy = WeeklyPolicy(
        policy_id=uuid4(),
        version=1,
        collection_enabled=True,
        worker_binding=enrollment["worker_binding"],
        agent_profile=profile,
    )
    source, archive, control = (root / name for name in ("source", "archive", "control"))
    for path in (source, archive, control):
        path.mkdir(mode=0o700)
    settings = FolderSettings(
        grant_id=uuid4(),
        grant_version=1,
        worker_id="synthetic-filebot",
        profile_id="synthetic",
        export_source=str(source),
        control_root=str(control),
        ssh_alias="synthetic-only",
    )
    grant = FolderGrant(
        grant_id=settings.grant_id,
        version=1,
        worker_id=settings.worker_id,
        profile_id=settings.profile_id,
        source_root=str(source),
        configuration_sha256=settings.configuration_sha256(),
        enabled=True,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
        max_inventory_files=32,
        max_changed_files=16,
        max_changed_bytes=1024**2,
        max_catalog_versions=64,
    )
    _write_private(root / "grant.json", grant.model_dump(mode="json"))
    intake = IntakeStore(
        dsn, archive, lambda: FolderGrant.model_validate_json(private_text(root / "grant.json"))
    )
    intake.initialize()
    knowledge = KnowledgeStore(dsn)
    knowledge.initialize()
    baseline = CorpusInventory(source_root=str(source), incomplete_messages=0, files=())
    knowledge.complete_inventory(inventory_sha(baseline), [])
    intake.seed(baseline, inventory_sha(baseline), {})
    message = hashlib.sha256(b"pao explicit synthetic filebot trial message").hexdigest()
    folder = source / message
    folder.mkdir(mode=0o700)
    (folder / "body.txt").write_text(
        "SYNTHETIC TEST ONLY. No real business document. Example Supplier proposed a sample delivery "
        "date of 2027-01-09. The owner has not approved it; confirmation is outstanding. "
        "No actual purchase or shipment exists.",
        encoding="utf-8",
    )
    (folder / "message.msg").write_bytes(b"Synthetic fixture, not an Outlook-exported message.")
    _write_private(folder / "complete.json", {"schemaVersion": 1, "id": message, "attachments": []})
    inventory = build_inventory(source)
    notice = notice_from_settings(settings, inventory_sha(baseline), inventory)
    plan = intake.notice(notice)
    for batch in plan["requests"]:
        request = ExportRequest.model_validate_json(json.dumps(batch["request"]))
        files = [CorpusFile.model_validate_json(json.dumps(item)) for item in batch["files"]]
        payloads = {
            f"objects/{i:04d}": checked_file(source, item, materialize=True)
            for i, item in enumerate(files)
        }
        manifest = ExportManifest(
            request=request,
            export_complete=True,
            files=tuple(
                ExportFile(path=name, size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                for name, raw in sorted(payloads.items())
            ),
        )
        intake.accept(notice.notice_id(), batch["index"], manifest, payloads)
    intake.finish(notice.notice_id())
    workflows = FilebotStore(dsn)
    workflows.initialize()
    result = prepare(workflows, policy, intake, notice.notice_id(), [message])
    _write_private(root / "policy.json", policy.model_dump(mode="json"))
    _write_private(
        root / "intake.json",
        {
            "database_url_file": str(dsn_file),
            "archive_root": str(archive),
            "grant_file": str(root / "grant.json"),
        },
    )
    _write_private(
        root / "server.json",
        {
            "database_url_file": str(dsn_file),
            "policy_file": str(root / "policy.json"),
            "intake_settings_file": str(root / "intake.json"),
            "dispatch_enabled": True,
        },
    )
    _write_private(root / "trial.json", {**result, "policy_sha256": policy.digest})
    return {
        "code": "synthetic_filebot_prepared",
        "business_files_processed": 0,
        "production_state_changed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--database-url-file", required=True, type=Path)
    parser.add_argument("--enrollment-file", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(
            json.dumps(create(args.runtime_root, args.database_url_file, args.enrollment_file)),
            flush=True,
        )
        return 0
    except Exception:  # noqa: BLE001 -- no DSN, source, account or private config exception output
        print('{"code":"synthetic_filebot_preparation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
