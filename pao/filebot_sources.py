"""Read-only final-ready incremental source verification; never a model filesystem tool."""

import hashlib
import json
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from pao.corpus import CorpusInventory, no_link
from pao.export_gate import ExportManifest
from pao.export_store import private_root
from pao.filebot_contracts import ArchivedSource, WorkflowError, fingerprint
from pao.intake_models import IntakeError, inventory_sha
from pao.knowledge import Source


@dataclass(frozen=True)
class VerifiedObject:
    reference: ArchivedSource
    path: Path  # Private application-only value, never serialized into a model packet.
    filename: str = ""  # Trusted application-only role selection, not a model-selected path.


def resolve_message(store, notice_id, message_id, *, collected_at):
    try:
        return _resolve_message(store, notice_id, message_id, collected_at=collected_at)
    except (WorkflowError, IntakeError):
        raise
    except Exception:  # noqa: BLE001 -- never leak source paths, metadata or raw parser errors
        raise WorkflowError("filebot_source_unavailable") from None


def _resolve_message(store, notice_id, message_id, *, collected_at):
    """Only current, ready, independently receipted incremental objects are supported.

    Baseline imports without incremental batch receipts fail closed. This function does not
    disclose bytes, install a provider tool, grant permissions or claim mailbox freshness.
    """
    deadline = time.monotonic() + 15
    archive = private_root(store.archive)

    def checked(path, *, size, sha=None):
        for parent in (path, *path.parents):
            no_link(parent)
            if parent == archive:
                break
        info = no_link(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise WorkflowError("filebot_original_changed")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while block := handle.read(1024 * 1024):
                if time.monotonic() >= deadline:
                    raise WorkflowError("filebot_source_deadline")
                digest.update(block)
        if sha is not None and digest.hexdigest() != sha:
            raise WorkflowError("filebot_original_changed")

    with store.connection() as c:
        grant = store.grant()
        row = store._notice(c, notice_id, grant)
        if row is None or row[2] != "ready" or not row[4]:
            raise WorkflowError("filebot_intake_not_ready")
        notice, _, _, _, receipt = row
        grant, now = store._authorize(c, notice)
        if collected_at.utcoffset() is None or collected_at > now:
            raise WorkflowError("filebot_collection_time_invalid")
        current, inventory, catalog = store._folder(c, grant)
        if (
            receipt.get("code") != "intake_ready"
            or receipt.get("notice_id") != notice_id
            or receipt.get("checkpoint_advanced") is not True
            or receipt.get("snapshot_sha256") != current
            or inventory_sha(inventory) != current
        ):
            raise WorkflowError("filebot_intake_receipt_mismatch")
        # Validate persisted inventory again rather than trusting caller paths or catalog text.
        inventory = CorpusInventory.model_validate_json(inventory.model_dump_json())
        selected = [item for item in inventory.files if item.message_id == message_id]
        if not 3 <= len(selected) <= 1024 or sum(item.size for item in selected) > 64 * 1024**2:
            raise WorkflowError("filebot_message_quota_or_membership")
        verified = []
        names = {}
        for item in selected:
            pointer = Source.model_validate_json(json.dumps(catalog.get(item.relative)))
            if (pointer.filename, pointer.sha256, pointer.size) != (
                item.name,
                item.sha256,
                item.size,
            ):
                raise WorkflowError("filebot_catalog_mismatch")
            # Require an actual committed batch receipt, not an artifact/prefix assertion.
            batches = c.execute(
                "SELECT b.manifest,b.receipt,n.body,n.scope_sha256,n.delta,n.deadline FROM pao_intake.batches b "
                "JOIN pao_intake.notices n ON n.id=b.notice_id WHERE n.grant_id=%s "
                "AND n.state='ready' AND n.receipt->>'code'='intake_ready' "
                "AND b.receipt->>'archive_id'=%s LIMIT 2",
                (grant.grant_id, str(pointer.archive_id)),
            ).fetchall()
            if len(batches) != 1:
                raise WorkflowError("filebot_incremental_receipt_required")
            body, batch_receipt, origin_body, scope, delta_body, expires = batches[0]
            from pao.intake_models import FolderNotice

            origin = FolderNotice.model_validate_json(json.dumps(origin_body))
            delta = CorpusInventory.model_validate_json(json.dumps(delta_body))
            index = batch_receipt.get("batch_index")
            groups = delta.groups()
            if type(index) is not int or not 0 <= index < len(groups):
                raise WorkflowError("filebot_batch_membership")
            from pao.intake_store import batch_request

            expected = batch_request(grant, origin, index, expires)
            members = {f"objects/{i:04d}": value for i, value in enumerate(groups[index])}
            original = members.get(pointer.object_path)
            if original is None or (original.relative, original.size, original.sha256) != (
                item.relative,
                item.size,
                item.sha256,
            ):
                raise WorkflowError("filebot_batch_membership")
            if scope != grant.scope_sha256():
                raise WorkflowError("filebot_source_scope_changed")
            store._authorize(c, origin)
            root = archive / str(pointer.archive_id)
            manifest_path = root / "manifest.json"
            no_link(root)
            info = no_link(manifest_path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 2 * 1024**2:
                raise WorkflowError("filebot_manifest_invalid")
            checked(manifest_path, size=info.st_size, sha=batch_receipt.get("manifest_sha256"))
            manifest = ExportManifest.model_validate_json(manifest_path.read_bytes())
            if (
                manifest.model_dump(mode="json") != body
                or manifest.request != expected
                or not manifest.export_complete
                or str(manifest.request.batch_id) != str(pointer.archive_id)
                or batch_receipt.get("notice_id") != origin.notice_id()
                or str(manifest.request.job_id) != batch_receipt.get("job_id")
            ):
                raise WorkflowError("filebot_manifest_receipt_mismatch")
            declared = [f for f in manifest.files if f.path == pointer.object_path]
            if len(declared) != 1 or (declared[0].size, declared[0].sha256) != (
                item.size,
                item.sha256,
            ):
                raise WorkflowError("filebot_manifest_object_mismatch")
            path = root / "files" / pointer.object_path
            checked(path, size=item.size, sha=item.sha256)
            object_ref = fingerprint(
                {
                    "grant": str(grant.grant_id),
                    "relative": item.relative,
                    "pointer": pointer.model_dump(mode="json"),
                    "notice": notice_id,
                }
            )
            verified.append(
                VerifiedObject(
                    ArchivedSource(
                        reference_id=object_ref,
                        object_ref=object_ref,
                        source_id="outlook",
                        archive_id=pointer.archive_id,
                        intake_receipt_sha256=fingerprint(receipt),
                        manifest_sha256=batch_receipt["manifest_sha256"],
                        content_sha256=item.sha256,
                        collected_at=collected_at,
                        byte_size=item.size,
                        receipt_verified=True,
                    ),
                    path,
                    item.name,
                )
            )
            names[item.name] = (item, path)
        if not {"complete.json", "body.txt", "message.msg"} <= names.keys():
            raise WorkflowError("filebot_message_incomplete")
        marker_item, marker_path = names["complete.json"]
        if marker_item.size > 65536:
            raise WorkflowError("filebot_marker_quota")
        marker = json.loads(marker_path.read_text(encoding="utf-8-sig"))
        if (
            marker.get("id") != message_id
            or type(marker.get("schemaVersion")) is not int
            or marker["schemaVersion"] != 1
        ):
            raise WorkflowError("filebot_marker_mismatch")
        attachments = marker.get("attachments")
        if not isinstance(attachments, list) or len(attachments) > 1000:
            raise WorkflowError("filebot_marker_mismatch")
        seen = set()
        for attachment in attachments:
            name = attachment.get("file")
            if (
                not isinstance(name, str)
                or name in seen
                or not name.startswith("attachment-")
                or name not in names
                or attachment.get("sha256") != names[name][0].sha256
            ):
                raise WorkflowError("filebot_attachment_membership")
            seen.add(name)
        if seen != {name for name in names if name.startswith("attachment-")}:
            raise WorkflowError("filebot_attachment_membership")
        store._authorize(c, notice)  # Reject revocation during I/O before returning proof.
        if time.monotonic() >= deadline:
            raise WorkflowError("filebot_source_deadline")
        return tuple(verified)
