"""Synthetic worker/filesystem/protocol tests; never opens Outlook or personal files."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.export_gate import ExportGateError, ExportPolicy, ExportRequest, verify_export
from pao.export_wire import dispatch
from pao.export_worker import WorkerConfig, collect_files, existing_exports, make_manifest, run_once


def config(root):
    return WorkerConfig(
        ssh_alias="synthetic-worker",
        spool_root=str(root),
        exporter_path="unused.ps1",
        exporter_sha256="a" * 64,
        store_name="synthetic-mailbox",
        worker_id="synthetic-worker",
        profile_id="synthetic-profile",
        scope_id="synthetic-inbox",
        days_back=1,
        max_files=100,
        max_bytes=1024 * 1024,
        mode="synthetic",
    )


class FakeClient:
    def __init__(self, cfg, lost_ack=False):
        now = datetime.now(UTC)
        self.policy = ExportPolicy(
            binding=cfg.binding(),
            version=1,
            enabled=True,
            expires_at=now + timedelta(hours=1),
            max_files=100,
            max_bytes=1024 * 1024,
        )
        self.request = ExportRequest(
            job_id=uuid4(),
            batch_id=uuid4(),
            binding=cfg.binding(),
            policy_version=1,
            lease_fence=1,
            deadline=now + timedelta(minutes=30),
        )
        self.accepted = None
        self.claims = 0
        self.accepts = 0
        self.lost_ack = lost_ack

    def call(self, data):
        if data["action"] == "claim":
            self.claims += 1
            return {"request": self.request.model_dump(mode="json")}
        if data["action"] == "receipt":
            return {"receipt": self.accepted}
        if data["action"] == "accept":
            import base64

            from pao.export_gate import ExportManifest

            self.accepts += 1
            manifest = ExportManifest.model_validate_json(
                __import__("json").dumps(data["manifest"])
            )
            payloads = {k: base64.b64decode(v) for k, v in data["payloads"].items()}
            proof = verify_export(
                manifest,
                payloads,
                expected_request=self.request,
                policy=self.policy,
                current_fence=1,
                now=datetime.now(UTC),
            )
            self.accepted = {
                **proof.model_dump(mode="json"),
                "archive_id": str(self.request.batch_id),
            }
            if self.lost_ack:
                raise ExportGateError("synthetic_lost_ack")
            return {"receipt": self.accepted}
        raise AssertionError("Unexpected action")


def test_synthetic_worker_accepted_and_preserves_spool(tmp_path):
    tmp_path.chmod(0o700)
    cfg = config(tmp_path)
    client = FakeClient(cfg)
    result = run_once(cfg, client)
    assert result["code"] == "export_archive_verified"
    assert (tmp_path / str(client.request.batch_id) / "export/synthetic.txt").is_file()
    assert not (tmp_path / "pending.json").exists()
    assert len(list(tmp_path.glob("ack-*.json"))) == 1


def test_lost_ack_restart_reconciles_without_claim_or_export(tmp_path):
    tmp_path.chmod(0o700)
    cfg = config(tmp_path)
    client = FakeClient(cfg, lost_ack=True)
    with pytest.raises(ExportGateError, match="synthetic_lost_ack"):
        run_once(cfg, client)
    assert (tmp_path / "pending.json").exists()
    assert run_once(cfg, client)["code"] == "export_receipt_reconciled"
    assert client.claims == client.accepts == 1


def test_missing_receipt_stops_without_replay(tmp_path):
    tmp_path.chmod(0o700)
    cfg = config(tmp_path)
    client = FakeClient(cfg, lost_ack=True)
    with pytest.raises(ExportGateError):
        run_once(cfg, client)
    client.accepted = None
    with pytest.raises(ExportGateError, match="export_reconciliation_required"):
        run_once(cfg, client)
    assert client.claims == client.accepts == 1


def test_changed_private_configuration_rejected_before_export(tmp_path):
    tmp_path.chmod(0o700)
    cfg = config(tmp_path)
    client = FakeClient(cfg)
    changed = cfg.model_copy(update={"days_back": 2})
    with pytest.raises(ExportGateError, match="export_binding_mismatch"):
        run_once(changed, client)
    assert not list(tmp_path.glob("*/export"))


def test_opaque_names_preserve_unicode_provenance(tmp_path):
    (tmp_path / "synthetic-ñ.txt").write_bytes(b"synthetic")
    payloads = collect_files(tmp_path, config(tmp_path))
    assert payloads["objects/00000000"] == b"synthetic"
    import json

    assert json.loads(payloads["provenance.json"])["objects/00000000"] == "synthetic-ñ.txt"


def test_collection_rejects_byte_and_file_quotas(tmp_path):
    (tmp_path / "fixture").write_bytes(b"synthetic")
    for change in ({"max_bytes": 2}, {"max_files": 1}):
        with pytest.raises(ExportGateError, match="export_quota_exceeded"):
            collect_files(tmp_path, config(tmp_path).model_copy(update=change))


def test_collection_rejects_links(tmp_path):
    target = tmp_path / "fixture"
    target.write_bytes(b"synthetic")
    try:
        (tmp_path / "link").symlink_to(target)
    except OSError:
        pytest.skip("Windows symlink privilege unavailable; Linux CI enforces link test")
    with pytest.raises(ExportGateError, match="export_link_rejected"):
        collect_files(tmp_path, config(tmp_path))


@pytest.mark.parametrize("alias", ["-oProxyCommand=bad", "name;bad", "host/path"])
def test_no_shell_alias_injection(tmp_path, alias):
    with pytest.raises(ValidationError):
        WorkerConfig(**{**config(tmp_path).model_dump(), "ssh_alias": alias})


@pytest.mark.parametrize(
    "data",
    [
        {"action": "init"},
        {"action": "queue"},
        {"action": "cancel"},
        {"action": "claim", "worker_id": "other"},
        {"action": "shell", "command": "anything"},
        [],
    ],
)
def test_wire_cannot_administer_or_expand_authority(data):
    with pytest.raises(ExportGateError, match="export_protocol_invalid"):
        dispatch(None, None, data)


def test_manifest_digests_change_with_bytes(tmp_path):
    client = FakeClient(config(tmp_path))
    a = make_manifest(client.request, {"a": b"one"})
    b = make_manifest(client.request, {"a": b"two"})
    assert (
        hashlib.sha256(a.model_dump_json().encode()).digest()
        != hashlib.sha256(b.model_dump_json().encode()).digest()
    )


def test_packaged_adapter_exists_and_has_no_explicit_send_calls():
    from importlib.resources import files

    adapter = files("pao").joinpath("outlook_snapshot.ps1").read_text()
    assert "DownloadState" in adapter
    assert "local_snapshot_only" in adapter
    assert ".SendAndReceive(" not in adapter
    assert ".Start(" not in adapter


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows junction regression")
def test_windows_junction_rejected(tmp_path):
    import os
    import subprocess

    target = tmp_path / "target"
    target.mkdir()
    (target / "synthetic.txt").write_bytes(b"synthetic")
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "New-Item -ItemType Junction -Path $env:PAO_TEST_LINK -Target $env:PAO_TEST_TARGET | Out-Null",
        ],
        env={
            **os.environ,
            "PAO_TEST_LINK": str(tmp_path / "junction"),
            "PAO_TEST_TARGET": str(target),
        },
        check=True,
        capture_output=True,
    )
    with pytest.raises(ExportGateError, match="export_link_rejected"):
        collect_files(tmp_path, config(tmp_path))


def legacy_fixture(source, identity="a" * 64):
    import json

    directory = source / identity
    directory.mkdir()
    (directory / "message.msg").write_bytes(b"synthetic original")
    (directory / "body.txt").write_bytes(b"synthetic body")
    (directory / "attachment-001-fixture.txt").write_bytes(b"synthetic attachment")
    record = {
        "schemaVersion": 1,
        "id": identity,
        "attachments": [
            {
                "file": "attachment-001-fixture.txt",
                "sha256": hashlib.sha256(b"synthetic attachment").hexdigest(),
            }
        ],
    }
    (directory / "complete.json").write_text(json.dumps(record))
    return directory


def test_existing_exports_trial_does_not_write_or_redownload(tmp_path):
    import json

    source, spool = tmp_path / "existing", tmp_path / "control"
    source.mkdir(mode=0o700)
    spool.mkdir(mode=0o700)
    legacy_fixture(source)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    cfg = config(spool).model_copy(
        update={"mode": "existing_exports", "export_source": str(source)}
    )
    client = FakeClient(cfg)
    assert run_once(cfg, client)["code"] == "export_archive_verified"
    after = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    assert after == before
    assert not list(spool.glob("*/export"))
    provenance = json.loads(existing_exports(cfg)["provenance.json"])
    assert provenance["coverage"] == "existing_export_subset"
    assert provenance["selected_messages"] == 1


def test_existing_exports_only_bounded_complete_messages(tmp_path):
    import json
    import os

    source, spool = tmp_path / "existing", tmp_path / "control"
    source.mkdir(mode=0o700)
    spool.mkdir(mode=0o700)
    first = legacy_fixture(source, "a" * 64)
    latest = legacy_fixture(source, "b" * 64)
    (source / ("c" * 64)).mkdir()  # incomplete message not imported
    os.utime(first / "complete.json", (10, 10))
    os.utime(latest / "complete.json", (20, 20))
    cfg = config(spool).model_copy(
        update={"mode": "existing_exports", "export_source": str(source)}
    )
    mapping = json.loads(existing_exports(cfg)["provenance.json"])["files"]
    assert all(value.startswith("b" * 64) for value in mapping.values())
    with pytest.raises(ExportGateError, match="export_quota_exceeded"):
        existing_exports(cfg.model_copy(update={"max_bytes": 1}))


def test_existing_corrupt_attachment_and_path_escape_rejected(tmp_path):
    import json

    source, spool = tmp_path / "existing", tmp_path / "control"
    source.mkdir(mode=0o700)
    spool.mkdir(mode=0o700)
    directory = legacy_fixture(source)
    cfg = config(spool).model_copy(
        update={"mode": "existing_exports", "export_source": str(source)}
    )
    (directory / "attachment-001-fixture.txt").write_bytes(b"corrupted")
    with pytest.raises(ExportGateError, match="export_hash_mismatch"):
        existing_exports(cfg)
    marker = directory / "complete.json"
    record = json.loads(marker.read_text())
    record["attachments"][0]["file"] = "../outside"
    marker.write_text(json.dumps(record))
    with pytest.raises(ExportGateError, match="export_metadata_invalid"):
        existing_exports(cfg)


def test_existing_source_cannot_be_control_spool(tmp_path):
    tmp_path.chmod(0o700)
    cfg = config(tmp_path).model_copy(update={"export_source": str(tmp_path)})
    with pytest.raises(ExportGateError, match="export_source_spool_overlap"):
        existing_exports(cfg)


def test_wire_loads_revoked_policy_after_delayed_stdin(monkeypatch, tmp_path, capsys):
    import sys
    from types import SimpleNamespace

    from pao import export_wire

    state = {"enabled": True}
    events = []

    class Input:
        def read(self, size):
            events.append("input")
            state["enabled"] = False  # owner revokes while SSH peer delays sending a request
            return b'{"action":"claim"}'

    class Store:
        def claim(self, policy):
            if not policy.enabled:
                raise ExportGateError("export_not_authorized")

    def load(path):
        events.append("policy")
        return Store(), SimpleNamespace(enabled=state["enabled"])

    monkeypatch.setattr(export_wire, "load_server", load)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=Input()))
    monkeypatch.setattr(sys, "argv", ["wire", "--settings", str(tmp_path / "unused"), "wire"])
    assert export_wire.main() == 1
    assert events == ["input", "policy"]
    assert capsys.readouterr().out == '{"code":"export_request_rejected"}'


def test_recovered_publication_syncs_root_before_return(monkeypatch, tmp_path):
    from pao import export_store

    tmp_path.chmod(0o700)
    client = FakeClient(config(tmp_path))
    payloads = {"original.msg": b"synthetic original"}
    manifest = make_manifest(client.request, payloads)
    root_syncs = 0
    original_sync = export_store.sync_directory

    def interrupted_sync(path):
        nonlocal root_syncs
        if path == tmp_path:
            root_syncs += 1
            if root_syncs == 1:
                raise OSError("synthetic interruption after rename")
        original_sync(path)

    monkeypatch.setattr(export_store, "sync_directory", interrupted_sync)
    with pytest.raises(OSError, match="synthetic interruption"):
        export_store.publish(tmp_path, manifest, payloads)
    assert (tmp_path / str(client.request.batch_id)).is_dir()
    export_store.publish(tmp_path, manifest, payloads)
    assert root_syncs == 2
