"""Private, hash-pinned completed-export inventory. Files are NEVER split for transport."""

import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from pao.export_gate import (
    MAX_BATCH_BYTES,
    CorpusRequest,
    Digest,
    ExportContract,
    ExportGateError,
    ExportManifest,
)

NORMAL_BYTES = 32 * 1024 * 1024
PLAN_LIMIT = 64 * 1024 * 1024


def safe_name(name):
    if (
        not isinstance(name, str)
        or not 1 <= len(name) <= 240
        or name in {".", ".."}
        or any(c in name for c in "/\\:\x00")
        or any(ord(c) < 32 for c in name)
    ):
        raise ValueError("corpus_unsafe_name")
    return name


class CorpusFile(ExportContract):
    message_id: Digest
    name: str
    size: Annotated[int, Field(ge=0, le=MAX_BATCH_BYTES - 65536)]
    sha256: Digest
    mtime_ns: Annotated[int, Field(ge=0)]

    @field_validator("name")
    @classmethod
    def flat_name(cls, value):
        return safe_name(value)

    @property
    def relative(self):
        return self.message_id + "/" + self.name


class CorpusInventory(ExportContract):
    version: Literal[1] = 1
    source_root: str
    incomplete_messages: Annotated[int, Field(ge=0)]
    files: Annotated[tuple[CorpusFile, ...], Field(max_length=100000)]

    @model_validator(mode="after")
    def unique(self):
        keys = [item.relative.casefold() for item in self.files]
        if len(set(keys)) != len(keys):
            raise ValueError("corpus_duplicate_path")
        return self

    def groups(self):
        """Small intact files first, oversized intact files last in singleton batches."""
        ordinary = sorted(
            (f for f in self.files if f.size <= NORMAL_BYTES), key=lambda f: f.relative
        )
        oversized = sorted(
            (f for f in self.files if f.size > NORMAL_BYTES), key=lambda f: f.relative
        )
        batches, current, size = [], [], 0
        for item in ordinary:
            if current and (size + item.size > NORMAL_BYTES - 1024 * 1024 or len(current) >= 399):
                batches.append(tuple(current))
                current, size = [], 0
            current.append(item)
            size += item.size
        if current:
            batches.append(tuple(current))
        batches.extend((item,) for item in oversized)
        if len(batches) > 20000:
            raise ExportGateError("corpus_too_many_batches")
        return tuple(batches)


def no_link(path):
    info = path.lstat()
    if (
        path.is_symlink()
        or getattr(info, "st_file_attributes", 0) & 0x400
        or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
    ):
        raise ExportGateError("corpus_link_rejected")
    return info


def checked_file(root, item, *, materialize=False, progress=None):
    if progress is not None:
        progress()
    no_link(root / item.message_id)
    path = root / item.relative
    before = no_link(path)
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_size != item.size
        or before.st_mtime_ns != item.mtime_ns
    ):
        raise ExportGateError("corpus_source_changed")
    digest = hashlib.sha256()
    content = bytearray() if materialize else None
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_ino, opened.st_dev) != (before.st_ino, before.st_dev):
            raise ExportGateError("corpus_source_changed")
        remaining = item.size
        while remaining:
            if progress is not None:
                progress()
            block = handle.read(min(1024 * 1024, remaining))
            if not block:
                raise ExportGateError("corpus_source_changed")
            digest.update(block)
            remaining -= len(block)
            if content is not None:
                content.extend(block)
        if handle.read(1):
            raise ExportGateError("corpus_source_changed")
    after = no_link(path)
    if (after.st_ino, after.st_size, after.st_mtime_ns) != (
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    ):
        raise ExportGateError("corpus_source_changed")
    if digest.hexdigest() != item.sha256:
        raise ExportGateError("corpus_hash_mismatch")
    return bytes(content) if content is not None else None


