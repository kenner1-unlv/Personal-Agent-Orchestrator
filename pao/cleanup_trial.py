"""Finite private cleanup trial over a pinned accepted snapshot, never index promotion.

Archive reads and separate derived-output writes only. No database, network, model, source
mutation or permission change. Empty known references deliberately claim no quote deduplication.
"""

import argparse
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from pao.attachment_evidence import SourceLink
from pao.chat_config import in_source_tree
from pao.corpus import CorpusInventory, no_link
from pao.evidence_cleanup import MAX_BODY_BYTES, CanonicalEmail, derive_email
from pao.export_gate import MAX_BATCH_BYTES, Digest, ExportContract
from pao.export_store import private_root, sync_directory
from pao.knowledge import Source

MANIFEST_LIMIT = 64 * 1024 * 1024
MESSAGE_OUTPUT_LIMIT = 32 * 1024 * 1024
REPORT_LIMIT = 16 * 1024 * 1024
SEARCH_KINDS = {
    "retained",
    "header_metadata",
    "ambiguous_quote",
    "ambiguous_signature",
    "duplicate_signature",
}
CRITICAL = re.compile(
    r"[$€£]\s*\d[\d,]*(?:\.\d+)?|\b(?:USD|EUR|GBP)\s+\d[\d,]*(?:\.\d+)?|"
    r"\b(?:PO|INV(?:OICE)?|SKU|BOM|LOT)[-:# ]+[A-Za-z0-9][A-Za-z0-9._/-]*|"
    r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d+(?:[.,]\d+)*(?:\s*(?:%|kg|lb|lbs|cases?|units?|bottles?))?|"
    r"\b(?:not|no|never|unless|except|excluding|including|reject(?:ed)?|cancel(?:led)?|"
    r"correct(?:ion|ed)?|pending|conditional|subject|approval|approve(?:d)?|must|will|shall|commit(?:ment)?)\b",
    re.IGNORECASE,
)


class TrialError(ValueError):
    """Fixed public-safe code only, never private path/content or raw exception values."""


class TrialMessage(ExportContract):
    message_id: Digest
    sources: Annotated[tuple[Source, ...], Field(min_length=3, max_length=1024)]


class TrialManifest(ExportContract):
    version: Literal[1] = 1
    inventory_sha256: Digest
    inventory: CorpusInventory
    messages: Annotated[tuple[TrialMessage, ...], Field(max_length=50000)]

    @model_validator(mode="after")
    def exact_accepted_membership(self):
        if (
            hashlib.sha256(self.inventory.model_dump_json().encode()).hexdigest()
            != self.inventory_sha256
        ):
            raise ValueError("cleanup_trial_inventory_hash_mismatch")
        expected = {
            (item.message_id, item.name): (item.sha256, item.size) for item in self.inventory.files
        }
        found = {}
        ids = set()
        for message in self.messages:
            if message.message_id in ids:
                raise ValueError("cleanup_trial_duplicate_message")
            ids.add(message.message_id)
            names = set()
            for source in message.sources:
                if source.filename.casefold() in names:
                    raise ValueError("cleanup_trial_duplicate_source")
                names.add(source.filename.casefold())
                if source.size > MAX_BATCH_BYTES:
                    raise ValueError("cleanup_trial_file_limit")
                found[(message.message_id, source.filename)] = (source.sha256, source.size)
            if not {"message.msg", "body.txt", "complete.json"} <= names:
                raise ValueError("cleanup_trial_required_source_missing")
        if found != expected:
            raise ValueError("cleanup_trial_membership_mismatch")
        return self


class TrialLimits(ExportContract):
    max_messages: Annotated[int, Field(ge=1, le=50000)] = 1000
    max_files: Annotated[int, Field(ge=1, le=100000)] = 100000
    deadline_seconds: Annotated[int, Field(ge=1, le=3600)] = 1800
    max_input_bytes: Annotated[int, Field(ge=1, le=16 * 1024**3)] = 8 * 1024**3
    max_output_bytes: Annotated[int, Field(ge=8192, le=8 * 1024**3)] = 1024**3
    max_critical_checks: Annotated[int, Field(ge=1, le=100000)] = 50000


def load_manifest(path: Path, expected_sha256: str) -> TrialManifest:
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise TrialError("cleanup_trial_manifest_pin_invalid")
    private_root(path.parent)
    before = no_link(path)
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_size > MANIFEST_LIMIT
        or os.name != "nt"
        and (before.st_uid != os.getuid() or before.st_mode & 0o077)
    ):
        raise TrialError("cleanup_trial_manifest_invalid")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_ino, opened.st_dev) != (before.st_ino, before.st_dev):
            raise TrialError("cleanup_trial_manifest_changed")
        raw = handle.read(MANIFEST_LIMIT + 1)
    after = no_link(path)
    if len(raw) > MANIFEST_LIMIT or (after.st_ino, after.st_size, after.st_mtime_ns) != (
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    ):
        raise TrialError("cleanup_trial_manifest_changed")
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise TrialError("cleanup_trial_manifest_pin_mismatch")
    return TrialManifest.model_validate_json(raw)


