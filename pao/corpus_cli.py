"""Owner-only corpus inventory, accepted-batch verification and local indexing.

Never invoke with live --query output in a coding-agent session: results are private data.
The stats/inventory/index commands print counts and fixed codes only, never contents or paths.
"""

import argparse
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from pao.corpus import CorpusInventory, build_inventory, no_link, provenance
from pao.export_gate import CorpusRequest, ExportGateError, ExportManifest, parse_export_request
from pao.export_store import private_root, sync_directory
from pao.export_wire import load_server


def inventory_to_file(source, destination):
    private_root(destination.parent)
    inventory = build_inventory(source)
    raw = inventory.model_dump_json().encode()
    if len(raw) > 64 * 1024 * 1024:
        raise ExportGateError("corpus_inventory_too_large")
    with destination.open("xb") as handle:
        os.chmod(destination, 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(destination.parent)
    return {
        "code": "corpus_inventory_ready",
        "inventory_sha256": hashlib.sha256(raw).hexdigest(),
        "messages": len({f.message_id for f in inventory.files}),
        "files": len(inventory.files),
        "bytes": sum(f.size for f in inventory.files),
        "batches": len(inventory.groups()),
        "oversized_files": sum(f.size > 32 * 1024 * 1024 for f in inventory.files),
        "incomplete_messages": inventory.incomplete_messages,
    }


def verified_sources(store, policy):
    """Read only committed receipts; never accept worker success/partial archives as coverage."""
    inventory = store.inventory
    if not isinstance(inventory, CorpusInventory) or not policy.corpus_inventory_sha256:
        raise ExportGateError("corpus_inventory_required")
    groups = inventory.groups()
    with store.connection() as c:
        rows = c.execute(
            "SELECT request,state,receipt FROM pao_export.jobs "
            "WHERE request->>'inventory_sha256'=%s",
            (policy.corpus_inventory_sha256,),
        ).fetchall()
    accepted = {}
    for body, state, receipt in rows:
        request = parse_export_request(json.dumps(body))
        if not isinstance(request, CorpusRequest):
            raise ExportGateError("corpus_request_mismatch")
        if state == "cancelled":
            continue
        if state != "accepted" or not receipt:
            raise ExportGateError("corpus_ingestion_incomplete")
        if request.inventory_sha256 != policy.corpus_inventory_sha256:
            raise ExportGateError("corpus_request_mismatch")
        if request.batch_index in accepted:
            raise ExportGateError("corpus_duplicate_batch")
        accepted[request.batch_index] = (request, receipt)
    if set(accepted) != set(range(len(groups))):
        raise ExportGateError("corpus_ingestion_incomplete")
    archive = private_root(store.archive)
    sources = defaultdict(list)
    for index, group in enumerate(groups):
        request, receipt = accepted[index]
        if receipt["archive_id"] != str(request.batch_id):
            raise ExportGateError("corpus_archive_mismatch")
        root = archive / str(request.batch_id)
        no_link(root)
        manifest_path = root / "manifest.json"
        no_link(manifest_path)
        if manifest_path.stat().st_size > 2 * 1024 * 1024:
            raise ExportGateError("corpus_manifest_too_large")
        raw = manifest_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["manifest_sha256"]:
            raise ExportGateError("corpus_archive_mismatch")
        manifest = ExportManifest.model_validate_json(raw)
        if manifest.request != request or not manifest.export_complete:
            raise ExportGateError("corpus_archive_mismatch")
        declared = {f.path: f for f in manifest.files}
        expected_names = {f"objects/{i:04d}" for i in range(len(group))} | {"provenance.json"}
        if set(declared) != expected_names:
            raise ExportGateError("corpus_archive_mismatch")
        for name, item in declared.items():
            path = root / "files" / name
            for parent in (path, *path.parents):
                no_link(parent)
                if parent == archive:
                    break
            if path.stat().st_size != item.size:
                raise ExportGateError("corpus_archive_mismatch")
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while block := handle.read(1024 * 1024):
                    digest.update(block)
            if digest.hexdigest() != item.sha256:
                raise ExportGateError("corpus_archive_mismatch")
        prov = root / "files" / "provenance.json"
        if prov.read_bytes() != provenance(request, group):
            raise ExportGateError("corpus_archive_mismatch")
        for i, item in enumerate(group):
            object_path = f"objects/{i:04d}"
            if (declared[object_path].sha256, declared[object_path].size) != (
                item.sha256,
                item.size,
            ):
                raise ExportGateError("corpus_archive_mismatch")
            sources[item.message_id].append(
                {
                    "filename": item.name,
                    "sha256": item.sha256,
                    "size": item.size,
                    "archive_id": str(request.batch_id),
                    "object_path": object_path,
                }
            )
    return dict(sources)


def index_corpus(store, policy):
    from pao.knowledge import KnowledgeStore

    sources = verified_sources(store, policy)  # all coverage verified before indexing any document
    knowledge = KnowledgeStore(store.dsn)
    knowledge.initialize()
    body_read_truncated = decode_failures = 0
    for message_id, files in sorted(sources.items()):
        by_name = {item["filename"]: item for item in files}

        def artifact(name, by_name=by_name):
            item = by_name[name]
            return store.archive / item["archive_id"] / "files" / item["object_path"]

        marker = json.loads(artifact("complete.json").read_text(encoding="utf-8-sig"))
        if marker.get("id") != message_id:
            raise ExportGateError("corpus_invalid_marker")
        with artifact("body.txt").open("rb") as handle:
            body_raw = handle.read(8 * 1024 * 1024 + 1)
        truncated = len(body_raw) > 8 * 1024 * 1024
        body_raw = body_raw[: 8 * 1024 * 1024]
        try:
            if truncated:
                import codecs

                body = codecs.getincrementaldecoder("utf-8-sig")().decode(body_raw, final=False)
            else:
                body = body_raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            body = ""
            decode_failures += 1
        metadata = {
            key: str(marker.get(key, ""))
            .replace("\x00", " ")
            .encode("utf-8", errors="replace")
            .decode("utf-8")[:1024]
            for key in ("subject", "sender", "to", "receivedUtc")
        }
        metadata.update(
            body_index_normalized=("\x00" in body),
            metadata_truncated=any(
                len(str(marker.get(key, ""))) > 1024
                for key in ("subject", "sender", "to", "receivedUtc")
            ),
            body_read_truncated=truncated,
            body_decode_failed=(not body and bool(body_raw)),
            attachment_extraction="not_attempted",
        )
        revision = hashlib.sha256(
            json.dumps(
                sorted((item["filename"], item["sha256"]) for item in files),
                ensure_ascii=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        body = body.replace("\x00", " ")  # derived index only; original body bytes stay archived
        knowledge.index_message(
            policy.corpus_inventory_sha256, message_id, revision, metadata, body, files
        )
        body_read_truncated += truncated
    knowledge.complete_inventory(policy.corpus_inventory_sha256, sorted(sources))
    return {
        "code": "corpus_indexed",
        "messages": len(sources),
        "body_read_truncated": body_read_truncated,
        "body_decode_failures": decode_failures,
        "attachment_extraction": "not_attempted",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inv = sub.add_parser("inventory")
    inv.add_argument("--source", type=Path, required=True)
    inv.add_argument("--out", type=Path, required=True)
    for command in ("verify", "index", "stats"):
        p = sub.add_parser(command)
        p.add_argument("--settings", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "inventory":
            result = inventory_to_file(args.source, args.out)
        else:
            store, policy = load_server(args.settings)
            if args.command == "verify":
                result = {
                    "code": "corpus_archive_verified",
                    "messages": len(verified_sources(store, policy)),
                }
            elif args.command == "index":
                result = index_corpus(store, policy)
            else:
                from pao.knowledge import KnowledgeStore

                result = KnowledgeStore(store.dsn).stats(policy.corpus_inventory_sha256)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- no private paths, SQL rows, content or exception values
        print('{"code":"corpus_operation_failed"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
