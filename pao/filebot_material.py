"""Bounded original-verified text for read-only Filebot jobs. No general filesystem API."""

import codecs
import hashlib
import json
import os
import re
import time
from datetime import datetime

from pao.agent_contracts import TriageDocument
from pao.email_metadata import text as metadata_text
from pao.email_metadata import timestamp
from pao.filebot_contracts import WorkflowError
from pao.filebot_sources import resolve_message

SECRET_ASSIGNMENT = re.compile(
    r"(?i)(?:password|api[_ -]?key|access[_ -]?token|client[_ -]?secret|authorization)\s*[:=]"
    r"|https?://[^\s/@]+:[^\s/@]+@|sk-[A-Za-z0-9_-]{20,}"
)


def body_document(intake, notice_id, message_id, *, collected_at: datetime):
    objects = resolve_message(intake, notice_id, message_id, collected_at=collected_at)
    bodies = [o for o in objects if o.filename == "body.txt"]
    if len(bodies) != 1:
        raise WorkflowError("filebot_body_unavailable")
    body = bodies[0]
    digest = hashlib.sha256()
    raw = bytearray()
    total = 0
    deadline = time.monotonic() + 15
    with os.fdopen(os.open(body.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as handle:
        while block := handle.read(1024 * 1024):
            if time.monotonic() >= deadline:
                raise WorkflowError("filebot_body_deadline")
            total += len(block)
            if total > body.reference.byte_size:
                raise WorkflowError("filebot_body_changed")
            digest.update(block)
            raw.extend(block[: max(0, 12001 - len(raw))])
    if total != body.reference.byte_size or digest.hexdigest() != body.reference.content_sha256:
        raise WorkflowError("filebot_body_changed")
    if not raw:
        raise WorkflowError("filebot_body_empty")
    truncated = len(raw) > 12000
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(
            bytes(raw[:12000]), final=not truncated
        )
    except UnicodeDecodeError:
        raise WorkflowError("filebot_body_encoding_invalid") from None
    if not text.strip():
        raise WorkflowError("filebot_body_empty")
    if SECRET_ASSIGNMENT.search(text):
        raise WorkflowError("filebot_source_requires_owner_review")
    markers = [o for o in objects if o.filename == "complete.json"]
    if len(markers) != 1:
        raise WorkflowError("filebot_marker_unavailable")
    marker = markers[0]
    encoded = marker.path.read_bytes()
    if (
        len(encoded) > 65536
        or hashlib.sha256(encoded).hexdigest() != marker.reference.content_sha256
    ):
        raise WorkflowError("filebot_marker_changed")
    metadata = json.loads(encoded.decode("utf-8-sig"))
    sender = metadata_text(metadata.get("sender"), 1024)
    subject = metadata_text(metadata.get("subject"), 2048)
    received, _ = timestamp(metadata.get("receivedUtc"))
    if SECRET_ASSIGNMENT.search((sender or "") + "\n" + (subject or "")):
        raise WorkflowError("filebot_source_requires_owner_review")
    document = TriageDocument(
        notice_id=notice_id,
        message_id=message_id,
        source_ref=body.reference.reference_id,
        source_sha256=body.reference.content_sha256,
        text=text,
        truncated=truncated,
        sender=sender,
        subject=subject,
        received_utc=received,
    )
    # Revalidate originals/current authorization after reading the selected bounded bytes.
    again = resolve_message(intake, notice_id, message_id, collected_at=collected_at)
    if tuple(o.reference for o in objects) != tuple(o.reference for o in again):
        raise WorkflowError("filebot_source_changed")
    source_date = datetime.fromisoformat(received) if received else None
    return document, tuple(
        o.reference.model_copy(update={"source_date": source_date}) for o in objects
    )


def verify_documents(intake, handoff):
    for document in handoff.documents:
        original, sources = body_document(
            intake,
            document.notice_id,
            document.message_id,
            collected_at=next(
                s.collected_at for s in handoff.sources if s.reference_id == document.source_ref
            ),
        )
        if original != document or any(s not in handoff.sources for s in sources):
            raise WorkflowError("filebot_material_changed")