class _Budget:
    def __init__(self, limits):
        self.limits = limits
        self.started = time.monotonic()
        self.input_bytes = self.output_bytes = self.files = 0
        self.file_attempts = 0

    def check(self):
        if time.monotonic() - self.started >= self.limits.deadline_seconds:
            raise TrialError("cleanup_trial_deadline")


def _read_source(archive, source, budget, *, keep=False, maximum=MAX_BATCH_BYTES):
    budget.check()
    if source.size > maximum:
        raise TrialError(
            "cleanup_trial_body_limit"
            if source.filename == "body.txt"
            else "cleanup_trial_file_limit"
        )
    if (
        budget.file_attempts >= budget.limits.max_files
        or budget.input_bytes + source.size > budget.limits.max_input_bytes
    ):
        raise TrialError("cleanup_trial_input_budget")
    budget.file_attempts += 1
    path = archive / str(source.archive_id) / "files" / source.object_path
    for parent in (path, *path.parents):
        no_link(parent)
        if parent == archive:
            break
    before = no_link(path)
    if not stat.S_ISREG(before.st_mode) or before.st_size != source.size:
        raise TrialError("cleanup_trial_archive_mismatch")
    value = bytearray() if keep else None
    sha = hashlib.sha256()
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_ino, opened.st_dev) != (
            before.st_ino,
            before.st_dev,
        ):
            raise TrialError("cleanup_trial_archive_changed")
        remaining = source.size
        while remaining:
            budget.check()
            block = handle.read(min(1024 * 1024, remaining))
            if not block:
                raise TrialError("cleanup_trial_archive_changed")
            remaining -= len(block)
            budget.input_bytes += len(block)
            sha.update(block)
            if value is not None:
                value.extend(block)
        if handle.read(1):
            raise TrialError("cleanup_trial_archive_changed")
    after = no_link(path)
    if (after.st_ino, after.st_size, after.st_mtime_ns) != (
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    ):
        raise TrialError("cleanup_trial_archive_changed")
    if sha.hexdigest() != source.sha256:
        raise TrialError("cleanup_trial_archive_hash_mismatch")
    budget.files += 1
    return bytes(value) if value is not None else None


def validate_canonical(result: CanonicalEmail, original: bytes, *, max_critical_checks=50000):
    """Independent reconstruction/view/lexical-offset checks, not LLM business analysis."""
    canonical = CanonicalEmail.model_validate_json(result.model_dump_json())
    if canonical.supporting_evidence or any(
        span.kind.startswith("duplicate_") for span in canonical.spans
    ):
        raise TrialError("cleanup_trial_unexpected_deduplication")
    text = canonical.original_text
    if (
        text.encode("utf-8") != original
        or canonical.original_sha256 != hashlib.sha256(original).hexdigest()
    ):
        raise TrialError("cleanup_trial_reconstruction_failed")
    if "".join(text[span.start : span.end] for span in canonical.spans) != text:
        raise TrialError("cleanup_trial_reconstruction_failed")
    clean = "".join(
        text[s.start : s.end]
        for s in canonical.spans
        if s.kind in {"retained", "ambiguous_quote", "ambiguous_signature"}
    )
    metadata = "".join(
        text[s.start : s.end] for s in canonical.spans if s.kind == "header_metadata"
    )
    if (
        canonical.cleaned_text != clean
        or canonical.search_text != metadata + clean
        or canonical.fact_text != metadata + clean
    ):
        raise TrialError("cleanup_trial_view_retention_failed")
    if canonical.search_text != text or canonical.fact_text != text:
        raise TrialError("cleanup_trial_context_order_changed")
    checks, offset = [], 0
    for match in CRITICAL.finditer(text):
        if len(checks) >= max_critical_checks:
            raise TrialError("cleanup_trial_critical_budget")
        while offset < len(canonical.spans) and canonical.spans[offset].end <= match.start():
            offset += 1
        index, cursor, covered = offset, match.start(), []
        while index < len(canonical.spans) and cursor < match.end():
            span = canonical.spans[index]
            if span.start > cursor or span.kind not in SEARCH_KINDS:
                raise TrialError("cleanup_trial_critical_retention_failed")
            end = min(span.end, match.end())
            covered.append({"start": cursor, "end": end, "kind": span.kind})
            cursor = end
            index += 1
        if cursor != match.end():
            raise TrialError("cleanup_trial_critical_retention_failed")
        checks.append(
            {
                "start": match.start(),
                "end": match.end(),
                "sha256": hashlib.sha256(match.group().encode()).hexdigest(),
                "coverage": covered,
            }
        )
    return {
        "offset_unit": "unicode_codepoints",
        "reconstructed_sha256": hashlib.sha256(original).hexdigest(),
        "complete_span_coverage": True,
        "critical_checks": checks,
        "quote_deduplication": "not_attempted_empty_reference_set",
    }


