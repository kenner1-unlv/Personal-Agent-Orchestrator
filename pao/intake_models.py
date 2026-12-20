"""Standing folder scope and hash-pinned notices. Documents/notices cannot grant authority."""

import hashlib
import json
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from pao.corpus import CorpusInventory
from pao.export_gate import MAX_BATCH_BYTES, Digest, ExportContract, Identifier

INVENTORY_LIMIT = 64 * 1024 * 1024
WIRE_LIMIT = 90 * 1024 * 1024


class IntakeError(ValueError):
    """Fixed safe code, never private paths, document content or raw exception values."""


def inventory_sha(inventory):
    return hashlib.sha256(inventory.model_dump_json().encode()).hexdigest()


def content_key(item):
    return item.relative, item.size, item.sha256


class FolderGrant(ExportContract):
    grant_id: UUID
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    worker_id: Identifier
    profile_id: Identifier
    source_root: Annotated[str, Field(min_length=1, max_length=1024)]
    configuration_sha256: Digest
    enabled: bool = False
    expires_at: datetime
    max_inventory_files: Annotated[int, Field(ge=1, le=100000)] = 100000
    max_changed_files: Annotated[int, Field(ge=1, le=100000)] = 10000
    max_changed_bytes: Annotated[int, Field(ge=1, le=16 * 1024**3)] = 1024**3
    max_notice_seconds: Annotated[int, Field(ge=60, le=7200)] = 1800
    max_catalog_versions: Annotated[int, Field(ge=1, le=500000)] = 200000

    @field_validator("expires_at")
    @classmethod
    def aware_time(cls, value):
        if value.utcoffset() is None:
            raise ValueError("intake_timezone_required")
        return value

    @field_validator("source_root")
    @classmethod
    def absolute_root(cls, value):
        if "\x00" in value or not (
            PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
        ):
            raise ValueError("intake_absolute_source_required")
        return value

    def scope_sha256(self):
        # Enable/expiry can be revoked without changing identity. Every source/resource
        # expansion or version/config change invalidates prior pending notices.
        raw = self.model_dump_json(exclude={"enabled", "expires_at"}).encode()
        return hashlib.sha256(raw).hexdigest()


class FolderSettings(ExportContract):
    grant_id: UUID
    grant_version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    worker_id: Identifier
    profile_id: Identifier
    export_source: Annotated[str, Field(min_length=1, max_length=1024)]
    control_root: Annotated[str, Field(min_length=1, max_length=1024)]
    ssh_alias: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
    max_scan_seconds: Annotated[int, Field(ge=10, le=1800)] = 600
    max_batches_per_run: Annotated[int, Field(ge=1, le=20000)] = 1024

    def configuration_sha256(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def identity(self):
        return FolderIdentity(
            grant_id=self.grant_id,
            version=self.grant_version,
            worker_id=self.worker_id,
            profile_id=self.profile_id,
            configuration_sha256=self.configuration_sha256(),
        ).model_dump(mode="json")


class FolderIdentity(ExportContract):
    grant_id: UUID
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    worker_id: Identifier
    profile_id: Identifier
    configuration_sha256: Digest

    def matches(self, grant):
        return (
            self.grant_id,
            self.version,
            self.worker_id,
            self.profile_id,
            self.configuration_sha256,
        ) == (
            grant.grant_id,
            grant.version,
            grant.worker_id,
            grant.profile_id,
            grant.configuration_sha256,
        )


class FolderNotice(ExportContract):
    grant_id: UUID
    grant_version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    worker_id: Identifier
    profile_id: Identifier
    configuration_sha256: Digest
    predecessor_sha256: Digest
    candidate_sha256: Digest
    inventory: CorpusInventory
    attempt: Annotated[int, Field(ge=1, le=3)] = 1

    @model_validator(mode="after")
    def pinned_inventory(self):
        if len(self.inventory.model_dump_json().encode()) > INVENTORY_LIMIT:
            raise ValueError("intake_inventory_too_large")
        if inventory_sha(self.inventory) != self.candidate_sha256:
            raise ValueError("intake_inventory_mismatch")
        required = {"message.msg", "body.txt", "complete.json"}
        messages = {}
        for item in self.inventory.files:
            messages.setdefault(item.message_id, set()).add(item.name)
            if item.size > MAX_BATCH_BYTES - 65536:
                raise ValueError("intake_file_too_large")
        if any(not required <= names for names in messages.values()):
            raise ValueError("intake_incomplete_message")
        return self

    def notice_id(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def authorize(grant, notice, now):
    if now.utcoffset() is None:
        raise IntakeError("intake_timezone_required")
    if (
        not grant.enabled
        or now >= grant.expires_at
        or notice.grant_id != grant.grant_id
        or notice.grant_version != grant.version
        or notice.worker_id != grant.worker_id
        or notice.profile_id != grant.profile_id
        or notice.configuration_sha256 != grant.configuration_sha256
        or notice.inventory.source_root != grant.source_root
        or len(notice.inventory.files) > grant.max_inventory_files
    ):
        raise IntakeError("intake_not_authorized")


def notice_from_settings(settings, predecessor, inventory, *, attempt=1):
    return FolderNotice(
        grant_id=settings.grant_id,
        grant_version=settings.grant_version,
        worker_id=settings.worker_id,
        profile_id=settings.profile_id,
        configuration_sha256=settings.configuration_sha256(),
        predecessor_sha256=predecessor,
        candidate_sha256=inventory_sha(inventory),
        inventory=inventory,
        attempt=attempt,
    )


def canonical_json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
