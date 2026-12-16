"""Synthetic private cleanup trials: binding, retention, source immutability and budgets."""

import hashlib
import json
import os
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.cleanup_trial import (
    TrialError,
    TrialLimits,
    TrialManifest,
    TrialMessage,
    load_manifest,
    run_trial,
    validate_canonical,
)
from pao.corpus import CorpusFile, CorpusInventory
from pao.evidence_cleanup import (
    MAX_BODY_BYTES,
    CanonicalEmail,
    EvidenceSpan,
    HeaderEvidence,
)
from pao.knowledge import Source

BODY = (
    "From: synthetic@example.test\r\nTo: receiver@example.test\r\nDate: 2027-01-30\r\n"
    "Subject: SYNTHETIC_PRIVATE_SENTINEL\r\n\r\n"
    "Corrected price USD 31.75, quantity 420 cases, PO-004812, SKU TEST-750-A.\r\n"
    "Do NOT pay invoice INV-2049 until approval. I will confirm by 2027-02-03.\r\n"
    "> Unknown quote: old price USD 32.50, not 31.75.\r\n"
)


def fixture(tmp_path, *, bodies=None, marker_changes=None, retained=False):
    tmp_path.chmod(0o700)
    archive = tmp_path / "archive"
    archive.mkdir(mode=0o700)
    entries, messages, paths = [], [], {}
    for index, body in enumerate(bodies or [BODY.encode()]):
        message_id = hashlib.sha256(f"synthetic-{index}".encode()).hexdigest()
        attachment = b"synthetic original invoice attachment"
        marker = {
            "schemaVersion": 1,
            "id": message_id,
            "subject": "SYNTHETIC_PRIVATE_SENTINEL",
            "sender": "synthetic@example.test",
            "attachments": [
                {
                    "file": "attachment-001-invoice.pdf",
                    "originalName": 'Original "invoice".pdf',
                    "sha256": hashlib.sha256(attachment).hexdigest(),
                }
            ],
        }
        marker.update(marker_changes or {})
        values = {
            "message.msg": b"synthetic message container",
            "body.txt": body,
            "complete.json": json.dumps(marker).encode(),
            "attachment-001-invoice.pdf": attachment,
        }
        if retained:
            values["attachment-002-retained.pdf"] = b"historical retained attachment"
        sources = []
        for number, (name, content) in enumerate(values.items()):
            archive_id = uuid4()
            object_path = f"objects/{number:04d}"
            path = archive / str(archive_id) / "files" / object_path
            path.parent.mkdir(parents=True, mode=0o700)
            path.write_bytes(content)
            sha = hashlib.sha256(content).hexdigest()
            entries.append(
                CorpusFile(
                    message_id=message_id, name=name, size=len(content), sha256=sha, mtime_ns=1
                )
            )
            sources.append(
                Source(
                    filename=name,
                    sha256=sha,
                    size=len(content),
                    archive_id=archive_id,
                    object_path=object_path,
                )
            )
            paths[(message_id, name)] = path
        messages.append(TrialMessage(message_id=message_id, sources=tuple(sources)))
    inventory = CorpusInventory(
        source_root="/synthetic/enrolled/export", incomplete_messages=0, files=tuple(entries)
    )
    manifest = TrialManifest(
        inventory_sha256=hashlib.sha256(inventory.model_dump_json().encode()).hexdigest(),
        inventory=inventory,
        messages=tuple(messages),
    )
    return manifest, archive, tmp_path / "trial", paths


def report(output):
    return json.loads((output / "report.json").read_text())


