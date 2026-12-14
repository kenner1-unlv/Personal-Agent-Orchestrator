"""Synthetic boundary regressions; no Outlook, filesystem exports or live credentials."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.export_gate import (
    ExportBinding,
    ExportFile,
    ExportGateError,
    ExportManifest,
    ExportPolicy,
    ExportRequest,
    authorize_export,
    verify_export,
)


@pytest.fixture
def batch():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    binding = ExportBinding(
        worker_id="synthetic-worker",
        profile_id="synthetic-profile",
        scope_id="synthetic-inbox",
        exporter_sha256="a" * 64,
        configuration_sha256="b" * 64,
    )
    policy = ExportPolicy(
        binding=binding,
        version=1,
        enabled=True,
        expires_at=now + timedelta(hours=1),
        max_files=10,
        max_bytes=1024,
    )
    request = ExportRequest(
        job_id=uuid4(),
        batch_id=uuid4(),
        binding=binding,
        policy_version=1,
        lease_fence=2,
        deadline=now + timedelta(minutes=30),
    )
    payload = b"synthetic original"
    file = ExportFile(
        path="message-1/original.msg",
        size=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    manifest = ExportManifest(request=request, export_complete=True, files=(file,))
    return now, policy, request, manifest, {file.path: payload}


def check(batch, **overrides):
    now, policy, request, manifest, payloads = batch
    args = {
        "manifest": manifest,
        "payloads": payloads,
        "expected_request": request,
        "policy": policy,
        "current_fence": 2,
        "now": now,
    }
    args.update(overrides)
    return verify_export(**args)


def test_valid_batch_has_stable_integrity_evidence_not_receipt(batch):
    result = check(batch)
    assert result == check(batch)
    assert result.total_bytes == len(b"synthetic original")
    assert result.file_count == 1
    assert not hasattr(result, "archive_id")
    assert not hasattr(result, "sync_complete")


@pytest.mark.parametrize(
    "field,value",
    [
        ("enabled", False),
        ("version", 2),
        ("expires_at", datetime(2025, 1, 1, tzinfo=UTC)),
    ],
)
def test_revoked_changed_or_expired_policy_denied(batch, field, value):
    with pytest.raises(ExportGateError, match="^export_not_authorized$"):
        check(batch, policy=batch[1].model_copy(update={field: value}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_id", "other"),
        ("profile_id", "other"),
        ("scope_id", "other"),
        ("exporter_sha256", "c" * 64),
        ("configuration_sha256", "d" * 64),
    ],
)
def test_any_binding_change_denied(batch, field, value):
    binding = batch[1].binding.model_copy(update={field: value})
    policy = batch[1].model_copy(update={"binding": binding})
    with pytest.raises(ExportGateError, match="^export_not_authorized$"):
        check(batch, policy=policy)


@pytest.mark.parametrize("fence", [1, 3, True])
def test_stale_or_invalid_fence_denied(batch, fence):
    with pytest.raises(ExportGateError):
        check(batch, current_fence=fence)


def test_deadline_and_naive_time_denied(batch):
    with pytest.raises(ExportGateError):
        check(batch, now=batch[2].deadline)
    with pytest.raises(ExportGateError, match="timezone_required"):
        check(batch, now=batch[0].replace(tzinfo=None))
    with pytest.raises(ValidationError):
        ExportRequest(**{**batch[2].model_dump(), "deadline": datetime(2026, 1, 1)})


def test_disabled_by_default_and_no_arbitrary_shell_arguments(batch):
    policy = batch[1].model_dump()
    del policy["enabled"]
    assert not ExportPolicy(**policy).enabled
    with pytest.raises(ValidationError):
        ExportRequest(**batch[2].model_dump(), command="arbitrary")
    with pytest.raises(ExportGateError):
        authorize_export(batch[2], ExportPolicy(**policy), current_fence=2, now=batch[0])


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "/absolute",
        "C:/escape",
        "a\\b",
        "a//b",
        "a/./b",
        "a/../b",
        "a/file:stream",
        "a/file.",
        "a/file ",
        "a/NUL.txt",
        "COM1",
        "a/é.txt",
        "a/line\n",
    ],
)
def test_unsafe_paths_rejected(path):
    with pytest.raises(ValidationError):
        ExportFile(path=path, size=0, sha256="a" * 64)


@pytest.mark.parametrize(
    "paths",
    [
        ("a.msg", "A.MSG"),
        ("a", "a/b.msg"),
        ("A/b.msg", "a"),
    ],
)
def test_colliding_paths_rejected(batch, paths):
    files = tuple(ExportFile(path=p, size=0, sha256="a" * 64) for p in paths)
    with pytest.raises(ValidationError):
        ExportManifest(request=batch[2], export_complete=True, files=files)


def test_request_substitution_and_incomplete_export_denied(batch):
    for update in [
        {"request": batch[2].model_copy(update={"job_id": uuid4()})},
        {"export_complete": False},
    ]:
        with pytest.raises(ExportGateError):
            check(batch, manifest=batch[3].model_copy(update=update))


@pytest.mark.parametrize(
    "payloads,code",
    [
        ({}, "export_inventory_mismatch"),
        (
            {"message-1/original.msg": b"synthetic original", "extra": b"x"},
            "export_inventory_mismatch",
        ),
        ({"message-1/original.msg": b"wrong"}, "export_size_mismatch"),
        ({"message-1/original.msg": b"x" * 18}, "export_hash_mismatch"),
        ({"message-1/original.msg": "synthetic original"}, "export_payload_invalid"),
    ],
)
def test_missing_extra_corrupt_or_invalid_bytes_denied(batch, payloads, code):
    with pytest.raises(ExportGateError, match=f"^{code}$"):
        check(batch, payloads=payloads)


def test_byte_and_file_quotas_enforced(batch):
    with pytest.raises(ExportGateError, match="export_quota_exceeded"):
        check(batch, policy=batch[1].model_copy(update={"max_bytes": 1}))
    other = batch[3].files[0].model_copy(update={"path": "other/body.txt"})
    manifest = batch[3].model_copy(update={"files": (*batch[3].files, other)})
    with pytest.raises(ExportGateError, match="export_quota_exceeded"):
        check(batch, manifest=manifest, policy=batch[1].model_copy(update={"max_files": 1}))


def test_empty_batch_does_not_claim_no_new_mail(batch):
    manifest = batch[3].model_copy(update={"files": ()})
    result = check(batch, manifest=manifest, payloads={})
    assert result.file_count == 0
    assert not hasattr(result, "no_new_mail")
