"""Owner-only candidate index build from a pinned validated private canonical trial.

Only the separate passage namespace is written. No original/index/bot/model operation occurs.
"""

import argparse
import hashlib
import json
import os
import stat
import time
from pathlib import Path

from pao.chat_config import private_text
from pao.cleanup_trial import (
    MESSAGE_OUTPUT_LIMIT,
    TrialLimits,
    TrialManifest,
    _Budget,
    _read_source,
    load_manifest,
    validate_canonical,
)
from pao.corpus import no_link
from pao.evidence_cleanup import MAX_BODY_BYTES, CanonicalEmail
from pao.export_store import private_root, sync_directory
from pao.passage_store import VERSION, PassageError, PassageStore

BUILD_VERSION = "validated-email-candidate-v1"


class CandidateBuildError(ValueError):
    """Fixed public-safe diagnostic, never a path, source or connection value."""


def _read_json(path, limit):
    private_root(path.parent)
    info = no_link(path)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size > limit
        or os.name != "nt"
        and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise CandidateBuildError("candidate_private_record_invalid")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_ino, opened.st_dev) != (info.st_ino, info.st_dev):
            raise CandidateBuildError("candidate_record_changed")
        raw = handle.read(limit + 1)
    after = no_link(path)
    if len(raw) > limit or (after.st_ino, after.st_size, after.st_mtime_ns) != (
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
    ):
        raise CandidateBuildError("candidate_record_changed")
    return json.loads(raw)


