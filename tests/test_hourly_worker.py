"""Synthetic job and exporter fixtures only; never starts Outlook or reads personal mail."""

import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from pao.filebot_contracts import WorkflowError
from pao.hourly_worker import HourlySettings, run_once
from tests.test_export_worker import legacy_fixture


def settings(tmp_path):
    control = tmp_path / "control"
    export = tmp_path / "export"
    control.mkdir(mode=0o700)
    export.mkdir(mode=0o700)
    legacy_fixture(export)
    script = tmp_path / "export.ps1"
    script.write_bytes(b"# synthetic exporter")
    outlook = tmp_path / "outlook.exe"
    outlook.write_bytes(b"synthetic binary; never executed")
    adapter = Path(__file__).parents[1] / "pao/outlook_hourly.ps1"
    result = HourlySettings(
        control_root=control,
        export_root=export,
        exporter_script=script,
        outlook_executable=outlook,
        exporter_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
        adapter_sha256=hashlib.sha256(adapter.read_bytes()).hexdigest(),
        ssh_alias="synthetic-worker",
        policy_sha256="a" * 64,
        worker_binding="b" * 64,
        profile_name="synthetic-profile",
        store_name="synthetic-store",
        execute_enabled=True,
    )
    return result.model_copy(update={"worker_binding": result.binding_digest})


class Client:
    def __init__(self, config, *, lost_claim=False):
        self.calls = []
        self.id = str(uuid4())
        self.policy = config.policy_sha256
        self.lost_claim = lost_claim
        self.config = config

    def call(self, action, **fields):
        self.calls.append(action)
        if action == "poll":
            return {
                "code": "automation_job",
                "job": {
                    "run_id": self.id,
                    "state": "queued",
                    "lease_fence": 0,
                    "kind": "outlook_filebot_hourly",
                    "policy_sha256": self.policy,
                    "min_sync_seconds": self.config.sync_seconds,
                    "sync_timeout_seconds": self.config.readiness_timeout,
                    "export_timeout_seconds": self.config.process_timeout,
                },
            }
        if action == "claim":
            if self.lost_claim:
                raise OSError("synthetic transport uncertainty")
            return {"code": "automation_claimed", "run_id": self.id, "lease_fence": 1}
        if action == "heartbeat":
            return {"code": "automation_heartbeat"}
        raise AssertionError("Unexpected operation")


def executor(config, client, job, proof):
    proof.write_text(
        json.dumps(
            {
                "run_id": str(job.run_id),
                "lease_fence": job.lease_fence,
                "export_success": True,
                "profile_verified": True,
                "download_coverage": True,
                "observed_seconds": 70,
                "local_snapshot_sha256": "d" * 64,
                "coverage": "downloaded_local_allmail_snapshot",
                "message_ids": ["a" * 64],
            }
        )
    )


def test_export_is_once_and_never_called_archived_or_filed(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)
    assert run_once(cfg, client, executor) == {"code": "hourly_export_pending_intake"}
    calls = list(client.calls)
    assert run_once(cfg, client, executor) == {"code": "hourly_export_pending_intake"}
    assert client.calls == calls
    saved = json.loads((cfg.control_root / "hourly-pending.json").read_text())
    assert saved["state"] == "exported" and len(saved["proof_sha256"]) == 64


def test_persisted_export_inventory_cannot_be_replaced_on_resume(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)
    run_once(cfg, client, executor)
    inventory = next(cfg.control_root.glob("export-inventory-*.json"))
    inventory.write_bytes(b"{}")
    with pytest.raises(WorkflowError, match="pending_proof_changed"):
        run_once(cfg, client, lambda *_: pytest.fail("No repeated export"))
    assert client.calls.count("claim") == 1


def test_lost_claim_response_cannot_repeat_claim_or_export(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg, lost_claim=True)
    with pytest.raises(OSError):
        run_once(cfg, client, lambda *_: pytest.fail("Export after lost claim"))
    assert run_once(cfg, client, executor) == {"code": "hourly_reconciliation_required"}
    assert client.calls == ["poll", "claim"]