def test_full_trial_preserves_originals_reconstructs_and_keeps_every_attachment_link(tmp_path):
    manifest, archive, output, paths = fixture(
        tmp_path, bodies=[BODY.encode(), b"\xef\xbb\xbf" + BODY.encode()]
    )
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths.values()}
    result = run_trial(manifest, archive, output, limits=TrialLimits(max_messages=10))
    assert result["ready"] and result["validated_messages"] == 2
    assert result["attachment_links"] == 2 and result["unique_attachment_documents"] == 1
    assert result["validated_files"] == 8
    assert result["output_bytes"] == sum(
        path.stat().st_size for path in output.rglob("*") if path.is_file()
    )
    for message in manifest.messages:
        saved = json.loads((output / "messages" / (message.message_id + ".json")).read_text())
        canonical = CanonicalEmail.model_validate_json(json.dumps(saved["canonical"]))
        original = paths[(message.message_id, "body.txt")].read_bytes()
        assert canonical.original_text.encode() == original
        assert canonical.original_sha256 == hashlib.sha256(original).hexdigest()
        assert canonical.search_text == canonical.fact_text == canonical.original_text
        assert not canonical.supporting_evidence
        assert saved["validation"]["critical_checks"]
        for check in saved["validation"]["critical_checks"]:
            token = canonical.original_text[check["start"] : check["end"]]
            assert hashlib.sha256(token.encode()).hexdigest() == check["sha256"]
            assert check["coverage"][0]["start"] == check["start"]
            assert check["coverage"][-1]["end"] == check["end"]
        assert saved["completion_metadata"]["subject"] == "SYNTHETIC_PRIVATE_SENTINEL"
        assert len(saved["attachments"]) == 1
        assert saved["attachments"][0]["link"]["original_name"] == 'Original "invoice".pdf'
    assert before == {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths.values()}
    assert report(output)["summary"] == result
    if os.name != "nt":
        assert output.stat().st_mode & 0o077 == 0
        assert all(path.stat().st_mode & 0o077 == 0 for path in output.rglob("*") if path.is_file())


def test_manifest_pin_and_exact_source_membership_are_enforced(tmp_path):
    manifest, _, _, _ = fixture(tmp_path)
    path = tmp_path / "input-manifest.json"
    path.write_bytes(manifest.model_dump_json().encode())
    path.chmod(0o600)
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    assert load_manifest(path, pin) == manifest
    with pytest.raises(TrialError, match="manifest_pin_mismatch"):
        load_manifest(path, "0" * 64)
    data = manifest.model_dump(mode="json")
    data["messages"][0]["sources"][0]["sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="membership_mismatch"):
        TrialManifest.model_validate_json(json.dumps(data))
    data = manifest.model_dump(mode="json")
    data["messages"] = []
    with pytest.raises(ValidationError, match="membership_mismatch"):
        TrialManifest.model_validate_json(json.dumps(data))
    data = manifest.model_dump(mode="json")
    data["messages"].append(data["messages"][0])
    with pytest.raises(ValidationError, match="duplicate_message"):
        TrialManifest.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    "name", ["message.msg", "body.txt", "complete.json", "attachment-001-invoice.pdf"]
)
def test_every_original_byte_stream_is_hashed_before_ready(tmp_path, name):
    manifest, archive, output, paths = fixture(tmp_path)
    path = paths[(manifest.messages[0].message_id, name)]
    original = path.read_bytes()
    path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
    result = run_trial(manifest, archive, output)
    assert not result["ready"] and result["failed_messages"] == 1
    assert report(output)["failures"][0]["code"] == "cleanup_trial_archive_hash_mismatch"
    assert not list((output / "messages").iterdir())


@pytest.mark.parametrize(
    "changes", [{"schemaVersion": True}, {"id": "a" * 64}, {"attachments": None}]
)
def test_bad_completion_metadata_is_partial_not_ready(tmp_path, changes):
    manifest, archive, output, _ = fixture(tmp_path, marker_changes=changes)
    result = run_trial(manifest, archive, output)
    assert (
        not result["ready"]
        and report(output)["failures"][0]["code"] == "cleanup_trial_marker_invalid"
    )


def test_retained_historical_artifact_is_explicit_unsupported_without_invented_link(tmp_path):
    manifest, archive, output, paths = fixture(tmp_path, retained=True)
    before = {path: path.read_bytes() for path in paths.values()}
    result = run_trial(manifest, archive, output)
    assert not result["ready"] and result["attachment_links"] == 0
    assert report(output)["failures"][0]["code"] == "cleanup_trial_historical_artifacts_unsupported"
    assert not list((output / "messages").iterdir())
    pinned = json.loads((output / "input.json").read_text())
    assert len(pinned["manifest"]["messages"][0]["sources"]) == 5
    assert before == {path: path.read_bytes() for path in paths.values()}