def candidate_identity(manifest):
    return hashlib.sha256(
        json.dumps(
            [
                BUILD_VERSION,
                VERSION,
                hashlib.sha256(manifest.model_dump_json().encode()).hexdigest(),
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def build_candidate(
    store,
    manifest,
    trial_root,
    archive_root,
    report_file,
    *,
    max_messages=10000,
    deadline_seconds=1800,
):
    if type(max_messages) is not int or not 1 <= max_messages <= 50000:
        raise CandidateBuildError("candidate_item_limit")
    if type(deadline_seconds) is not int or not 1 <= deadline_seconds <= 3600:
        raise CandidateBuildError("candidate_deadline_limit")
    manifest = TrialManifest.model_validate_json(manifest.model_dump_json())
    trial, archive = private_root(trial_root), private_root(archive_root)
    private_root(report_file.parent)
    if (
        report_file.exists()
        or report_file.is_symlink()
        or trial in report_file.parents
        or archive in report_file.parents
    ):
        raise CandidateBuildError("candidate_report_invalid")
    source_input = _read_json(trial / "input.json", 64 * 1024 * 1024)
    if source_input.get("manifest") != manifest.model_dump(mode="json") or source_input.get(
        "archive_root"
    ) != str(archive):
        raise CandidateBuildError("candidate_trial_binding_mismatch")
    report = _read_json(trial / "report.json", 16 * 1024 * 1024)
    summary = report.get("summary", {})
    expected = len(manifest.messages)
    if (
        report.get("version") != 1
        or report.get("inventory_sha256") != manifest.inventory_sha256
        or report.get("scope") != "separate_private_derived_trial_no_index_promotion"
        or summary.get("ready") is not True
        or report.get("failures") != []
        or report.get("stopped_reason") is not None
        or any(
            summary.get(key) != expected
            for key in ("expected_messages", "processed_messages", "validated_messages")
        )
        or summary.get("failed_messages") != 0
        or summary.get("unprocessed_messages") != 0
    ):
        raise CandidateBuildError("candidate_trial_not_ready")
    messages_root = private_root(trial / "messages")
    if {item.name for item in messages_root.iterdir()} != {
        item.message_id + ".json" for item in manifest.messages
    }:
        raise CandidateBuildError("candidate_trial_membership_mismatch")
    budget = _Budget(TrialLimits(max_messages=max_messages, deadline_seconds=deadline_seconds))
    candidate_id = candidate_identity(manifest)
    store.start_candidate(candidate_id, sorted(item.message_id for item in manifest.messages))
    failures = []
    processed = validated = 0
    stopped = None
    for message in sorted(manifest.messages, key=lambda item: item.message_id):
        if processed >= max_messages:
            stopped = "candidate_item_limit"
            break
        try:
            budget.check()
            value = _read_json(messages_root / (message.message_id + ".json"), MESSAGE_OUTPUT_LIMIT)
            if (
                value.get("version") != "cleanup-trial-message-v1"
                or value.get("inventory_sha256") != manifest.inventory_sha256
                or value.get("message_id") != message.message_id
                or value.get("sources")
                != [source.model_dump(mode="json") for source in message.sources]
            ):
                raise CandidateBuildError("candidate_record_binding_mismatch")
            body_sources = [source for source in message.sources if source.filename == "body.txt"]
            if len(body_sources) != 1:
                raise CandidateBuildError("candidate_body_source_invalid")
            source = body_sources[0]
            raw = _read_source(archive, source, budget, keep=True, maximum=MAX_BODY_BYTES)
            canonical = CanonicalEmail.model_validate_json(json.dumps(value["canonical"]))
            validation = validate_canonical(canonical, raw)
            if (
                canonical.source_id != message.message_id
                or canonical.original_sha256 != source.sha256
                or value.get("validation") != validation
                or value.get("view_sha256")
                != {
                    key: hashlib.sha256(getattr(canonical, key).encode()).hexdigest()
                    for key in ("cleaned_text", "search_text", "fact_text")
                }
            ):
                raise CandidateBuildError("candidate_retention_proof_invalid")
            budget.check()
            store.index_message(candidate_id, message.message_id, canonical.original_text, source)
            validated += 1
        except (CandidateBuildError, PassageError) as error:
            failures.append({"message_id": message.message_id, "code": str(error)})
            if str(error) == "passage_candidate_limit":
                stopped = "candidate_passage_limit"
        except Exception:  # noqa: BLE001 -- private source/parser/SQL details never enter output
            failures.append({"message_id": message.message_id, "code": "candidate_message_invalid"})
        processed += 1
        if time.monotonic() - budget.started >= deadline_seconds:
            stopped = "candidate_deadline"
        if stopped:
            break
    ready = False
    completion_error = None
    if validated == expected and not failures and not stopped:
        try:
            budget.check()
            store.complete_candidate(candidate_id, deadline=budget.started + deadline_seconds)
            budget.check()
            ready = True
        except (CandidateBuildError, PassageError) as error:
            completion_error = str(error)
        except Exception:  # noqa: BLE001 -- finalization/SQL details are private
            completion_error = "candidate_completion_failed"
    result = {
        "status": "candidate_ready" if ready else "candidate_partial",
        "candidate_id": candidate_id,
        "expected_messages": expected,
        "processed_messages": processed,
        "validated_messages": validated,
        "failed_messages": len(failures),
        "unprocessed_messages": expected - processed,
        "rehashed_body_files": budget.files,
        "body_bytes": budget.input_bytes,
        "elapsed_seconds": round(time.monotonic() - budget.started, 2),
        "index": store.stats(candidate_id),
        "promoted": False,
        "completion_failed": completion_error is not None,
    }
    raw = json.dumps(
        {
            "version": 1,
            "summary": result,
            "stopped_reason": stopped,
            "failures": failures,
            "completion_error": completion_error,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    if len(raw) > 16 * 1024 * 1024:
        raise CandidateBuildError("candidate_report_limit")
    descriptor = os.open(report_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    sync_directory(report_file.parent)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url-file", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    build = commands.add_parser("build")
    build.add_argument("--manifest", required=True, type=Path)
    build.add_argument("--manifest-sha256", required=True)
    build.add_argument("--trial-root", required=True, type=Path)
    build.add_argument("--archive-root", required=True, type=Path)
    build.add_argument("--report", required=True, type=Path)
    build.add_argument("--max-messages", type=int, default=10000)
    build.add_argument("--deadline-seconds", type=int, default=1800)
    args = parser.parse_args()
    try:
        store = PassageStore(private_text(args.database_url_file))
        if args.command == "init":
            store.initialize()
            result = {"status": "candidate_schema_ready"}
        else:
            manifest = load_manifest(args.manifest, args.manifest_sha256)
            result = build_candidate(
                store,
                manifest,
                args.trial_root,
                args.archive_root,
                args.report,
                max_messages=args.max_messages,
                deadline_seconds=args.deadline_seconds,
            )
        print(json.dumps(result, sort_keys=True))
        return 0 if result["status"] in {"candidate_ready", "candidate_schema_ready"} else 2
    except Exception:  # noqa: BLE001 -- source, connection and parser values are private
        print('{"status":"candidate_build_failed"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
