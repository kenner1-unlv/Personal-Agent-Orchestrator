"""Synthetic intact-file ordering, pinned inventory and source mutation boundaries."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.corpus import (
    NORMAL_BYTES,
    CorpusFile,
    CorpusInventory,
    batch_payloads,
    build_inventory,
    load_inventory,
    validate_corpus_batch,
)
from pao.export_gate import (
    MAX_BATCH_BYTES,
    CorpusRequest,
    ExportBinding,
    ExportGateError,
    ExportManifest,
    ExportPolicy,
    ExportRequest,
    parse_export_request,
)
from pao.export_worker import make_manifest
from tests.test_export_worker import legacy_fixture


def request(sha="c" * 64, index=0):
    return CorpusRequest(
        job_id=uuid4(),
        batch_id=uuid4(),
        binding=ExportBinding(
            worker_id="synthetic",
            profile_id="synthetic",
            scope_id="synthetic",
            exporter_sha256="a" * 64,
            configuration_sha256="b" * 64,
        ),
        policy_version=1,
        lease_fence=1,
        deadline=datetime.now(UTC) + timedelta(hours=1),
        inventory_sha256=sha,
        batch_index=index,
    )


def test_whole_file_oversized_last_order_and_higher_bounded_limit():
    def entry(name, size):
        return CorpusFile(message_id="a" * 64, name=name, size=size, sha256="b" * 64, mtime_ns=1)

    inventory = CorpusInventory(
        source_root="synthetic",
        incomplete_messages=0,
        files=(
            entry("huge.msg", NORMAL_BYTES + 1),
            entry("first.txt", 7),
            entry("last.pdf", NORMAL_BYTES + 42),
            entry("medium.txt", NORMAL_BYTES - 500),
        ),
    )
    groups = inventory.groups()
    assert all(f.size <= NORMAL_BYTES for group in groups[:-2] for f in group)
    assert all(len(group) == 1 and group[0].size > NORMAL_BYTES for group in groups[-2:])
    assert {f.name for group in groups for f in group} == {
        "huge.msg",
        "first.txt",
        "last.pdf",
        "medium.txt",
    }
    policy = ExportPolicy(
        binding=request().binding,
        version=1,
        enabled=False,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        max_files=1000,
        max_bytes=MAX_BATCH_BYTES,
    )
    assert policy.max_bytes == 64 * 1024 * 1024
    with pytest.raises(ValidationError):
        ExportPolicy(**{**policy.model_dump(), "max_bytes": MAX_BATCH_BYTES + 1})


def test_actual_oversized_artifact_is_transferred_intact(tmp_path):
    tmp_path.chmod(0o700)
    message = legacy_fixture(tmp_path)
    with (message / "message.msg").open("wb") as handle:
        handle.seek(NORMAL_BYTES)
        handle.write(b"Z")
    inventory = build_inventory(tmp_path)
    last = len(inventory.groups()) - 1
    req = request(index=last)
    payloads = batch_payloads(inventory, req, str(tmp_path))
    assert set(payloads) == {"objects/0000", "provenance.json"}
    assert len(payloads["objects/0000"]) == NORMAL_BYTES + 1
    assert payloads["objects/0000"][-1:] == b"Z"
    validate_corpus_batch(make_manifest(req, payloads), payloads, inventory)


def test_inventory_pin_source_mutation_and_receiver_manifest_denied(tmp_path):
    source, control = tmp_path / "source", tmp_path / "control"
    source.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    message = legacy_fixture(source)
    inventory = build_inventory(source)
    raw = inventory.model_dump_json().encode()
    plan = control / "inventory.json"
    plan.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    assert load_inventory(plan, digest) == inventory
    with pytest.raises(ExportGateError, match="corpus_inventory_mismatch"):
        load_inventory(plan, "f" * 64)
    req = request(sha=digest)
    payloads = batch_payloads(inventory, req, str(source))
    forged = dict(payloads)
    forged["provenance.json"] = b"{}"
    with pytest.raises(ExportGateError, match="corpus_provenance_mismatch"):
        validate_corpus_batch(make_manifest(req, forged), forged, inventory)
    forged = dict(payloads)
    forged["objects/0000"] = b"different"
    with pytest.raises(ExportGateError, match="corpus_inventory_content_mismatch"):
        validate_corpus_batch(make_manifest(req, forged), forged, inventory)
    (message / "body.txt").write_bytes(b"source changed")
    with pytest.raises(ExportGateError, match="corpus_(source_changed|hash_mismatch)"):
        batch_payloads(inventory, req, str(source))


def test_completion_marker_replacement_cannot_omit_new_attachment(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    message = legacy_fixture(tmp_path)
    marker = message / "complete.json"
    original_open = Path.open
    changed = False

    def changing_open(path, *args, **kwargs):
        nonlocal changed
        if path == message / "body.txt" and not changed:
            changed = True
            record = json.loads(marker.read_text())
            (message / "attachment-002-new.txt").write_bytes(b"new synthetic")
            record["attachments"].append(
                {
                    "file": "attachment-002-new.txt",
                    "sha256": hashlib.sha256(b"new synthetic").hexdigest(),
                }
            )
            marker.write_text(json.dumps(record))
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", changing_open)
    with pytest.raises(ExportGateError, match="corpus_source_changed"):
        build_inventory(tmp_path)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX special-file regression")
def test_nonregular_file_rejected_before_open(tmp_path):
    tmp_path.chmod(0o700)
    message = legacy_fixture(tmp_path)
    (message / "body.txt").unlink()
    os.mkfifo(message / "body.txt")
    with pytest.raises(ExportGateError, match="corpus_regular_file_required"):
        build_inventory(tmp_path)


def test_incomplete_messages_reported_not_mistaken_for_no_new_mail(tmp_path):
    tmp_path.chmod(0o700)
    legacy_fixture(tmp_path)
    (tmp_path / ("b" * 64)).mkdir()
    inventory = build_inventory(tmp_path)
    assert inventory.incomplete_messages == 1
    assert len({f.message_id for f in inventory.files}) == 1


def test_old_and_corpus_request_roundtrip_preserves_wire_compatibility():
    req = request()
    assert isinstance(parse_export_request(req.model_dump_json()), CorpusRequest)
    classic = ExportRequest(**req.model_dump(exclude={"inventory_sha256", "batch_index"}))
    manifest = make_manifest(classic, {"a.txt": b"synthetic"})
    assert "inventory_sha256" not in manifest.model_dump_json()
    assert ExportManifest.model_validate_json(manifest.model_dump_json()) == manifest
    assert make_manifest(req, {"a.txt": b"synthetic"}).request.batch_index == 0