def test_declared_attachment_hash_mismatch_cannot_produce_current_delivery(tmp_path):
    attachments = [{"file": "attachment-001-invoice.pdf", "sha256": "0" * 64}]
    manifest, archive, output, _ = fixture(tmp_path, marker_changes={"attachments": attachments})
    result = run_trial(manifest, archive, output)
    assert not result["ready"] and result["attachment_links"] == 0
    assert report(output)["failures"][0]["code"] == "cleanup_trial_attachment_hash_mismatch"


def test_body_limit_and_unknown_encoding_fail_explicitly_without_truncation(tmp_path):
    large = tmp_path / "large"
    large.mkdir(mode=0o700)
    manifest, archive, output, paths = fixture(large, bodies=[b"x" * (MAX_BODY_BYTES + 1)])
    result = run_trial(manifest, archive, output)
    assert not result["ready"] and result["input_bytes"] == 0
    assert report(output)["failures"][0]["code"] == "cleanup_trial_body_limit"
    assert paths[(manifest.messages[0].message_id, "body.txt")].stat().st_size == MAX_BODY_BYTES + 1
    encoded = tmp_path / "encoding"
    encoded.mkdir(mode=0o700)
    manifest, archive, output, _ = fixture(encoded, bodies=[b"\xff\xfeinvalid utf8"])
    assert not run_trial(manifest, archive, output)["ready"]
    assert report(output)["failures"][0]["code"] == "cleanup_trial_body_decode_failed"


def test_nonprefix_header_reordering_is_rejected_even_with_complete_offsets():
    text = "NOT approved.\nSubject: Approved\n"
    cut = text.index("Subject:")
    canonical = CanonicalEmail(
        source_id="a" * 64,
        original_sha256=hashlib.sha256(text.encode()).hexdigest(),
        original_text=text,
        spans=(
            EvidenceSpan(start=0, end=cut, kind="retained"),
            EvidenceSpan(start=cut, end=len(text), kind="header_metadata"),
        ),
        headers=(HeaderEvidence(name="subject", value="Approved", start=cut, end=len(text)),),
        supporting_evidence=(),
    )
    with pytest.raises(TrialError, match="context_order_changed"):
        validate_canonical(canonical, text.encode())


def test_item_budget_partial_state_and_aggregate_progress(tmp_path):
    manifest, archive, output, _ = fixture(tmp_path, bodies=[BODY.encode(), BODY.encode()])
    progress = []
    result = run_trial(
        manifest,
        archive,
        output,
        limits=TrialLimits(max_messages=1),
        progress=progress.append,
        progress_every=1,
    )
    assert (
        not result["ready"]
        and result["validated_messages"] == 1
        and result["unprocessed_messages"] == 1
    )
    assert report(output)["stopped_reason"] == "cleanup_trial_item_budget"
    assert len(progress) == 1 and progress[0]["code"] == "cleanup_trial_progress"
    assert "SYNTHETIC_PRIVATE_SENTINEL" not in json.dumps(progress)


def test_total_output_quota_includes_report_and_stays_exact(tmp_path):
    manifest, archive, output, _ = fixture(tmp_path, bodies=[BODY.encode()] * 5)
    limit = 16384
    result = run_trial(
        manifest, archive, output, limits=TrialLimits(max_messages=10, max_output_bytes=limit)
    )
    actual = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    assert actual == result["output_bytes"] <= limit
    assert report(output)["summary"]["output_bytes"] == actual
    assert not result["ready"]


def test_minimum_output_budget_returns_bounded_partial_audit(tmp_path):
    manifest, archive, output, _ = fixture(tmp_path)
    result = run_trial(manifest, archive, output, limits=TrialLimits(max_output_bytes=8192))
    assert not result["ready"] and result["processed_messages"] == 0
    assert (
        result["output_bytes"]
        == sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
        <= 8192
    )


