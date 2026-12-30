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


@pytest.mark.parametrize("placement", ["equal", "child", "parent"])
def test_control_and_export_roots_must_be_disjoint_before_any_write(tmp_path, placement):
    cfg = settings(tmp_path)
    if placement == "equal":
        cfg = cfg.model_copy(update={"control_root": cfg.export_root})
    elif placement == "child":
        control = cfg.export_root / "control"
        control.mkdir(mode=0o700)
        cfg = cfg.model_copy(update={"control_root": control})
    else:
        export = cfg.control_root / "export"
        export.mkdir(mode=0o700)
        cfg = cfg.model_copy(update={"export_root": export})
    cfg = cfg.model_copy(update={"worker_binding": cfg.binding_digest})
    before = {str(p): p.read_bytes() for p in cfg.export_root.rglob("*") if p.is_file()}
    client = Client(cfg)
    with pytest.raises(WorkflowError, match="control_export_overlap"):
        run_once(cfg, client, executor)
    assert client.calls == []
    assert before == {str(p): p.read_bytes() for p in cfg.export_root.rglob("*") if p.is_file()}
    assert not (cfg.control_root / ".intake.lock").exists()


def test_sealed_exporter_keeps_approved_bytes_if_original_changes_during_readiness(tmp_path):
    cfg = settings(tmp_path)
    approved = cfg.exporter_script.read_bytes()
    client = Client(cfg)

    def changed(config, client, job, proof):
        config.exporter_script.write_bytes(b"# synthetic replacement during wait")
        sealed = config.control_root / ("sealed-exporter-" + job.run_id.hex + ".ps1")
        assert sealed.read_bytes() == approved
        assert hashlib.sha256(sealed.read_bytes()).hexdigest() == config.exporter_sha256
        executor(config, client, job, proof)

    assert run_once(cfg, client, changed) == {"code": "hourly_export_pending_intake"}


def test_inventory_renews_lease_while_hashing_retained_messages(tmp_path, monkeypatch):
    from pao import hourly_worker

    cfg = settings(tmp_path)
    legacy_fixture(
        cfg.export_root, "b" * 64
    )  # Retained message outside the expected current-profile IDs.
    clock = [0.0]
    monkeypatch.setattr(hourly_worker.time, "monotonic", lambda: clock[0])

    class LeaseClient(Client):
        last_heartbeat = 0.0

        def call(self, action, **fields):
            if action == "heartbeat":
                assert clock[0] - self.last_heartbeat < 120
                self.last_heartbeat = clock[0]
            return super().call(action, **fields)

    client = LeaseClient(cfg)
    real = hourly_worker.build_inventory

    def slow(root, *, progress, **kwargs):
        def observed():
            clock[0] += 30
            progress()

        return real(root, progress=observed, **kwargs)

    monkeypatch.setattr(hourly_worker, "build_inventory", slow)
    assert run_once(cfg, client, executor) == {"code": "hourly_export_pending_intake"}
    assert clock[0] > 120 and client.calls.count("heartbeat") >= 5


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


def test_failure_report_is_run_bound_and_fixed_enum_only(tmp_path):
    from pao.hourly_worker import HourlyJob, read_export_failure

    cfg = settings(tmp_path)
    client = Client(cfg)
    job = HourlyJob.model_validate_json(json.dumps(client.call("poll")["job"])).model_copy(
        update={"state": "collecting", "lease_fence": 1}
    )
    proof = cfg.control_root / "proof.json"
    path = Path(str(proof) + ".failure")
    assert read_export_failure(proof, job) is None
    body = {
        "run_id": str(job.run_id),
        "lease_fence": 1,
        "stage": "export",
        "code": "export_completion_unverified",
    }
    path.write_text(json.dumps(body))
    assert read_export_failure(proof, job).code == "export_completion_unverified"
    path.write_text(json.dumps({**body, "run_id": str(uuid4())}))
    with pytest.raises(WorkflowError, match="scope_mismatch"):
        read_export_failure(proof, job)
    for change in [
        {"code": "synthetic-private-detail"},
        {"raw_error": "synthetic private content"},
    ]:
        path.write_text(json.dumps(body | change))
        with pytest.raises(ValueError):
            read_export_failure(proof, job)