def test_export_exception_is_uncertain_not_replayed(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)

    def failed(*_):
        raise RuntimeError("synthetic interrupted export")

    with pytest.raises(RuntimeError):
        run_once(cfg, client, failed)
    assert run_once(cfg, client, executor) == {"code": "hourly_reconciliation_required"}
    assert client.calls.count("claim") == 1


def test_disabled_and_changed_pins_cannot_execute(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)
    assert run_once(cfg.model_copy(update={"execute_enabled": False}), client, executor) == {
        "code": "hourly_execution_disabled"
    }
    assert client.calls == []
    cfg.exporter_script.write_bytes(b"# modified synthetic exporter")
    with pytest.raises(WorkflowError, match="script_changed"):
        run_once(cfg, client, executor)
    assert client.calls == []


def test_missing_expected_complete_message_prevents_export_proof_acceptance(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)

    def wrong(config, client, job, proof):
        executor(config, client, job, proof)
        body = json.loads(proof.read_text())
        body["message_ids"] = ["b" * 64]
        proof.write_text(json.dumps(body))

    with pytest.raises(WorkflowError, match="membership_incomplete"):
        run_once(cfg, client, wrong)
    assert run_once(cfg, client, executor) == {"code": "hourly_reconciliation_required"}


def test_unexpected_job_kind_never_claims_or_executes(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)

    def bad(action, **fields):
        assert action == "poll"
        return {
            "code": "automation_job",
            "job": {
                "run_id": client.id,
                "state": "queued",
                "lease_fence": 0,
                "kind": "arbitrary_command",
                "policy_sha256": cfg.policy_sha256,
            },
        }

    client.call = bad
    with pytest.raises(ValueError):
        run_once(cfg, client, executor)
    assert not (cfg.control_root / "hourly-pending.json").exists()


def test_locked_session_waits_without_contacting_orin(tmp_path, monkeypatch):
    from pao import hourly_worker

    cfg = settings(tmp_path)
    client = Client(cfg)
    monkeypatch.setattr(hourly_worker, "interactive_available", lambda: False)
    assert run_once(cfg, client) == {"code": "hourly_waiting_user_session"}
    assert client.calls == []


def test_server_granted_budget_is_enforced_before_claim(tmp_path):
    cfg = settings(tmp_path)
    client = Client(cfg)
    original = client.call

    def restricted(action, **fields):
        packet = original(action, **fields)
        if action == "poll":
            packet["job"]["min_sync_seconds"] = 120
        return packet

    client.call = restricted
    with pytest.raises(WorkflowError, match="granted_budget_mismatch"):
        run_once(cfg, client, executor)
    assert client.calls == ["poll"]


def test_readiness_deadline_kills_only_worker_child(tmp_path, monkeypatch):
    from pao import hourly_worker

    cfg = settings(tmp_path)
    client = Client(cfg)
    job = hourly_worker.HourlyJob(
        run_id=UUID(client.id),
        state="collecting",
        lease_fence=1,
        kind="outlook_filebot_hourly",
        policy_sha256=cfg.policy_sha256,
        min_sync_seconds=cfg.sync_seconds,
        sync_timeout_seconds=cfg.readiness_timeout,
        export_timeout_seconds=cfg.process_timeout,
    )

    class Process:
        stopped = False
        returncode = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def poll(self):
            return 0 if self.stopped else None

        def terminate(self):
            self.stopped = True

        def wait(self, timeout):
            return 0

    process = Process()
    monkeypatch.setattr(hourly_worker.sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(hourly_worker.subprocess, "Popen", lambda *args, **kwargs: process)
    times = iter([0, 0, 0, 601])
    monkeypatch.setattr(hourly_worker.time, "monotonic", lambda: next(times))
    with pytest.raises(WorkflowError, match="readiness_timeout"):
        hourly_worker.execute_export(cfg, client, job, cfg.control_root / "proof.json")
    assert process.stopped
