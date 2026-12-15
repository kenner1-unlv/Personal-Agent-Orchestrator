"""Deterministic changed-message extraction from already accepted immutable byte archives."""

import codecs
import hashlib
import json
import stat

from pao.corpus import no_link, safe_name
from pao.export_store import private_root
from pao.intake_models import IntakeError


def index_changed_message(knowledge, snapshot_sha, message_id, sources, archive):
    archive = private_root(archive)
    by_name = {item["filename"]: item for item in sources}
    if not {"message.msg", "body.txt", "complete.json"} <= set(by_name):
        raise IntakeError("intake_index_sources_incomplete")

    def artifact(name):
        item = by_name[name]
        path = archive / item["archive_id"] / "files" / item["object_path"]
        for parent in (path, *path.parents):
            no_link(parent)
            if parent == archive:
                break
        info = no_link(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size != item["size"]:
            raise IntakeError("intake_archive_changed")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while block := handle.read(1024 * 1024):
                digest.update(block)
        if digest.hexdigest() != item["sha256"]:
            raise IntakeError("intake_archive_changed")
        return path

    marker_path = artifact("complete.json")
    if marker_path.stat().st_size > 65536:
        raise IntakeError("intake_metadata_too_large")
    marker = json.loads(marker_path.read_text(encoding="utf-8-sig"))
    if (
        marker.get("id") != message_id
        or type(marker.get("schemaVersion")) is not int
        or marker["schemaVersion"] != 1
    ):
        raise IntakeError("intake_marker_mismatch")
    attachments = marker.get("attachments")
    if not isinstance(attachments, list) or len(attachments) > 1000:
        raise IntakeError("intake_marker_mismatch")
    seen = set()
    for attachment in attachments:
        name = safe_name(attachment["file"])
        if (
            name in seen
            or not name.startswith("attachment-")
            or name not in by_name
            or by_name[name]["sha256"] != attachment["sha256"]
        ):
            raise IntakeError("intake_marker_incomplete")
        seen.add(name)
    body_path = artifact("body.txt")
    with body_path.open("rb") as handle:
        raw = handle.read(8 * 1024 * 1024 + 1)
    truncated = len(raw) > 8 * 1024 * 1024
    raw = raw[: 8 * 1024 * 1024]
    failed = False
    try:
        body = codecs.getincrementaldecoder("utf-8-sig")().decode(raw, final=not truncated)
    except UnicodeDecodeError:
        body = ""
        failed = True
    metadata = {
        key: str(marker.get(key, ""))
        .replace("\x00", " ")
        .encode("utf-8", errors="replace")
        .decode("utf-8")[:1024]
        for key in ("subject", "sender", "to", "receivedUtc")
    }
    metadata.update(
        body_index_normalized="\x00" in body,
        metadata_truncated=any(
            len(str(marker.get(key, ""))) > 1024
            for key in ("subject", "sender", "to", "receivedUtc")
        ),
        body_read_truncated=truncated,
        # Preserve baseline corpus_cli fingerprint semantics, including BOM-only bodies.
        body_decode_failed=(not body and bool(raw)),
        attachment_extraction="not_attempted",
    )
    revision = hashlib.sha256(
        json.dumps(
            sorted((f["filename"], f["sha256"]) for f in sources),
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    result = knowledge.index_message(
        snapshot_sha, message_id, revision, metadata, body.replace("\x00", " "), sources
    )
    return {**result, "body_decode_failure": failed, "body_read_truncated": truncated}
