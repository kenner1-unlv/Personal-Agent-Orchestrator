"""Read-only projection of the EXISTING Filebot ledger. Never creates or rewrites it."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from pao.chat_config import SOURCE_ROOT
from pao.corpus import no_link
from pao.filebot_contracts import WorkflowError, fingerprint


def binding(path):
    return fingerprint({"schema": "filebot-bySha256-v1", "path": str(path)})


def project(path, digests, expected_binding):
    if len(digests) > 10000 or any(
        not isinstance(d, str) or not re.fullmatch(r"[a-f0-9]{64}", d) for d in digests
    ):
        raise WorkflowError("filebot_ledger_query_invalid")
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path or binding(path) != expected_binding:
        raise WorkflowError("filebot_ledger_binding_mismatch")
    # This is an enrolled READ-ONLY legacy input, not a newly created runtime directory.
    # It may be ignored state in the older operational Git workspace. Never accept PAO source
    # checkouts/builds, or relax private_root for any writable runtime/output path.
    if SOURCE_ROOT in path.parents or any(
        (parent / "PROJECT_SCOPE.md").is_file() and (parent / "pao").is_dir()
        for parent in path.parents
    ):
        raise WorkflowError("filebot_ledger_in_pao_source")
    parent_info = path.parent.stat()
    if not stat.S_ISDIR(parent_info.st_mode) or path.parent.is_symlink():
        raise WorkflowError("filebot_ledger_parent_invalid")
    info = no_link(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 16 * 1024**2 or info.st_nlink != 1:
        raise WorkflowError("filebot_ledger_invalid")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise WorkflowError("filebot_ledger_permissions_invalid")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as handle:
        current = os.fstat(handle.fileno())
        if current.st_ino != info.st_ino or current.st_dev != info.st_dev:
            raise WorkflowError("filebot_ledger_changed")
        raw = handle.read(16 * 1024**2 + 1)
        if len(raw) > 16 * 1024**2:
            raise WorkflowError("filebot_ledger_invalid")
        after = os.fstat(handle.fileno())
        if (current.st_size, current.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise WorkflowError("filebot_ledger_changed")
    data = json.loads(raw.decode("utf-8-sig"))
    by_sha = data.get("bySha256") if isinstance(data, dict) else None
    remote = data.get("observedRemoteAttachments") if isinstance(data, dict) else None
    if not isinstance(by_sha, dict) or not isinstance(remote, dict) or len(by_sha) > 100000:
        raise WorkflowError("filebot_ledger_schema_unsupported")
    result = {}
    for digest in set(digests):
        entry = by_sha.get(digest)
        if entry is not None and (not isinstance(entry, dict) or entry.get("sha256") != digest):
            raise WorkflowError("filebot_ledger_entry_invalid")
        observed = remote.get(entry.get("attachmentId")) if entry else None
        result[digest] = {
            "previous_upload_recorded": bool(
                entry and entry.get("cardId") and entry.get("attachmentId")
            ),
            "remote_observation_recorded": bool(
                observed
                and isinstance(observed, dict)
                and observed.get("id") == entry.get("attachmentId")
                and observed.get("isUpload") is True
                and observed.get("isMalicious") is False
            ),
            "current_remote_verified": False,
        }
    return {"snapshot_sha256": hashlib.sha256(raw).hexdigest(), "entries": result}
