"""Owner-invoked read-only snapshot pinning for separate private cleanup trials.

Never outputs source content, paths or connection values. Does not migrate any schema or
advance intake/index state. The explicit owner invocation, not a document, authorizes this read.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path

import psycopg

from pao.corpus import CorpusInventory
from pao.export_store import private_root, sync_directory
from pao.intake_models import inventory_sha
from pao.intake_store import verify_intake_schema
from pao.intake_wire import load_intake
from pao.knowledge import verify_knowledge_schema
from pao.schema import connect


def make_manifest(snapshot, inventory, sources):
    from pao.cleanup_trial import TrialManifest

    inventory = CorpusInventory.model_validate_json(json.dumps(inventory))
    if inventory_sha(inventory) != snapshot or set(sources) != {
        item.relative for item in inventory.files
    }:
        raise ValueError("cleanup_snapshot_mismatch")
    groups = {}
    for item in inventory.files:
        groups.setdefault(item.message_id, []).append(sources[item.relative])
    return TrialManifest.model_validate_json(
        json.dumps(
            {
                "version": 1,
                "inventory_sha256": snapshot,
                "inventory": inventory.model_dump(mode="json"),
                "messages": [
                    {"message_id": key, "sources": value} for key, value in sorted(groups.items())
                ],
            }
        )
    )


def pin_snapshot(settings, destination):
    # No overwrites; root validation also rejects output inside a source checkout.
    private_root(destination.parent)
    store = load_intake(settings)
    grant = store.grant()
    with connect(store.dsn) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        c.execute("SET LOCAL statement_timeout='15s'")
        verify_intake_schema(c)
        verify_knowledge_schema(c)
        row = c.execute(
            "SELECT f.scope_sha256,f.snapshot_sha256,s.inventory,s.sources "
            "FROM pao_intake.folders f JOIN pao_intake.snapshots s "
            "ON s.grant_id=f.grant_id AND s.sha256=f.snapshot_sha256 WHERE f.grant_id=%s",
            (grant.grant_id,),
        ).fetchone()
        if not row or row[0] != grant.scope_sha256():
            raise ValueError("cleanup_snapshot_scope_mismatch")
        manifest = make_manifest(*row[1:])
        expected = sorted(message.message_id for message in manifest.messages)
        ready = c.execute(
            "SELECT ready,expected_count,expected_ids_sha256 FROM pao_knowledge.inventories "
            "WHERE inventory_sha256=%s",
            (row[1],),
        ).fetchone()
        ids = [
            value[0]
            for value in c.execute(
                "SELECT message_id FROM pao_knowledge.documents WHERE inventory_sha256=%s ORDER BY message_id",
                (row[1],),
            ).fetchall()
        ]
        # Match the knowledge readiness contract without a separate drifting DB snapshot.
        from pao.knowledge import _json

        digest = hashlib.sha256(_json(expected).encode()).hexdigest()
        if ready != (True, len(expected), digest) or ids != expected:
            raise ValueError("cleanup_snapshot_not_ready")
    raw = manifest.model_dump_json().encode()
    from pao.cleanup_trial import MANIFEST_LIMIT

    if len(raw) > MANIFEST_LIMIT:
        raise ValueError("cleanup_snapshot_manifest_limit")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(destination.parent)
    return {
        "status": "pinned",
        "messages": len(expected),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = pin_snapshot(args.settings, args.destination)
    except (OSError, ValueError, TypeError, KeyError, psycopg.Error):
        print(json.dumps({"status": "failed", "code": "cleanup_snapshot_failed"}))
        raise SystemExit(1) from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