def test_many_failure_records_stop_inside_total_report_budget(tmp_path):
    manifest, archive, output, paths = fixture(tmp_path, bodies=[b"synthetic"] * 200)
    for message in manifest.messages:
        path = paths[(message.message_id, "message.msg")]
        raw = path.read_bytes()
        path.write_bytes(b"X" + raw[1:])
    input_value = {
        "manifest": manifest.model_dump(mode="json"),
        "archive_root": str(archive),
        "canonical_manifest_sha256": hashlib.sha256(
            manifest.model_dump_json().encode()
        ).hexdigest(),
    }
    input_size = len(json.dumps(input_value, ensure_ascii=True, separators=(",", ":")).encode())
    limit = (input_size * 16 + 14) // 15 + 8192
    result = run_trial(
        manifest, archive, output, limits=TrialLimits(max_messages=500, max_output_bytes=limit)
    )
    assert not result["ready"] and result["failed_messages"] > 0
    assert report(output)["stopped_reason"] == "cleanup_trial_report_budget"
    assert result["unprocessed_messages"] > 0
    assert (
        result["output_bytes"]
        == sum(p.stat().st_size for p in output.rglob("*") if p.is_file())
        <= limit
    )


def test_attempted_file_budget_is_charged_even_when_hash_is_bad(tmp_path):
    manifest, archive, output, paths = fixture(tmp_path, bodies=[BODY.encode(), BODY.encode()])
    for message in manifest.messages:
        path = paths[(message.message_id, "message.msg")]
        value = path.read_bytes()
        path.write_bytes(b"X" + value[1:])
    result = run_trial(manifest, archive, output, limits=TrialLimits(max_files=1, max_messages=10))
    assert not result["ready"] and result["validated_files"] == 0
    assert report(output)["stopped_reason"] == "cleanup_trial_input_budget"
    assert result["input_bytes"] == len(b"synthetic message container")


def test_deadline_stops_before_outputs_claim_readiness(tmp_path, monkeypatch):
    import pao.cleanup_trial as trial

    manifest, archive, output, _ = fixture(tmp_path)
    timer = iter((0.0, 2.0))
    monkeypatch.setattr(trial.time, "monotonic", lambda: next(timer))
    result = run_trial(manifest, archive, output, limits=TrialLimits(deadline_seconds=1))
    assert not result["ready"] and report(output)["stopped_reason"] == "cleanup_trial_deadline"


def test_existing_or_archive_output_is_never_overwritten(tmp_path):
    manifest, archive, output, _ = fixture(tmp_path)
    output.mkdir()
    (output / "preserve.txt").write_bytes(b"synthetic preserve")
    with pytest.raises(TrialError, match="output_invalid"):
        run_trial(manifest, archive, output)
    assert (output / "preserve.txt").read_bytes() == b"synthetic preserve"
    with pytest.raises(TrialError, match="output_invalid"):
        run_trial(manifest, archive, archive / "derived")


def test_source_link_cannot_escape_archive_or_be_read_through_symlink(tmp_path):
    manifest, archive, output, paths = fixture(tmp_path)
    path = paths[(manifest.messages[0].message_id, "message.msg")]
    outside = tmp_path / "outside"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        pytest.skip("Windows symlink privilege unavailable")
    result = run_trial(manifest, archive, output)
    assert not result["ready"] and not list((output / "messages").iterdir())


def test_cli_stdout_is_fixed_aggregate_schema_not_private_content(tmp_path, monkeypatch, capsys):
    import sys

    from pao import cleanup_trial

    manifest, archive, output, _ = fixture(tmp_path)
    path = tmp_path / "pinned.json"
    path.write_text(manifest.model_dump_json())
    path.chmod(0o600)
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "trial",
            "--manifest",
            str(path),
            "--manifest-sha256",
            pin,
            "--archive-root",
            str(archive),
            "--output",
            str(output),
            "--progress-every",
            "1",
        ],
    )
    assert cleanup_trial.main() == 0
    raw = capsys.readouterr().out
    assert "SYNTHETIC_PRIVATE_SENTINEL" not in raw and str(archive) not in raw
    values = [json.loads(line) for line in raw.splitlines()]
    assert values[-1]["ready"]
    assert all(set(value) == set(values[-1]) for value in values)


def test_critical_budget_is_explicit_partial_not_silently_skipped(tmp_path):
    manifest, archive, output, _ = fixture(tmp_path)
    result = run_trial(manifest, archive, output, limits=TrialLimits(max_critical_checks=1))
    assert (
        not result["ready"]
        and report(output)["failures"][0]["code"] == "cleanup_trial_critical_budget"
    )
