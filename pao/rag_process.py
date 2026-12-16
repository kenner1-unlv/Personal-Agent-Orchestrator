"""Finite deterministic post-intake cleanup and metadata-overlay RAG updates. No inference.

Only new/changed accepted sources are rehashed/derived. Unchanged canonical records and ready
passage components are referenced, not copied. Bootstrap paths are trusted owner configuration.
"""

import hashlib
import json
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pao.attachment_evidence import SourceLink
from pao.cleanup_snapshot import make_manifest
from pao.cleanup_trial import (
    MESSAGE_OUTPUT_LIMIT,
    TrialLimits,
    _Budget,
    _read_source,
    load_manifest,
    validate_canonical,
)
from pao.corpus import no_link
from pao.evidence_cleanup import MAX_BODY_BYTES, CanonicalEmail, derive_email
from pao.export_store import private_root, sync_directory
from pao.intake_store import verify_intake_schema
from pao.rag_views import source_fingerprint
from pao.schema import connect

VERSION = "rag-process-v1"
COMPONENT_PARENTS = 256


class RagProcessError(ValueError):
    """Fixed code only; never source paths, names, body, credentials or raw parser errors."""


@dataclass(frozen=True)
class AcceptedSnapshot:
    scope_id: object
    scope_sha256: str
    manifest: object

    @property
    def checkpoint(self):
        return self.manifest.inventory_sha256


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise RagProcessError("rag_identity_invalid")
    return value


def capture_snapshot(store):
    """Read exact accepted inventory/catalog together; legacy index readiness is not intake."""
    grant = store.grant()
    with connect(store.dsn) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        c.execute("SET LOCAL statement_timeout='15s'")
        verify_intake_schema(c)
        row = c.execute(
            "SELECT f.scope_sha256,f.snapshot_sha256,s.inventory,s.sources "
            "FROM pao_intake.folders f JOIN pao_intake.snapshots s "
            "ON s.grant_id=f.grant_id AND s.sha256=f.snapshot_sha256 WHERE f.grant_id=%s",
            (grant.grant_id,),
        ).fetchone()
        if not row or row[0] != grant.scope_sha256():
            raise RagProcessError("rag_scope_changed")
        manifest = make_manifest(*row[1:])
    return AcceptedSnapshot(grant.grant_id, row[0], manifest)


def assert_current(store, snapshot):
    grant = store.grant()
    if grant.grant_id != snapshot.scope_id or grant.scope_sha256() != snapshot.scope_sha256:
        raise RagProcessError("rag_scope_changed")
    with connect(store.dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        c.execute("SET LOCAL statement_timeout='10s'")
        row = c.execute(
            "SELECT scope_sha256,snapshot_sha256 FROM pao_intake.folders WHERE grant_id=%s",
            (snapshot.scope_id,),
        ).fetchone()
    if row != (snapshot.scope_sha256, snapshot.checkpoint):
        raise RagProcessError("rag_checkpoint_moved")


def _read_record_file(path, budget):
    budget.check()
    before = no_link(path)
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_size > MESSAGE_OUTPUT_LIMIT
        or os.name != "nt"
        and (before.st_uid != os.getuid() or before.st_mode & 0o077)
    ):
        raise RagProcessError("rag_record_invalid")
    if budget.input_bytes + before.st_size > budget.limits.max_input_bytes:
        raise RagProcessError("rag_input_limit")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    raw = bytearray()
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_ino, opened.st_dev) != (before.st_ino, before.st_dev):
            raise RagProcessError("rag_record_changed")
        while block := handle.read(1024 * 1024):
            budget.check()
            raw.extend(block)
            budget.input_bytes += len(block)
            if len(raw) > MESSAGE_OUTPUT_LIMIT:
                raise RagProcessError("rag_record_limit")
    after = no_link(path)
    if (after.st_ino, after.st_size, after.st_mtime_ns) != (
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    ):
        raise RagProcessError("rag_record_changed")
    return bytes(raw)


