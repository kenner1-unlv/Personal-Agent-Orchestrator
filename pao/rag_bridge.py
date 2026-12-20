"""Trusted default-off finite post-intake processing boundary; never model/worker authority.

Raw acceptance remains independent of derived readiness. Only fixed aggregate metadata leaves
this boundary. Owner schema/bootstrap commands are deliberately absent from the SSH protocol.
"""

import argparse
import errno
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pao.chat_config import in_source_tree, private_text
from pao.export_store import private_root
from pao.intake_worker import worker_lock


class RagBoundaryError(ValueError):
    """Fixed codes only, never configuration, paths, body content or SQL details."""


class BootstrapReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    manifest_file: str
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    trial_root: str
    component_candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class RagPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal[1] = 1
    enabled: bool = False
    scope_id: UUID
    root: str
    max_messages: int = Field(default=64, ge=1, le=64)
    # Client SSH timeout is120s: reserve30s for setup/authorization/status and the reply.
    deadline_seconds: int = Field(default=90, ge=1, le=90)
    bootstrap: BootstrapReference | None = None


def load_policy(path):
    return RagPolicy.model_validate_json(private_text(Path(path)))


def _fingerprint(policy):
    return hashlib.sha256(policy.model_dump_json().encode()).hexdigest()


def _roots(store, policy, *, create=False):
    root = Path(policy.root)
    if not root.is_absolute() or root != root.resolve() or in_source_tree(root):
        raise RagBoundaryError("rag_private_root_invalid")
    protected = [Path(store.archive).resolve()]
    if policy.bootstrap:
        protected.append(Path(policy.bootstrap.trial_root).resolve())
    if any(root == item or root in item.parents or item in root.parents for item in protected):
        raise RagBoundaryError("rag_root_overlap")
    if create:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return private_root(root)


def authorizer(store, policy_path):
    initial = load_policy(policy_path)
    initial_grant = store.grant()
    expected = _fingerprint(initial)
    binding = initial_grant.scope_sha256()

    def check():
        policy = load_policy(policy_path)
        grant = store.grant()
        if (
            not policy.enabled
            or not grant.enabled
            or datetime.now(UTC) >= grant.expires_at
            or policy.scope_id != grant.grant_id
        ):
            raise RagBoundaryError("rag_not_authorized")
        if _fingerprint(policy) != expected or grant.scope_sha256() != binding:
            raise RagBoundaryError("rag_policy_changed")
        _roots(store, policy)
        return policy

    check()
    return initial, check


def _metadata(value):
    """Allow fixed scalar diagnostics only, even if a downstream implementation regresses."""
    if not isinstance(value, dict):
        return {}
    keys = {
        "state",
        "status",
        "code",
        "current",
        "ready",
        "fresh",
        "view_id",
        "source_snapshot_sha",
        "ready_snapshot_sha",
        "snapshot_sha256",
        "source_snapshot",
        "expected_messages",
        "indexed_messages",
        "pending_messages",
        "processed_messages",
        "failed_messages",
        "reused_members",
        "reused_messages",
        "components",
        "documents",
        "attachment_links",
        "records",
        "messages",
        "passages",
        "bound_messages",
        "source_snapshot_sha256",
        "stale_ready",
        "enabled",
        "raw_accepted",
        "attempted_messages",
        "registered_messages",
        "reused_records",
        "derived_records",
        "validated_files",
        "validated_bytes",
        "processed",
        "pending",
        "reused",
        "remaining",
    }
    states = {
        "ready",
        "building",
        "pending",
        "stale",
        "failed",
        "disabled",
        "current",
        "unindexed",
        "not_current",
        "processing",
        "complete",
        "partial",
    }
    result = {}
    for key in keys & value.keys():
        item = value[key]
        if (
            isinstance(item, bool)
            or type(item) is int
            and 0 <= item <= 10**12
            or isinstance(item, str)
            and (
                item in states
                or re.fullmatch(r"[a-f0-9]{64}", item)
                or re.fullmatch(r"rag_[a-z_]{1,64}", item)
            )
        ):
            result[key] = item
    return result


def run_action(store, policy_path, *, process=False, bootstrap_owner=False):
    if policy_path is None:
        return {"code": "rag_disabled", "enabled": False, "current": False}
    try:
        policy = load_policy(policy_path)
        if not policy.enabled:
            return {"code": "rag_disabled", "enabled": False, "current": False}
        policy, authorize = authorizer(store, policy_path)
        from pao.rag_views import ViewStore

        views = ViewStore(store.dsn)
        processed = {}
        if process:
            from pao.passage_store import PassageStore
            from pao.rag_process import process_latest

            if bootstrap_owner and policy.bootstrap is None:
                raise RagBoundaryError("rag_bootstrap_reference_required")
            reference = None
            if policy.bootstrap:
                reference = policy.bootstrap.model_dump()
                reference["manifest_file"] = Path(reference["manifest_file"])
                reference["trial_root"] = Path(reference["trial_root"])
            with worker_lock(_roots(store, policy)):
                authorize()
                processed = process_latest(
                    store,
                    views,
                    PassageStore(store.dsn),
                    Path(policy.root),
                    max_messages=10000 if bootstrap_owner else policy.max_messages,
                    deadline_seconds=1800 if bootstrap_owner else policy.deadline_seconds,
                    bootstrap=reference,
                    authorize=authorize,
                    max_input_bytes=8 * 1024**3 if bootstrap_owner else 128 * 1024**2,
                )
        authorize()
        snapshot = store.checkpoint()["snapshot_sha256"]
        status = views.stats(policy.scope_id, expected_snapshot_sha=snapshot)
        current = status.get("state") == "current"
        failed = isinstance(processed, dict) and bool(processed.get("failed_messages"))
        return {
            "code": "rag_current"
            if current
            else "rag_processing_failed"
            if failed
            else "rag_pending",
            "enabled": True,
            "current": current,
            "view": _metadata(status),
            "processing": _metadata(processed),
        }
    except RagBoundaryError as error:
        return {"code": str(error), "enabled": False, "current": False}
    except OSError as error:
        if error.errno in {errno.EAGAIN, errno.EACCES}:
            return {"code": "rag_busy", "current": False}
        return {"code": "rag_processing_failed", "current": False}
    except Exception:  # noqa: BLE001 -- never expose private parser/config/cache/SQL details
        return {"code": "rag_processing_failed", "current": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intake-settings", required=True, type=Path)
    parser.add_argument("--processing-settings", required=True, type=Path)
    parser.add_argument("command", choices=("init", "bootstrap", "step", "status"))
    args = parser.parse_args()
    try:
        from pao.intake_wire import load_intake

        store = load_intake(args.intake_settings)
        if args.command == "init":
            from pao.rag_views import ViewStore

            policy = load_policy(args.processing_settings)
            if policy.scope_id != store.grant().grant_id:
                raise RagBoundaryError("rag_scope_mismatch")
            _roots(store, policy, create=True)
            ViewStore(store.dsn).initialize()
            result = {"code": "rag_schema_ready", "current": False}
        else:
            result = run_action(
                store,
                args.processing_settings,
                process=args.command in {"bootstrap", "step"},
                bootstrap_owner=args.command == "bootstrap",
            )
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("current") or result["code"] == "rag_schema_ready" else 2
    except Exception:  # noqa: BLE001 -- owner settings and credentials never enter output
        print('{"code":"rag_command_failed","current":false}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
