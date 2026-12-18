"""Finite private operator commands for metadata; never invoked by model content."""

import argparse
import json
import time
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pao.chat_config import private_text
from pao.cleanup_trial import TrialLimits
from pao.email_extract import _capture
from pao.email_metadata import EmailMetadataError, MetadataBudget, read_metadata
from pao.email_metadata_store import MetadataStore, expected_markers
from pao.export_store import private_root


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    enabled: bool = False
    database_url_file: str
    archive_root: str
    scope_id: UUID
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    max_messages: int = Field(default=32, ge=1, le=32)
    deadline_seconds: int = Field(default=90, ge=10, le=300)


def run(action, settings_file):
    settings = Settings.model_validate_json(private_text(Path(settings_file)))
    if not settings.enabled or action not in {"initialize", "start", "step", "finalize", "status"}:
        raise EmailMetadataError("email_metadata_operator_disabled")
    dsn = private_text(Path(settings.database_url_file))
    store = MetadataStore(dsn)
    if action == "initialize":
        store.initialize()
        return {"code": "email_metadata_schema_verified"}
    deadline = time.monotonic() + settings.deadline_seconds
    manifest, _ = _capture(dsn, settings.scope_id, max_records=50000, deadline=deadline)
    if manifest.inventory_sha256 != settings.snapshot_sha256:
        raise EmailMetadataError("email_metadata_snapshot_stale")
    if action == "start":
        store.start(settings.scope_id, manifest, deadline=deadline)
    elif action == "step":
        pending = store.pending(
            settings.scope_id, manifest, deadline=deadline, limit=settings.max_messages
        )
        budget = MetadataBudget(
            TrialLimits(
                max_messages=32,
                max_files=32,
                max_input_bytes=2 * 1024 * 1024,
                deadline_seconds=settings.deadline_seconds,
            ),
            deadline,
        )
        archive = private_root(Path(settings.archive_root))
        values = [read_metadata(archive, message, budget) for message in pending]
        if time.monotonic() >= deadline:
            raise EmailMetadataError("email_metadata_deadline")
        store.put(settings.scope_id, manifest, values, deadline=deadline)
    elif action == "finalize":
        store.finalize(settings.scope_id, manifest, deadline=deadline)
    with store.connection(deadline) as c:
        key, markers, state = store._generation(c, settings.scope_id, manifest)
        count = len(store._records(c, key, markers))
    return {
        "code": "email_metadata_" + action,
        "state": state,
        "expected_messages": len(expected_markers(manifest)),
        "indexed_messages": count,
    }


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        raise EmailMetadataError("email_metadata_arguments_invalid")


def main(argv=None):
    try:
        parser = SafeParser(description=__doc__)
        parser.add_argument("action", choices=["initialize", "start", "step", "finalize", "status"])
        parser.add_argument("--settings", type=Path, required=True)
        args = parser.parse_args(argv)
        result = run(args.action, args.settings)
    except Exception:  # noqa: BLE001 -- no private raw DSN/path/marker errors.
        print('{"code":"email_metadata_operator_failed"}')
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
