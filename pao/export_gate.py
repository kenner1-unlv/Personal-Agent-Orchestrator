"""Pure export policy and byte-integrity gate; no executor, transport or archive receipt.

Callers supply trusted current policy, lease state and time, never values from a model.
VerifiedExport is validation evidence only, not durable storage or mailbox freshness proof.
"""

import hashlib
import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Positive = Annotated[int, Field(strict=True, gt=0)]
MAX_BATCH_BYTES = 64 * 1024 * 1024


class ExportContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ExportBinding(ExportContract):
    """Exact action configuration; digest includes private script/store/root configuration."""

    capability: Literal["outlook.export"] = "outlook.export"
    worker_id: Identifier
    profile_id: Identifier
    scope_id: Identifier
    exporter_sha256: Digest
    configuration_sha256: Digest


class ExportPolicy(ExportContract):
    binding: ExportBinding
    version: Positive
    enabled: bool = False
    expires_at: datetime
    max_files: Annotated[int, Field(strict=True, ge=1, le=10000)]
    max_bytes: Annotated[int, Field(strict=True, ge=1, le=MAX_BATCH_BYTES)]
    corpus_inventory_sha256: Digest | None = None

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("timezone_required")
        return value


class ExportRequest(ExportContract):
    job_id: UUID
    batch_id: UUID
    binding: ExportBinding
    policy_version: Positive
    lease_fence: Positive
    deadline: datetime

    @field_validator("deadline")
    @classmethod
    def aware_deadline(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("timezone_required")
        return value


class ExportGateError(ValueError):
    """Contains only a fixed diagnostic code, never private payload."""


class CorpusRequest(ExportRequest):
    inventory_sha256: Digest
    batch_index: Annotated[int, Field(strict=True, ge=0, le=20000)]


def parse_export_request(raw: str) -> ExportRequest | CorpusRequest:
    from pydantic import TypeAdapter

    return TypeAdapter(ExportRequest | CorpusRequest).validate_json(raw)


def authorize_export(
    request: ExportRequest,
    policy: ExportPolicy,
    *,
    current_fence: int,
    now: datetime,
) -> None:
    """Pure decision; current fence/policy/time must come from authoritative runtime state."""
    if now.utcoffset() is None:
        raise ExportGateError("timezone_required")
    if (
        not policy.enabled
        or now >= policy.expires_at
        or now >= request.deadline
        or request.policy_version != policy.version
        or request.binding != policy.binding
        or type(current_fence) is not int
        or current_fence != request.lease_fence
    ):
        raise ExportGateError("export_not_authorized")


class ExportFile(ExportContract):
    path: Annotated[str, Field(min_length=1, max_length=240)]
    size: Annotated[int, Field(strict=True, ge=0, le=MAX_BATCH_BYTES)]
    sha256: Digest

    @field_validator("path")
    @classmethod
    def portable_relative_path(cls, value: str) -> str:
        # Deliberately narrow portable spool format: no Unicode normalization ambiguity,
        # NTFS streams, trailing dots/spaces, reserved device names or separator aliases.
        for part in value.split("/"):
            if (
                not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}", part)
                or part.endswith(".")
                or part.split(".")[0].upper()
                in {"CON", "PRN", "AUX", "NUL", "CLOCK$"}
                | {f"COM{i}" for i in range(10)}
                | {f"LPT{i}" for i in range(10)}
            ):
                raise ValueError("unsafe_export_path")
        return value


class ExportManifest(ExportContract):
    schema_version: Literal[1] = 1
    request: ExportRequest | CorpusRequest
    export_complete: bool
    # Private sync evidence must be verified separately by the future adapter.
    # These fields intentionally cannot establish mailbox freshness.
    files: Annotated[tuple[ExportFile, ...], Field(max_length=10000)]

    @model_validator(mode="after")
    def unique_paths(self) -> "ExportManifest":
        names = [item.path.lower() for item in self.files]
        if len(names) != len(set(names)):
            raise ValueError("duplicate_export_path")
        names_set = set(names)
        for name in names:
            parts = name.split("/")
            if any("/".join(parts[:i]) in names_set for i in range(1, len(parts))):
                raise ValueError("export_path_collision")
        return self


class VerifiedExport(ExportContract):
    """Integrity evidence, NOT an archive acknowledgement or sync-complete assertion."""

    job_id: UUID
    batch_id: UUID
    manifest_sha256: Digest
    file_count: int
    total_bytes: int


def verify_export(
    manifest: ExportManifest,
    payloads: dict[str, bytes],
    *,
    expected_request: ExportRequest,
    policy: ExportPolicy,
    current_fence: int,
    now: datetime,
) -> VerifiedExport:
    """Validate a bounded byte batch. Does not touch disk, run Outlook or advance cursors."""
    authorize_export(expected_request, policy, current_fence=current_fence, now=now)
    if manifest.request != expected_request:
        raise ExportGateError("export_request_mismatch")
    if not manifest.export_complete:
        raise ExportGateError("export_incomplete")
    if len(manifest.files) > policy.max_files:
        raise ExportGateError("export_quota_exceeded")
    declared_bytes = sum(item.size for item in manifest.files)
    if declared_bytes > policy.max_bytes:
        raise ExportGateError("export_quota_exceeded")
    if set(payloads) != {item.path for item in manifest.files}:
        raise ExportGateError("export_inventory_mismatch")
    for item in manifest.files:
        content = payloads[item.path]
        if type(content) is not bytes:
            raise ExportGateError("export_payload_invalid")
        if len(content) != item.size:
            raise ExportGateError("export_size_mismatch")
        if hashlib.sha256(content).hexdigest() != item.sha256:
            raise ExportGateError("export_hash_mismatch")
    canonical = manifest.model_dump_json().encode("utf-8")
    return VerifiedExport(
        job_id=expected_request.job_id,
        batch_id=expected_request.batch_id,
        manifest_sha256=hashlib.sha256(canonical).hexdigest(),
        file_count=len(manifest.files),
        total_bytes=declared_bytes,
    )