def read_record(root, message_id, record_sha, *, bootstrap=None):
    """Resolve only the new content cache or trusted legacy location; no database paths."""
    _digest(message_id), _digest(record_sha)
    root = private_root(root)
    budget = _Budget(TrialLimits(max_messages=1, deadline_seconds=120))
    candidates = [root / "records" / (record_sha + ".json")]
    if bootstrap is not None:
        trial = private_root(Path(bootstrap["trial_root"]))
        messages = private_root(trial / "messages")
        candidates.append(messages / (message_id + ".json"))
    for path in candidates:
        if not path.exists() and not path.is_symlink():
            continue
        private_root(path.parent)
        raw = _read_record_file(path, budget)
        if hashlib.sha256(raw).hexdigest() == record_sha:
            value = json.loads(raw)
            if not isinstance(value, dict) or value.get("message_id") != message_id:
                raise RagProcessError("rag_record_identity_mismatch")
            return value
    raise RagProcessError("rag_record_missing")


def _publish(root, value, budget):
    raw = _json(value)
    if (
        len(raw) > MESSAGE_OUTPUT_LIMIT
        or budget.output_bytes + len(raw) > budget.limits.max_output_bytes
    ):
        raise RagProcessError("rag_output_limit")
    digest = hashlib.sha256(raw).hexdigest()
    directory = root / "records"
    directory.mkdir(mode=0o700, exist_ok=True)
    private_root(directory)
    path = directory / (digest + ".json")
    if path.exists() or path.is_symlink():
        existing = _read_record_file(path, budget)
        if existing != raw:
            raise RagProcessError("rag_record_conflict")
        sync_directory(directory)
        sync_directory(root)
        return digest
    temporary = directory / (".new-" + uuid4().hex)
    with temporary.open("xb") as handle:
        os.chmod(temporary, 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    # Atomic no-overwrite publication; concurrent processors may produce the same bytes.
    try:
        os.link(temporary, path)
    except FileExistsError:
        if _read_record_file(path, budget) != raw:
            raise RagProcessError("rag_record_conflict")
    finally:
        temporary.unlink()
    sync_directory(directory)
    sync_directory(root)
    budget.output_bytes += len(raw)
    return digest


def _marker_links(snapshot_sha, message, marker):
    by_name = {source.filename: source for source in message.sources}
    if (
        type(marker.get("schemaVersion")) is not int
        or marker["schemaVersion"] != 1
        or marker.get("id") != message.message_id
    ):
        raise RagProcessError("rag_marker_invalid")
    attachments = marker.get("attachments")
    if not isinstance(attachments, list) or len(attachments) > 1000:
        raise RagProcessError("rag_marker_invalid")
    declared = {"body.txt", "message.msg", "complete.json"}
    links = []
    for ordinal, attachment in enumerate(attachments, 1):
        if not isinstance(attachment, dict):
            raise RagProcessError("rag_marker_invalid")
        name = attachment.get("file")
        if (
            not isinstance(name, str)
            or name in declared
            or not name.startswith("attachment-")
            or name not in by_name
            or attachment.get("sha256") != by_name[name].sha256
        ):
            raise RagProcessError("rag_attachment_membership_invalid")
        declared.add(name)
        source = by_name[name]
        link = SourceLink(
            inventory_sha256=snapshot_sha,
            message_id=message.message_id,
            ordinal=ordinal,
            original_name=attachment.get("originalName", name),
            source=source,
        )
        links.append(
            {
                "document": {
                    "document_id": source.sha256,
                    "size": source.size,
                    "extraction_status": "not_attempted",
                },
                "link": link.model_dump(mode="json"),
                "original_name_origin": "completion_metadata"
                if "originalName" in attachment
                else "export_filename_fallback",
            }
        )
    historical = [
        source.model_dump(mode="json")
        for source in message.sources
        if source.filename not in declared
    ]
    return links, historical


def _derive(snapshot, message, archive, budget):
    saved = {}
    for source in message.sources:
        saved[source.filename] = _read_source(
            archive,
            source,
            budget,
            keep=source.filename in {"body.txt", "complete.json"},
            maximum=MAX_BODY_BYTES
            if source.filename == "body.txt"
            else 65536
            if source.filename == "complete.json"
            else 128 * 1024 * 1024,
        )
    marker = json.loads(saved["complete.json"].decode("utf-8-sig"))
    links, historical = _marker_links(snapshot.checkpoint, message, marker)
    raw = saved["body.txt"]
    canonical = derive_email(message.message_id, raw.decode("utf-8"), known_sources=())
    validation = validate_canonical(canonical, raw)
    budget.check()
    return {
        "version": VERSION,
        "inventory_sha256": snapshot.checkpoint,
        "message_id": message.message_id,
        "canonical": canonical.model_dump(mode="json"),
        "validation": validation,
        "view_sha256": {
            key: hashlib.sha256(getattr(canonical, key).encode()).hexdigest()
            for key in ("cleaned_text", "search_text", "fact_text")
        },
        "completion_metadata": marker,
        "sources": [source.model_dump(mode="json") for source in message.sources],
        "attachments": links,
        "historical_sources": historical,
    }


def _bootstrap_config(value, snapshot, archive, budget):
    if not isinstance(value, dict) or set(value) != {
        "manifest_file",
        "manifest_sha256",
        "trial_root",
        "component_candidate_id",
    }:
        raise RagProcessError("rag_bootstrap_invalid")
    old = load_manifest(Path(value["manifest_file"]), _digest(value["manifest_sha256"]))
    trial = private_root(Path(value["trial_root"]))
    _digest(value["component_candidate_id"])
    # Reuse only the exact previously validated trial/archive binding.
    data = json.loads(_read_record_file(trial / "input.json", budget))
    report = json.loads(_read_record_file(trial / "report.json", budget))
    summary = report.get("summary", {})
    if (
        data.get("manifest") != old.model_dump(mode="json")
        or data.get("canonical_manifest_sha256")
        != hashlib.sha256(old.model_dump_json().encode()).hexdigest()
        or data.get("archive_root") != str(archive)
        or old.inventory.source_root != snapshot.manifest.inventory.source_root
        or report.get("version") != 1
        or report.get("scope") != "separate_private_derived_trial_no_index_promotion"
        or report.get("inventory_sha256") != old.inventory_sha256
        or summary.get("ready") is not True
        or report.get("failures") != []
        or report.get("stopped_reason") is not None
        or any(
            summary.get(key) != len(old.messages)
            for key in ("expected_messages", "processed_messages", "validated_messages")
        )
        or summary.get("failed_messages") != 0
        or summary.get("unprocessed_messages") != 0
    ):
        raise RagProcessError("rag_bootstrap_invalid")
    private_root(trial / "messages")
    return old, trial, value["component_candidate_id"]


def _legacy_record(old, message, trial, archive, budget):
    raw = _read_record_file(trial / "messages" / (message.message_id + ".json"), budget)
    value = json.loads(raw)
    if (
        value.get("version") != "cleanup-trial-message-v1"
        or value.get("inventory_sha256") != old.inventory_sha256
        or value.get("message_id") != message.message_id
        or value.get("sources") != [source.model_dump(mode="json") for source in message.sources]
    ):
        raise RagProcessError("rag_bootstrap_record_invalid")
    body_source = next(source for source in message.sources if source.filename == "body.txt")
    canonical = CanonicalEmail.model_validate_json(json.dumps(value["canonical"]))
    original = canonical.original_text.encode("utf-8")
    validation = validate_canonical(canonical, original)
    if (
        canonical.source_id != message.message_id
        or canonical.original_sha256 != body_source.sha256
        or len(original) != body_source.size
        or value.get("validation") != validation
        or value.get("view_sha256")
        != {
            key: hashlib.sha256(getattr(canonical, key).encode()).hexdigest()
            for key in ("cleaned_text", "search_text", "fact_text")
        }
    ):
        raise RagProcessError("rag_bootstrap_record_invalid")
    marker_source = next(source for source in message.sources if source.filename == "complete.json")
    marker = json.loads(
        _read_source(archive, marker_source, budget, keep=True, maximum=65536).decode("utf-8-sig")
    )
    links, historical = _marker_links(old.inventory_sha256, message, marker)
    if (
        value.get("completion_metadata") != marker
        or value.get("attachments") != links
        or historical
    ):
        raise RagProcessError("rag_bootstrap_record_invalid")
    return hashlib.sha256(raw).hexdigest(), value


def _body_source(message):
    return next(source for source in message.sources if source.filename == "body.txt")


def _authorize(callback):
    if callback is not None:
        try:
            callback()
        except Exception:  # noqa: BLE001 -- authorization details stay private
            raise RagProcessError("rag_not_authorized") from None


def _named_file(root, directory, name, raw, budget):
    directory.mkdir(mode=0o700, exist_ok=True)
    private_root(directory)
    if len(raw) > MESSAGE_OUTPUT_LIMIT:
        raise RagProcessError("rag_plan_limit")
    target = directory / name
    if target.exists() or target.is_symlink():
        if _read_record_file(target, budget) != raw:
            raise RagProcessError("rag_plan_conflict")
    else:
        temporary = directory / (".plan-" + uuid4().hex)
        with temporary.open("xb") as handle:
            os.chmod(temporary, 0o600)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if _read_record_file(target, budget) != raw:
                raise RagProcessError("rag_plan_conflict")
        finally:
            temporary.unlink()
    sync_directory(directory)
    sync_directory(root)
    return target


def _component_id(snapshot, members, messages):
    return hashlib.sha256(
        _json(
            {
                "version": VERSION,
                "scope": str(snapshot.scope_id),
                "snapshot": snapshot.checkpoint,
                "members": [
                    (message_id, _body_source(messages[message_id]).model_dump(mode="json"))
                    for message_id in members
                ],
            }
        )
    ).hexdigest()


def _delta_plan(
    root, view_id, snapshot, expected, messages, pending, views, legacy, old_messages, budget
):
    """Persist original delta-only groups before any candidate/index/member side effect."""
    view_id = _digest(view_id)
    directory = root / "plans"
    directory.mkdir(mode=0o700, exist_ok=True)
    private_root(directory)
    path, marker = directory / (view_id + ".json"), root / ("plan-" + view_id + ".required")
    binding = {
        "version": VERSION,
        "scope": str(snapshot.scope_id),
        "scope_sha256": snapshot.scope_sha256,
        "view_id": view_id,
        "snapshot": snapshot.checkpoint,
        "expected_sha256": hashlib.sha256(_json(expected)).hexdigest(),
    }
    if path.exists() or path.is_symlink():
        envelope = json.loads(_read_record_file(path, budget))
        payload, digest = envelope["plan"], envelope["sha256"]
        if hashlib.sha256(_json(payload)).hexdigest() != digest:
            raise RagProcessError("rag_plan_corrupt")
        if any(payload.get(key) != value for key, value in binding.items()):
            raise RagProcessError("rag_plan_binding_changed")
    else:
        if marker.exists() or marker.is_symlink():
            raise RagProcessError("rag_plan_missing")
        reusable = {}
        remaining = {}
        for message_id in sorted(pending):
            body = _body_source(messages[message_id])
            if (
                legacy
                and message_id in old_messages
                and _body_source(old_messages[message_id]) == body
            ):
                reusable[message_id] = legacy[2]
            else:
                remaining[message_id] = body
        budget.check()
        reusable.update(views.reusable_components(snapshot.scope_id, remaining))
        if not set(reusable) <= pending:
            raise RagProcessError("rag_component_lookup_invalid")
        fresh = sorted(pending - set(reusable))
        components, assignments = {}, dict(reusable)
        for offset in range(0, len(fresh), COMPONENT_PARENTS):
            members = fresh[offset : offset + COMPONENT_PARENTS]
            component = _component_id(snapshot, members, messages)
            components[component] = members
            assignments.update((message_id, component) for message_id in members)
        payload = {**binding, "assignments": assignments, "components": components}
        digest = hashlib.sha256(_json(payload)).hexdigest()
        _named_file(root, directory, path.name, _json({"plan": payload, "sha256": digest}), budget)
    assignments, components = payload["assignments"], payload["components"]
    if not isinstance(assignments, dict) or not pending <= set(assignments) <= set(messages):
        raise RagProcessError("rag_plan_membership_invalid")
    for component in assignments.values():
        _digest(component)
    seen = set()
    for component, members in components.items():
        if (
            not isinstance(members, list)
            or not 1 <= len(members) <= COMPONENT_PARENTS
            or members != sorted(set(members))
            or not set(members) <= set(messages)
            or seen.intersection(members)
            or component != _component_id(snapshot, members, messages)
            or any(assignments.get(message_id) != component for message_id in members)
        ):
            raise RagProcessError("rag_plan_membership_invalid")
        seen.update(members)
    _named_file(root, root, marker.name, digest.encode(), budget)
    return payload


def _process_latest(
    store,
    view_store,
    passage_store,
    root: Path,
    *,
    max_messages=64,
    deadline_seconds=120,
    bootstrap=None,
    authorize=None,
    max_input_bytes=128 * 1024 * 1024,
):
    expanded = bootstrap is not None
    if (
        type(max_messages) is not int
        or not 1 <= max_messages <= (10000 if expanded else 64)
        or type(deadline_seconds) is not int
        or not 1 <= deadline_seconds <= (1800 if expanded else 120)
        or type(max_input_bytes) is not int
        or not 1 <= max_input_bytes <= (8 * 1024**3 if expanded else 128 * 1024**2)
        or authorize is not None
        and not callable(authorize)
    ):
        raise RagProcessError("rag_limits_invalid")
    _authorize(authorize)
    root, archive = private_root(root), private_root(store.archive)
    budget = _Budget(
        TrialLimits(
            max_messages=max_messages,
            deadline_seconds=deadline_seconds,
            max_input_bytes=max_input_bytes,
        )
    )
    snapshot = capture_snapshot(store)
    messages = {message.message_id: message for message in snapshot.manifest.messages}
    expected = {key: source_fingerprint(message.sources) for key, message in messages.items()}
    budget.check()
    started = view_store.start_view(snapshot.scope_id, snapshot.checkpoint, expected)
    view_id = _digest(started["view_id"])
    pending = set(view_store.pending_members(view_id))
    if not pending <= set(messages):
        raise RagProcessError("rag_view_membership_invalid")
    legacy = (
        _bootstrap_config(bootstrap, snapshot, archive, budget) if bootstrap and pending else None
    )
    old_messages = {m.message_id: m for m in legacy[0].messages} if legacy else {}
    attempted = registered = reused = derived = failures = 0
    stale = halted = False
    failure_codes = set()

    def note(error):
        nonlocal failures, stale, halted
        failures += 1
        if isinstance(error, RagProcessError) and str(error) in {
            "rag_checkpoint_moved",
            "rag_scope_changed",
            "rag_not_authorized",
        }:
            stale = str(error) != "rag_not_authorized"
            halted = True
            failure_codes.add("rag_checkpoint_moved" if stale else "rag_not_authorized")
        else:
            failure_codes.add("rag_message_failed")

    # Bootstrap old immutable JSON directly into the CURRENT view; never copy its body or vectors.
    eligible = sorted(
        message_id
        for message_id in pending
        if message_id in old_messages
        and source_fingerprint(old_messages[message_id].sources) == expected[message_id]
    )
    for message_id in eligible:
        if attempted >= max_messages or halted:
            break
        try:
            budget.check()
            _authorize(authorize)
            assert_current(store, snapshot)
            message = old_messages[message_id]
            record_sha, value = _legacy_record(legacy[0], message, legacy[1], archive, budget)
            _authorize(authorize)
            assert_current(store, snapshot)
            view_store.register_record(
                record_sha,
                message_id,
                expected[message_id],
                _body_source(message),
                [item["link"] for item in value["attachments"]],
            )
            view_store.put_member(view_id, message_id, record_sha, legacy[2])
            registered += 1
            reused += 1
        except Exception as error:  # noqa: BLE001 -- fixed diagnostics, no private source data
            note(error)
        attempted += 1
        if time.monotonic() - budget.started >= deadline_seconds:
            halted = True
    pending = set(view_store.pending_members(view_id))
    plan = None
    plan_exists = (root / "plans" / (view_id + ".json")).exists() or (
        root / ("plan-" + view_id + ".required")
    ).exists()
    # Never silently regenerate a lost/corrupt assignment after durable component work.
    if not failures and not halted and (plan_exists or pending and attempted < max_messages):
        budget.check()
        _authorize(authorize)
        assert_current(store, snapshot)
        plan = _delta_plan(
            root,
            view_id,
            snapshot,
            expected,
            messages,
            pending,
            view_store,
            legacy,
            old_messages,
            budget,
        )
        for component, members in plan["components"].items():
            budget.check()
            passage_store.start_candidate(component, members)
    if plan is not None:
        for message_id in sorted(pending):
            if attempted >= max_messages or halted:
                break
            try:
                budget.check()
                _authorize(authorize)
                assert_current(store, snapshot)
                message = messages[message_id]
                # Preserve independently proven older attachment delivery links as history.
                if message_id in old_messages:
                    old_message = old_messages[message_id]
                    old_sha, old_value = _legacy_record(
                        legacy[0], old_message, legacy[1], archive, budget
                    )
                    view_store.register_record(
                        old_sha,
                        message_id,
                        source_fingerprint(old_message.sources),
                        _body_source(old_message),
                        [item["link"] for item in old_value["attachments"]],
                    )
                value = _derive(snapshot, message, archive, budget)
                budget.check()
                _authorize(authorize)
                assert_current(store, snapshot)
                record_sha = _publish(root, value, budget)
                derived += 1
                component = plan["assignments"][message_id]
                if component in plan["components"]:
                    passage_store.index_message(
                        component,
                        message_id,
                        value["canonical"]["original_text"],
                        _body_source(message),
                    )
                budget.check()
                _authorize(authorize)
                assert_current(store, snapshot)
                view_store.register_record(
                    record_sha,
                    message_id,
                    expected[message_id],
                    _body_source(message),
                    [item["link"] for item in value["attachments"]],
                )
                view_store.put_member(view_id, message_id, record_sha, component)
                registered += 1
            except Exception as error:  # noqa: BLE001 -- private parse/path/SQL errors stay private
                note(error)
            attempted += 1
            if time.monotonic() - budget.started >= deadline_seconds:
                halted = True
    ready = False
    if not view_store.pending_members(view_id) and not failures and not halted:
        try:
            budget.check()
            _authorize(authorize)
            assert_current(store, snapshot)
            for component in view_store.component_candidates(view_id):
                budget.check()
                if passage_store.stats(component)["state"] != "ready":
                    passage_store.complete_candidate(
                        component, deadline=budget.started + deadline_seconds
                    )
            budget.check()
            _authorize(authorize)
            assert_current(store, snapshot)
            view_store.complete_view(
                view_id,
                expected_snapshot_sha=snapshot.checkpoint,
                deadline=budget.started + deadline_seconds,
                authorize=(lambda: _authorize(authorize)) if authorize else None,
            )
            ready = True
        except Exception as error:  # noqa: BLE001 -- bounded finalization and fixed diagnostics
            if isinstance(error, RagProcessError) and str(error) in {
                "rag_checkpoint_moved",
                "rag_scope_changed",
                "rag_not_authorized",
            }:
                stale = str(error) != "rag_not_authorized"
                failure_codes.add("rag_checkpoint_moved" if stale else "rag_not_authorized")
            else:
                failure_codes.add("rag_finalization_failed")
    return {
        "state": "current" if ready else "stale" if stale else "pending",
        "raw_accepted": True,
        "snapshot_sha256": snapshot.checkpoint,
        "view_id": view_id,
        "expected_messages": len(messages),
        "attempted_messages": attempted,
        "registered_messages": registered,
        "carried_members": started.get("reused_members", 0),
        "reused_records": reused,
        "derived_records": derived,
        "failed_messages": failures,
        "pending_messages": len(view_store.pending_members(view_id)),
        "failure_codes": sorted(failure_codes),
        "elapsed_seconds": round(time.monotonic() - budget.started, 2),
        "validated_files": budget.files,
        "validated_bytes": budget.input_bytes,
        "attachment_extraction": "not_attempted",
        "inference": "disabled",
    }


def process_latest(
    store,
    view_store,
    passage_store,
    root: Path,
    *,
    max_messages=64,
    deadline_seconds=120,
    bootstrap=None,
    authorize=None,
    max_input_bytes=128 * 1024 * 1024,
):
    """Safe aggregate-only processor boundary; no paths/content/raw exceptions escape."""
    try:
        return _process_latest(
            store,
            view_store,
            passage_store,
            root,
            max_messages=max_messages,
            deadline_seconds=deadline_seconds,
            bootstrap=bootstrap,
            authorize=authorize,
            max_input_bytes=max_input_bytes,
        )
    except RagProcessError:
        raise
    except Exception:  # noqa: BLE001 -- fixed public error boundary, no private payload
        raise RagProcessError("rag_processing_failed") from None
