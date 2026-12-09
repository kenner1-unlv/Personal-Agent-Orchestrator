"""Allowlisted diagnostic events: never log arbitrary payloads or exception strings."""

import json
from pathlib import Path
from uuid import UUID


def diagnostic_event(task_id: UUID, code: str) -> str:
    if code not in {"task_started", "task_completed", "task_failed", "action_denied"}:
        code = "unclassified_error"
    return json.dumps({"task_id": str(task_id), "code": code})


def runtime_directory(candidate: Path, source_root: Path) -> Path:
    if not candidate.is_absolute():
        raise ValueError("Runtime storage must be absolute")
    resolved = candidate.resolve()
    root = source_root.resolve()
    if resolved == root or root in resolved.parents:
        raise ValueError("Runtime storage must be outside source tree")
    return resolved
