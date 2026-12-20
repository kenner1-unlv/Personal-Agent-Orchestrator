"""Explicit private operator commands. Never invoked from Telegram/model instructions."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from pao.chat_config import in_source_tree, private_text
from pao.chat_retrieval import RagReader
from pao.email_extract import _capture
from pao.embedding_provider import EmbeddingSpec, OllamaEmbeddingProvider
from pao.export_store import private_root, sync_directory
from pao.hybrid_build import HybridBuilder, safe_progress
from pao.hybrid_store import HybridStore, candidate_identity


class BuildSettings(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    enabled: bool = False
    database_url_file: str
    archive_root: str
    scope_id: UUID
    embedding: EmbeddingSpec
    candidate_file: str
    max_passages: int = Field(default=16, ge=1, le=16)
    max_requests: int = Field(default=8, ge=1, le=8)
    deadline_seconds: int = Field(default=90, ge=1, le=300)
    finalize_deadline_seconds: int = Field(default=300, ge=1, le=3600)


class CandidateReference(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    version: int = Field(default=1, ge=1, le=1)
    scope_id: UUID
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    spec_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")


def write_reference(path, reference):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or in_source_tree(path):
        raise ValueError("hybrid_reference_path_invalid")
    parent = private_root(path.parent)
    if path.exists():
        previous = CandidateReference.model_validate_json(private_text(path))
        if previous.scope_id != reference.scope_id:
            raise ValueError("hybrid_reference_scope_changed")
    staged = parent / (".hybrid-reference-" + uuid4().hex)
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(reference.model_dump_json())
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(staged, path)
    sync_directory(parent)


def run(action, settings_file):
    settings_file = Path(settings_file)
    settings = BuildSettings.model_validate_json(private_text(settings_file))
    if not settings.enabled:
        raise ValueError("hybrid_operator_disabled")
    if action not in {"initialize", "start", "step", "finalize", "status"}:
        raise ValueError("hybrid_operator_action_invalid")
    candidate_file = Path(settings.candidate_file)
    archive = Path(settings.archive_root).expanduser().resolve()
    resolved_candidate = candidate_file.expanduser().resolve()
    if resolved_candidate == archive or archive in resolved_candidate.parents:
        raise ValueError("hybrid_reference_path_invalid")
    if (
        not candidate_file.is_absolute()
        or candidate_file.is_symlink()
        or in_source_tree(candidate_file)
    ):
        raise ValueError("hybrid_reference_path_invalid")
    private_root(candidate_file.parent)
    if candidate_file.resolve() in {
        settings_file.resolve(),
        Path(settings.database_url_file).resolve(),
    }:
        raise ValueError("hybrid_reference_path_invalid")
    dsn = private_text(Path(settings.database_url_file))
    store = HybridStore(dsn)
    if action == "initialize":
        store.initialize()
        return {"code": "hybrid_schema_verified"}
    if action == "status":
        reference = CandidateReference.model_validate_json(private_text(candidate_file))
        if (
            reference.scope_id != settings.scope_id
            or reference.spec_fingerprint != settings.embedding.fingerprint
        ):
            raise ValueError("hybrid_reference_mismatch")
        expected = candidate_identity(
            reference.scope_id, reference.snapshot_sha256, reference.spec_fingerprint
        )
        if expected != reference.candidate_id:
            raise ValueError("hybrid_reference_mismatch")
        return {"code": "hybrid_status"} | safe_progress(store.candidate_info(expected))
    reader = RagReader(dsn, settings.scope_id, Path(settings.archive_root))
    embedder = OllamaEmbeddingProvider(settings.embedding)
    try:
        builder = HybridBuilder(store, reader, embedder, settings.embedding)
        if action == "start":
            manifest, _ = _capture(dsn, settings.scope_id, max_records=50000)
            identity = builder.start(manifest.inventory_sha256)
            reference = CandidateReference(
                scope_id=settings.scope_id,
                snapshot_sha256=manifest.inventory_sha256,
                spec_fingerprint=settings.embedding.fingerprint,
                candidate_id=identity,
            )
            write_reference(candidate_file, reference)
            return {"code": "hybrid_started"} | safe_progress(store.candidate_info(identity))
        reference = CandidateReference.model_validate_json(private_text(candidate_file))
        if (
            reference.scope_id != settings.scope_id
            or reference.spec_fingerprint != settings.embedding.fingerprint
        ):
            raise ValueError("hybrid_reference_mismatch")
        if reference.candidate_id != candidate_identity(
            reference.scope_id, reference.snapshot_sha256, reference.spec_fingerprint
        ):
            raise ValueError("hybrid_reference_mismatch")
        if action == "step":
            result = builder.step(
                reference.candidate_id,
                max_passages=settings.max_passages,
                max_requests=settings.max_requests,
                deadline_seconds=settings.deadline_seconds,
            )
        else:
            result = builder.finalize(
                reference.candidate_id, deadline_seconds=settings.finalize_deadline_seconds
            )
        return {"code": "hybrid_" + action} | result
    finally:
        embedder.close()


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("hybrid_arguments_invalid")


def main(argv=None):
    parser = SafeParser(description=__doc__)
    parser.add_argument("action", choices=["initialize", "start", "step", "finalize", "status"])
    parser.add_argument("--settings", required=True, type=Path)
    try:
        args = parser.parse_args(argv)
        result = run(args.action, args.settings)
    except Exception:  # noqa: BLE001 -- no private parser/DSN/model/source diagnostics
        print('{"code":"hybrid_operator_failed"}')
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