def _message(manifest, message, archive, budget):
    by_name = {source.filename: source for source in message.sources}
    if by_name["body.txt"].size > MAX_BODY_BYTES:
        raise TrialError("cleanup_trial_body_limit")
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
            else MAX_BATCH_BYTES,
        )
    marker = json.loads(saved["complete.json"].decode("utf-8-sig"))
    if (
        type(marker.get("schemaVersion")) is not int
        or marker["schemaVersion"] != 1
        or marker.get("id") != message.message_id
    ):
        raise TrialError("cleanup_trial_marker_invalid")
    attachments = marker.get("attachments")
    if not isinstance(attachments, list) or len(attachments) > 1000:
        raise TrialError("cleanup_trial_marker_invalid")
    declared = {"message.msg", "body.txt", "complete.json"}
    links = []
    for ordinal, attachment in enumerate(attachments, 1):
        if not isinstance(attachment, dict):
            raise TrialError("cleanup_trial_marker_invalid")
        name = attachment.get("file")
        if (
            not isinstance(name, str)
            or name in declared
            or not name.startswith("attachment-")
            or name not in by_name
        ):
            raise TrialError("cleanup_trial_attachment_membership_mismatch")
        source = by_name[name]
        if attachment.get("sha256") != source.sha256:
            raise TrialError("cleanup_trial_attachment_hash_mismatch")
        declared.add(name)
        original_name = attachment.get("originalName", name)
        link = SourceLink(
            inventory_sha256=manifest.inventory_sha256,
            message_id=message.message_id,
            ordinal=ordinal,
            original_name=original_name,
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
    if declared != set(by_name):
        # Accepted intake catalogs retain historical missing artifacts. This first trial
        # preserves their pinned references but does not invent current attachment ordinals.
        raise TrialError("cleanup_trial_historical_artifacts_unsupported")
    # Strict UTF-8 retains BOM, CRLF and every other original codepoint/byte exactly.
    try:
        text = saved["body.txt"].decode("utf-8")
    except UnicodeDecodeError:
        raise TrialError("cleanup_trial_body_decode_failed") from None
    canonical = derive_email(message.message_id, text, known_sources=())
    validation = validate_canonical(
        canonical, saved["body.txt"], max_critical_checks=budget.limits.max_critical_checks
    )
    budget.check()
    return {
        "version": "cleanup-trial-message-v1",
        "inventory_sha256": manifest.inventory_sha256,
        "message_id": message.message_id,
        "canonical": canonical.model_dump(mode="json"),
        "view_sha256": {
            name: hashlib.sha256(getattr(canonical, name).encode()).hexdigest()
            for name in ("cleaned_text", "search_text", "fact_text")
        },
        "validation": validation,
        "completion_metadata": marker,
        "sources": [source.model_dump(mode="json") for source in message.sources],
        "attachments": links,
    }


def _write(path, value, *, maximum):
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    if len(raw) > maximum:
        raise TrialError("cleanup_trial_output_budget")
    temporary = path.parent / (".write-" + uuid4().hex)
    with temporary.open("xb") as handle:
        os.chmod(temporary, 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    sync_directory(path.parent)
    return len(raw)


def run_trial(
    manifest: TrialManifest,
    archive_root: Path,
    output: Path,
    *,
    limits=None,
    progress=None,
    progress_every=100,
):
    manifest = TrialManifest.model_validate_json(manifest.model_dump_json())
    limits = (
        TrialLimits()
        if limits is None
        else TrialLimits.model_validate_json(limits.model_dump_json())
    )
    archive = private_root(archive_root)
    if (
        not output.is_absolute()
        or in_source_tree(output)
        or output.exists()
        or output.is_symlink()
        or output == archive
        or archive in output.parents
        or output in archive.parents
    ):
        raise TrialError("cleanup_trial_output_invalid")
    private_root(output.parent)
    if type(progress_every) is not int or not 0 <= progress_every <= 10000:
        raise TrialError("cleanup_trial_progress_invalid")
    output.mkdir(mode=0o700)
    (output / "messages").mkdir(mode=0o700)
    sync_directory(output.parent)
    budget = _Budget(limits)
    # The final report is part of the approved total output cap, not an extra allowance.
    report_reserve = min(REPORT_LIMIT, max(8192, limits.max_output_bytes // 16))
    data_limit = limits.max_output_bytes - report_reserve
    expected = len(manifest.messages)
    processed = validated = attachment_count = critical_count = 0
    unique_documents = set()
    failures = []
    failure_bytes = 2
    stopped = None

    def summary(code):
        return {
            "code": code,
            "ready": code == "cleanup_trial_complete",
            "expected_messages": expected,
            "processed_messages": processed,
            "validated_messages": validated,
            "failed_messages": len(failures),
            "unprocessed_messages": expected - processed,
            "validated_files": budget.files,
            "attachment_links": attachment_count,
            "critical_checks": critical_count,
            "unique_attachment_documents": len(unique_documents),
            "input_bytes": budget.input_bytes,
            "output_bytes": budget.output_bytes,
            "quote_deduplication": "not_attempted_empty_reference_set",
        }

    try:
        budget.check()
        budget.output_bytes += _write(
            output / "input.json",
            {
                "manifest": manifest.model_dump(mode="json"),
                "archive_root": str(archive),
                "canonical_manifest_sha256": hashlib.sha256(
                    manifest.model_dump_json().encode()
                ).hexdigest(),
            },
            maximum=min(MANIFEST_LIMIT, data_limit),
        )
    except TrialError as error:
        stopped = str(error)
    for message in sorted(manifest.messages, key=lambda item: item.message_id):
        if stopped:
            break
        if processed >= limits.max_messages:
            stopped = "cleanup_trial_item_budget"
            break
        previous_failures = len(failures)
        try:
            budget.check()
            value = _message(manifest, message, archive, budget)
            budget.output_bytes += _write(
                output / "messages" / (message.message_id + ".json"),
                value,
                maximum=min(MESSAGE_OUTPUT_LIMIT, data_limit - budget.output_bytes),
            )
            validated += 1
            attachment_count += len(value["attachments"])
            unique_documents.update(
                item["document"]["document_id"] for item in value["attachments"]
            )
            critical_count += len(value["validation"]["critical_checks"])
        except TrialError as error:
            failures.append({"message_id": message.message_id, "code": str(error)})
            if str(error) in {
                "cleanup_trial_deadline",
                "cleanup_trial_input_budget",
                "cleanup_trial_output_budget",
            }:
                stopped = str(error)
        except Exception:  # noqa: BLE001 -- private parse/validation/path values never enter diagnostics
            failures.append(
                {"message_id": message.message_id, "code": "cleanup_trial_message_invalid"}
            )
        processed += 1
        if len(failures) > previous_failures:
            # Stop before an audit trail could overflow its reserved share. Never silently
            # drop per-message failure records to manufacture a complete result.
            failure_bytes += len(json.dumps(failures[-1], separators=(",", ":")).encode()) + 1
            if failure_bytes > report_reserve - 4096 - 512:
                stopped = "cleanup_trial_report_budget"
        if progress is not None and progress_every and processed % progress_every == 0:
            progress(summary("cleanup_trial_progress"))
        if stopped:
            break
    final = summary(
        "cleanup_trial_complete"
        if validated == expected and not failures and not stopped
        else "cleanup_trial_partial"
    )
    report = {
        "version": 1,
        "inventory_sha256": manifest.inventory_sha256,
        "limits": limits.model_dump(),
        "summary": final,
        "stopped_reason": stopped,
        "failures": failures,
        "scope": "separate_private_derived_trial_no_index_promotion",
    }
    # Account for report bytes in its own final summary; only digit-width changes can
    # affect size, so this reaches a fixed point within a small deterministic bound.
    for _ in range(5):
        encoded = len(json.dumps(report, ensure_ascii=True, separators=(",", ":")).encode())
        total = budget.output_bytes + encoded
        if final["output_bytes"] == total:
            break
        final["output_bytes"] = total
    else:
        raise TrialError("cleanup_trial_report_invalid")
    if final["output_bytes"] > limits.max_output_bytes:
        raise TrialError("cleanup_trial_output_budget")
    written = _write(output / "report.json", report, maximum=report_reserve)
    if budget.output_bytes + written != final["output_bytes"]:
        raise TrialError("cleanup_trial_report_invalid")
    sync_directory(output)
    return final


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-messages", type=int, default=1000)
    parser.add_argument("--deadline-seconds", type=int, default=1800)
    parser.add_argument("--progress-every", type=int, default=100)
    args = parser.parse_args()
    try:
        manifest = load_manifest(args.manifest, args.manifest_sha256)
        limits = TrialLimits(max_messages=args.max_messages, deadline_seconds=args.deadline_seconds)
        result = run_trial(
            manifest,
            args.archive_root,
            args.output,
            limits=limits,
            progress=lambda value: print(json.dumps(value), flush=True),
            progress_every=args.progress_every,
        )
        print(json.dumps(result), flush=True)
        return 0 if result["ready"] else 2
    except Exception:  # noqa: BLE001 -- never print manifest/source/body/configuration/exception values
        print('{"code":"cleanup_trial_failed","ready":false}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