@pytest.mark.skipif(
    __import__("sys").platform != "win32", reason="Windows PowerShell parser/host only"
)
def test_pinned_completion_summary_accepts_suffix_but_not_missing_duplicate_or_failed_marker():
    import os
    import subprocess

    from pao.processes import background_options

    source = Path(__file__).parents[1] / "pao/outlook_hourly.ps1"
    literal = "'" + str(source).replace("'", "''") + "'"
    command = (
        "$e=$null;$t=$null;$ast=[System.Management.Automation.Language.Parser]::ParseFile("
        + literal
        + ",[ref]$t,[ref]$e);"
        + r"""
    if($e.Count){throw 'parse_failed'}
    $node=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-PaoExportFailureCount'},$true)
    . ([scriptblock]::Create($node.Extent.Text))
    $results=@()
    foreach($line in @('Finished. Failures: 0','Finished. Failures: 0.','Finished. Failures: 0. Synthetic explanatory sentence.')) {
        $results+=((Get-PaoExportFailureCount @($line)) -eq 0)
    }
    $results+=((Get-PaoExportFailureCount @('Finished. Failures: 3. Synthetic text.')) -eq 3)
    foreach($lines in @(@('missing marker'),@('prefix Finished. Failures: 0.'),@('Finished. Failures: 0.5'),@('Finished. Failures: 0.','Finished. Failures: 1.'),@("Finished. Failures: 0.`nFinished. Failures: 1."),@('Finished. Failures: 0. Finished. Failures: 1.'),@('Finished. Failures: 0. finished. failures: 2.'))) {
        try { [void](Get-PaoExportFailureCount $lines);$results+=$false } catch {$results+=$true}
    }
    $results | ConvertTo-Json -Compress
    """
    )
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        timeout=30,
        check=True,
        **background_options(),
    )
    assert json.loads(result.stdout) == [True] * 11


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows PowerShell host only")
def test_outlook_missing_rot_uses_one_existing_process_not_a_second_launch():
    import os
    import subprocess

    from pao.processes import background_options

    source = Path(__file__).parents[1] / "pao/outlook_hourly.ps1"
    literal = "'" + str(source).replace("'", "''") + "'"
    command = (
        "$ErrorActionPreference='Stop';$e=$null;$t=$null;$ast=[System.Management.Automation.Language.Parser]::ParseFile("
        + literal
        + ",[ref]$t,[ref]$e);"
        + r"""
    if($e.Count){throw 'parse_failed'}
    $node=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Connect-PaoOutlook'},$true)
    $src=$node.Extent.Text.Replace("[Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application')","(Get-SyntheticRot)")
    if ($src.Contains('Marshal')) {throw 'mock_not_bound'}
    . ([scriptblock]::Create($src))
    function Get-AuthenticodeSignature { [pscustomobject]@{Status='Valid';SignerCertificate=@{Subject='O=Microsoft Corporation'}} }
    function Get-SyntheticRot { throw 'no_rot' }
    $validator=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Test-PaoOutlookRegistration'},$true)
    . ([scriptblock]::Create($validator.Extent.Text))
    $env:PAO_HOURLY_OUTLOOK='C:\Synthetic Office\OUTLOOK.EXE'
    if (-not (Test-PaoOutlookRegistration '"C:\Synthetic Office\OUTLOOK.EXE" /automation')) {throw 'quoted'}
    if (-not (Test-PaoOutlookRegistration 'C:\Synthetic Office\OUTLOOK.EXE')) {throw 'plain'}
    if (Test-PaoOutlookRegistration 'C:\Synthetic Office\OUTLOOK.EXE /other') {throw 'switch'}
    if (Test-PaoOutlookRegistration 'C:\Synthetic Office\OUTLOOK.EXE' 'C:\Other.exe') {throw 'override'}
    function Start-Sleep {}
    function Get-PaoOutlookProcess { if ($script:running) { [pscustomobject]@{Id=$script:pidStub;MainWindowHandle=0} } }
    function Start-Process { $script:launches++; $script:running=$true }
    function Open-PaoOutlookCom { $script:opens++; if ($script:changed) { $script:pidStub++ }; return 'synthetic' }
    function Release-Com {}
    $env:PAO_HOURLY_PROFILE='synthetic'
    $script:pidStub=101; $script:running=$false; $script:launches=0; $script:opens=0
    if ((Connect-PaoOutlook) -ne 'synthetic' -or (Connect-PaoOutlook) -ne 'synthetic') {throw 'attach'}
    if ($script:launches -ne 1 -or $script:opens -ne 2) {throw 'duplicate'}
    $script:changed=$true
    try { Connect-PaoOutlook; throw 'accepted_changed_process' }
    catch { if ($_.Exception.Message -ne 'outlook_start_unavailable') {throw} }
    'passed'
    """
    )
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        timeout=25,
        check=True,
        **background_options(),
    )
    assert result.stdout.strip() == b"passed"
