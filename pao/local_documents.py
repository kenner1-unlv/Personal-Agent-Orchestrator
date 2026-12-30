"""Private, local-only attachment index. Only the operator runs a disposable parser."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, TypeAdapter

from pao.chat_config import private_text
from pao.cleanup_trial import TrialLimits, _read_source
from pao.email_extract import _capture, assert_current_snapshot
from pao.email_metadata import MetadataBudget, unique_pairs
from pao.export_gate import Digest, ExportContract
from pao.export_store import private_root
from pao.rag_process import _marker_links

FORMATS = {".pdf", ".xls", ".xlsx", ".doc", ".docx", ".csv", ".tsv", ".txt"}
IMAGES = {".png", ".jpg", ".jpeg"}
MAX_INDEX = 64 * 1024**2
MAX_FILE = 16 * 1024**2


class IndexPin(ExportContract):
    path: str
    sha256: Digest


class Section(ExportContract):
    location: str = Field(min_length=1, max_length=160)
    text: str = Field(max_length=524288)
    ocr: bool


class LocalIndex(ExportContract):
    version: int = Field(default=1, ge=1, le=1)
    scope_id: UUID
    image: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    records: dict[Digest, tuple[Section, ...]] = Field(max_length=10000)
    skipped: dict[Digest, Literal["empty", "unreadable"]] = Field(
        default_factory=dict, max_length=10000
    )


def read_index(pin, scope):
    path = Path(pin.path)
    private_root(path.parent)
    if path.is_symlink():
        raise ValueError("document_index_link")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))
        ):
            raise ValueError("document_index_permissions")
        raw = stream.read(MAX_INDEX + 1)
    if len(raw) > MAX_INDEX or hashlib.sha256(raw).hexdigest() != pin.sha256:
        raise ValueError("document_index_changed")
    index = LocalIndex.model_validate_json(raw)
    if index.scope_id != scope:
        raise ValueError("document_index_scope")
    return index


def extract(data, suffix, image):
    if suffix not in FORMATS | IMAGES or not re.fullmatch("sha256:[a-f0-9]{64}", image):
        raise ValueError("document_parser_invalid")
    # No source mount, host credentials, network, model, shell, or on-demand image pull.
    args = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--log-driver=none",
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=40",
        "--memory=768m",
        "--cpus=1",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777",
        "-i",
        image,
        suffix,
    ]
    result = subprocess.run(
        args, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=70, check=False
    )
    if result.returncode in (125, 126, 127):
        raise RuntimeError("parser_unavailable")
    if result.returncode or len(result.stdout) > 1024**2:
        raise ValueError("document_unreadable")
    return TypeAdapter(tuple[Section, ...]).validate_json(result.stdout)


def build(reader, image, *, previous=None, limit=50, parser=extract):
    if not 1 <= limit <= 2000:
        raise ValueError("document_batch_limit")
    scope = reader.scope_id
    index = LocalIndex(scope_id=scope, image=image, records={})
    if previous is not None and (previous.scope_id != scope or previous.image != image):
        raise ValueError("document_cache_binding")
    root = private_root(reader.archive_root)
    deadline = time.monotonic() + 3500
    budget = MetadataBudget(TrialLimits(deadline_seconds=3500), deadline)
    manifest, _ = _capture(reader._dsn, scope, max_records=50000, deadline=deadline)
    counts = Counter()
    pending = {}
    for msg in manifest.messages:
        if not any(x.filename.startswith("attachment-") for x in msg.sources):
            continue
        marker = next(x for x in msg.sources if x.filename == "complete.json")
        raw = _read_source(root, marker, budget, keep=True, maximum=65536)
        links, _ = _marker_links(
            manifest.inventory_sha256,
            msg,
            json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs),
        )
        sources = {s.filename: s for s in msg.sources}
        for item in links:
            link = item["link"]
            source = sources[link["source"]["filename"]]
            name = link["original_name"]
            suffix = Path(name).suffix.casefold()
            if suffix not in FORMATS | IMAGES:
                continue
            if suffix in IMAGES and (
                source.size < 8192
                or re.search(r"(?i)(?:^|[ _.-])(logo|signature|icon|spacer|banner)[0-9 _.-]", name)
            ):
                counts["decorative_or_small"] += 1
                continue
            pending.setdefault(source.sha256, (source, suffix))
    size = 0
    # Never carry a deleted/out-of-scope record forward. Original content is keyed by SHA.
    for digest, (source, suffix) in sorted(pending.items(), key=lambda pair: pair[1][1] in IMAGES):
        budget.check()
        if source.size > MAX_FILE:
            counts["oversize"] += 1
            continue
        if previous and digest in previous.skipped:
            # Repeated bounded passes must not stall on the same unreadable first batch.
            index.skipped[digest] = previous.skipped[digest]
            counts["previously_skipped"] += 1
            continue
        if previous and digest in previous.records:
            sections = previous.records[digest]
            counts["reused"] += 1
        else:
            if counts["attempted"] >= limit or deadline - time.monotonic() < 75:
                counts["pending"] += 1
                continue
            data = _read_source(root, source, budget, keep=True, maximum=MAX_FILE)
            counts["attempted"] += 1
            try:
                sections = parser(data, suffix, image)
            except (ValueError, subprocess.TimeoutExpired):
                counts["unreadable"] += 1
                index.skipped[digest] = "unreadable"
                continue
            if not any(part.text.strip() for part in sections):
                counts["empty"] += 1
                index.skipped[digest] = "empty"
                continue
        size += sum(len(part.model_dump_json().encode()) + 1 for part in sections) + 70
        if size > MAX_INDEX or len(index.records) >= 10000:
            raise ValueError("document_index_limit")
        if any(not part.text.strip() for part in sections):
            counts["partial"] += 1
        index.records[digest] = sections
    if len(index.skipped) > 10000:
        raise ValueError("document_skip_limit")
    assert_current_snapshot(reader._dsn, scope, manifest.inventory_sha256, deadline=deadline)
    counts["indexed"] = len(index.records)
    return index, dict(counts)


def main():
    from pao.chat_rag_config import RetrievalPolicy
    from pao.chat_retrieval import RagReader

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    try:
        config = private_text(args.policy)
        policy = RetrievalPolicy.model_validate_json(config)
        if not policy.enabled or not policy.document_lookup:
            raise ValueError("disabled")
        root = private_root(Path(policy.archive_root))
        parent = private_root(args.output.parent)
        if parent == root or root in parent.parents or args.output.exists():
            raise ValueError("output_invalid")
        reader = RagReader(private_text(Path(policy.database_url_file)), policy.scope_id, root)
        previous = (
            read_index(policy.document_index, policy.scope_id) if policy.document_index else None
        )
        index, counts = build(reader, args.image, previous=previous, limit=args.limit)
        raw = index.model_dump_json().encode()
        if len(raw) > MAX_INDEX or private_text(args.policy) != config:
            raise ValueError("binding_changed")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(args.output, flags, 0o600), "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        print(json.dumps({"counts": counts, "sha256": hashlib.sha256(raw).hexdigest()}))
    except Exception:  # noqa: BLE001 -- keep private paths and parser errors off the wire
        raise SystemExit("local_document_build_stopped") from None


if __name__ == "__main__":
    main()