def build_inventory(source: Path, *, deadline_seconds=None, progress=None):
    from pao.export_store import private_root

    source = private_root(source)
    started = time.monotonic()

    def check_deadline():
        if progress is not None:
            progress()
        if deadline_seconds is not None and time.monotonic() - started >= deadline_seconds:
            raise ExportGateError("corpus_scan_timeout")

    entries, incomplete, directories = [], 0, 0
    candidates = []
    for index, directory in enumerate(source.iterdir()):
        check_deadline()
        if index >= 50000:
            raise ExportGateError("corpus_scope_too_large")
        if re.fullmatch(r"[a-f0-9]{64}", directory.name):
            candidates.append(directory)
    for directory in sorted(candidates):
        check_deadline()
        if not re.fullmatch(r"[a-f0-9]{64}", directory.name):
            continue
        directories += 1
        if directories > 50000:
            raise ExportGateError("corpus_scope_too_large")
        if not stat.S_ISDIR(no_link(directory).st_mode):
            raise ExportGateError("corpus_regular_directory_required")
        marker = directory / "complete.json"
        if not marker.exists():
            incomplete += 1
            continue
        info = no_link(marker)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ExportGateError("corpus_metadata_too_large")
        with marker.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if (opened.st_ino, opened.st_dev) != (info.st_ino, info.st_dev):
                raise ExportGateError("corpus_source_changed")
            marker_bytes = handle.read(65537)
        if len(marker_bytes) > 65536:
            raise ExportGateError("corpus_metadata_too_large")
        record = json.loads(marker_bytes.decode("utf-8-sig"))
        if (
            type(record.get("schemaVersion")) is not int
            or record["schemaVersion"] != 1
            or record.get("id") != directory.name
        ):
            raise ExportGateError("corpus_invalid_marker")
        attachments = record.get("attachments")
        if not isinstance(attachments, list) or len(attachments) > 1000:
            raise ExportGateError("corpus_invalid_marker")
        names = {"message.msg": None, "body.txt": None, "complete.json": None}
        for attachment in attachments:
            name = safe_name(attachment["file"])
            sha = attachment["sha256"]
            if (
                name in names
                or not name.startswith("attachment-")
                or not re.fullmatch(r"[a-f0-9]{64}", sha)
            ):
                raise ExportGateError("corpus_invalid_marker")
            names[name] = sha
        for name, expected in names.items():
            check_deadline()
            path = directory / name
            before = no_link(path)
            if not stat.S_ISREG(before.st_mode):
                raise ExportGateError("corpus_regular_file_required")
            if before.st_size > MAX_BATCH_BYTES - 65536:
                raise ExportGateError("corpus_file_exceeds_intact_limit")
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                opened = os.fstat(handle.fileno())
                if (opened.st_ino, opened.st_dev) != (before.st_ino, before.st_dev):
                    raise ExportGateError("corpus_source_changed")
                remaining = before.st_size
                while remaining:
                    check_deadline()
                    block = handle.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ExportGateError("corpus_source_changed")
                    digest.update(block)
                    remaining -= len(block)
                if handle.read(1):
                    raise ExportGateError("corpus_source_changed")
            entry = CorpusFile(
                message_id=directory.name,
                name=name,
                size=before.st_size,
                sha256=digest.hexdigest(),
                mtime_ns=before.st_mtime_ns,
            )
            if expected is not None and entry.sha256 != expected:
                raise ExportGateError("corpus_hash_mismatch")
            if name == "complete.json" and entry.sha256 != hashlib.sha256(marker_bytes).hexdigest():
                raise ExportGateError("corpus_source_changed")
            after = no_link(path)
            if (after.st_size, after.st_mtime_ns, after.st_ino) != (
                before.st_size,
                before.st_mtime_ns,
                before.st_ino,
            ):
                raise ExportGateError("corpus_source_changed")
            if len(entries) >= 100000:
                raise ExportGateError("corpus_scope_too_large")
            entries.append(entry)
        after_marker = no_link(marker)
        if (after_marker.st_ino, after_marker.st_size, after_marker.st_mtime_ns) != (
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
        ):
            raise ExportGateError("corpus_source_changed")
    return CorpusInventory(
        source_root=str(source),
        incomplete_messages=incomplete,
        files=tuple(sorted(entries, key=lambda f: f.relative)),
    )


def load_inventory(path: Path, expected_sha: str):
    from pao.export_store import private_root

    private_root(path.parent)
    info = no_link(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > PLAN_LIMIT:
        raise ExportGateError("corpus_inventory_too_large")
    with path.open("rb") as handle:
        raw = handle.read(PLAN_LIMIT + 1)
    if len(raw) > PLAN_LIMIT:
        raise ExportGateError("corpus_inventory_too_large")
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ExportGateError("corpus_inventory_mismatch")
    return CorpusInventory.model_validate_json(raw)


def batch_payloads(inventory, request, source_root):
    from pao.export_store import private_root

    root = private_root(Path(source_root))
    if str(root) != inventory.source_root:
        raise ExportGateError("corpus_root_mismatch")
    groups = inventory.groups()
    if not 0 <= request.batch_index < len(groups):
        raise ExportGateError("corpus_batch_invalid")
    group = groups[request.batch_index]
    payloads = {
        f"objects/{i:04d}": checked_file(root, item, materialize=True)
        for i, item in enumerate(group)
    }
    payloads["provenance.json"] = provenance(request, group)
    if sum(map(len, payloads.values())) > MAX_BATCH_BYTES:
        raise ExportGateError("corpus_batch_too_large")
    return payloads


def provenance(request, group):
    return json.dumps(
        {
            "format": "corpus_v1",
            "inventory_sha256": request.inventory_sha256,
            "batch_index": request.batch_index,
            "files": {f"objects/{i:04d}": item.model_dump() for i, item in enumerate(group)},
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def validate_corpus_batch(manifest: ExportManifest, payloads, inventory):
    if not isinstance(manifest.request, CorpusRequest):
        if inventory is not None:
            raise ExportGateError("corpus_request_required")
        return
    if inventory is None:
        raise ExportGateError("corpus_inventory_required")
    groups = inventory.groups()
    index = manifest.request.batch_index
    if not 0 <= index < len(groups):
        raise ExportGateError("corpus_batch_invalid")
    group = groups[index]
    expected_names = {f"objects/{i:04d}" for i in range(len(group))} | {"provenance.json"}
    if set(payloads) != expected_names or payloads["provenance.json"] != provenance(
        manifest.request, group
    ):
        raise ExportGateError("corpus_provenance_mismatch")
    for i, item in enumerate(group):
        data = payloads[f"objects/{i:04d}"]
        if len(data) != item.size or hashlib.sha256(data).hexdigest() != item.sha256:
            raise ExportGateError("corpus_inventory_content_mismatch")
