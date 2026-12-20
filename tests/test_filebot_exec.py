import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao.agent_contracts import AgentProfile, TriageDocument
from pao.filebot_contracts import FilebotHandoff, WorkflowError, fingerprint
from pao.filebot_exec import DISABLED, VERSION, ExecSettings, arguments, run_once, validate_events
from pao.filebot_ledger import binding, project
from tests.test_filebot_contracts import source


def private(path, data):
    path.write_text(data, encoding="utf-8")
    path.chmod(0o600)
    return path


def fixture(tmp_path):
    root = tmp_path / "jobs"
    audit = tmp_path / "audit"
    root.mkdir(mode=0o700)
    audit.mkdir(mode=0o700)
    exe = private(tmp_path / "codex.exe", "synthetic pinned executable")
    role = private(tmp_path / "role.md", "Synthetic Filebot role")
    ledger = private(
        audit / "ledger.json", json.dumps({"bySha256": {}, "observedRemoteAttachments": {}})
    )
    settings = ExecSettings(
        codex_executable=str(exe),
        executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
        job_root=str(root),
        ledger_file=str(ledger),
        role_file=str(role),
        ssh_alias="synthetic-worker",
        worker_binding="a" * 64,
        policy_sha256="b" * 64,
        execute_enabled=True,
    )
    profile = AgentProfile(
        transport="codex_exec",
        revision=1,
        workspace_uri=root.as_uri(),
        role_sha256=hashlib.sha256(role.read_bytes()).hexdigest(),
        host_config_sha256=settings.execution_digest,
        ledger_binding=binding(ledger),
        permission_policy_sha256=fingerprint([]),
    )
    run = uuid4()
    item = source()
    h = FilebotHandoff(
        run_id=run,
        turn_id=uuid4(),
        policy_sha256=settings.policy_sha256,
        session_uri=profile.session_uri(uuid4(), run),
        agent_profile=profile,
        sources=(item,),
        source_outcomes={"outlook": "archive_verified"},
        documents=(
            TriageDocument(
                notice_id="c" * 64,
                message_id="d" * 64,
                source_ref=item.reference_id,
                source_sha256=item.content_sha256,
                text="Synthetic receipt needs review.",
                truncated=False,
            ),
        ),
    )
    summary = {
        "run_id": str(run),
        "handoff_sha256": h.digest,
        "items": [],
        "duplicates_skipped": 0,
        "ledger_reused": True,
        "external_replies_sent": False,
        "inventory_upload_recorded": False,
        "owner_review_required": True,
    }
    return settings, h, summary


def events(summary):
    return [
        {"type": "thread.started", "thread_id": "synthetic-thread"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(summary)}},
        {"type": "turn.completed"},
    ]


def metadata(argv, **kwargs):
    data = (
        b"[]"
        if "mcp" in argv
        else b"Logged in using ChatGPT"
        if "login" in argv
        else "\n".join(f"{name} stable false" for name in DISABLED).encode()
        if "features" in argv
        else VERSION.encode()
    )
    return SimpleNamespace(stdout=data, stderr=b"", returncode=0)


class Wire:
    def __init__(self, handoff):
        self.h = handoff
        self.calls = []
        self.fail_summary = False

    def call(self, action, **fields):
        self.calls.append(action)
        if action == "pending":
            return {
                "handoff": self.h.model_dump(mode="json"),
                "handoff_sha256": self.h.digest,
                "dispatch_enabled": True,
                "agent_state": "not_requested",
                "state": "pending",
            }
        if action == "summary" and self.fail_summary:
            raise WorkflowError("synthetic_lost_summary_reply")
        if action == "ack":
            assert len(fields["ledger_snapshot_sha256"]) == 64
        return {
            "code": {
                "agent_begin": "agent_create_permitted",
                "agent_ready": "agent_ready_recorded",
                "begin": "dispatch_permitted",
                "ack": "handoff_acknowledged",
                "summary": "summary_received",
            }[action]
        }


def test_packet_only_arguments_have_no_bypass_or_user_configuration(tmp_path):
    settings, h, _ = fixture(tmp_path)
    args = arguments(settings, Path(settings.job_root) / str(h.run_id))
    assert "--ignore-user-config" in args and "--ephemeral" in args and "--no-daemon" in args
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert all(args[args.index(feature) - 1] == "--disable" for feature in DISABLED)
    assert not any("dangerously" in arg for arg in args)
    assert 'web_search="disabled"' in args and args[-1] == "-"
    assert "transport" not in h.agent_profile.model_copy(update={"transport": "ahp"}).model_dump()


@pytest.mark.parametrize(
    "tool", ["command_execution", "mcp_tool_call", "web_search", "file_change", "collab_tool_call"]
)
def test_tool_activity_is_never_a_valid_readonly_result(tmp_path, tool):
    _, _, result = fixture(tmp_path)
    trace = events(result)
    trace.insert(2, {"type": "item.completed", "item": {"type": tool}})
    path = private(tmp_path / "events.jsonl", "\n".join(map(json.dumps, trace)))
    with pytest.raises(WorkflowError, match="tool_activity_refused"):
        validate_events(path)


def test_fresh_process_is_fenced_before_start_and_never_replayed(tmp_path, monkeypatch):
    settings, h, summary = fixture(tmp_path)
    wire = Wire(h)
    wire.fail_summary = True
    children = []
    monkeypatch.setattr(
        "pao.filebot_exec.subprocess.run",
        metadata,
    )

    class Child:
        returncode = 0

        def __init__(self, args, **kwargs):
            assert wire.calls == ["pending", "agent_begin", "agent_ready", "begin"]
            assert not isinstance(kwargs["stdin"], int)
            prompt = kwargs["stdin"].read().decode()
            assert "Synthetic receipt" in prompt and settings.ledger_file not in prompt
            assert h.agent_profile.workspace_uri not in prompt
            assert (
                "OPENAI_API_KEY" not in kwargs["env"]
                and "AWS_SECRET_ACCESS_KEY" not in kwargs["env"]
            )
            children.append(self)
            Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(summary))
            kwargs["stdout"].write(("\n".join(map(json.dumps, events(summary)))).encode())

        def poll(self):
            return 0

    monkeypatch.setattr("pao.filebot_exec.subprocess.Popen", Child)
    with pytest.raises(WorkflowError, match="lost_summary_reply"):
        run_once(settings, wire)
    with pytest.raises(WorkflowError, match="reconciliation_required"):
        run_once(settings, wire)
    assert len(children) == 1


def test_existing_ledger_projection_is_read_only_and_never_claims_current_remote_verification(
    tmp_path,
):
    settings, h, _ = fixture(tmp_path)
    path = Path(settings.ledger_file)
    sha = h.sources[0].content_sha256
    private(
        path,
        json.dumps(
            {
                "bySha256": {
                    sha: {
                        "sha256": sha,
                        "cardId": "synthetic-card",
                        "attachmentId": "synthetic-attachment",
                    }
                },
                "observedRemoteAttachments": {
                    "synthetic-attachment": {
                        "id": "synthetic-attachment",
                        "isUpload": True,
                        "isMalicious": False,
                    }
                },
            }
        ),
    )
    before = path.read_bytes()
    result = project(path, [sha], h.agent_profile.ledger_binding)
    assert result["entries"][sha] == {
        "previous_upload_recorded": True,
        "remote_observation_recorded": True,
        "current_remote_verified": False,
    }
    assert path.read_bytes() == before
    with pytest.raises(WorkflowError, match="binding_mismatch"):
        project(path, [sha], "0" * 64)


def test_changed_integration_inventory_and_forced_features_fail_closed(tmp_path, monkeypatch):
    from pao.filebot_exec import configured_mcp, verify_features

    settings, _, _ = fixture(tmp_path)
    monkeypatch.setattr(
        "pao.filebot_exec.subprocess.run",
        lambda *a, **k: SimpleNamespace(
            stdout=json.dumps(
                [{"name": "synthetic-extra", "transport": {"type": "unknown-transport"}}]
            ).encode()
        ),
    )
    with pytest.raises(WorkflowError, match="transport_unreviewed"):
        configured_mcp(settings)
    monkeypatch.setattr(
        "pao.filebot_exec.subprocess.run",
        lambda *a, **k: SimpleNamespace(stdout=b"shell_tool stable true"),
    )
    with pytest.raises(WorkflowError, match="configuration_unverified"):
        verify_features(settings)


def test_inert_mcp_definitions_do_not_reuse_transport_credentials(tmp_path):
    settings, _, _ = fixture(tmp_path)
    settings = settings.model_copy(
        update={"disabled_mcp_servers": (("synthetic_stdio", "stdio"), ("synthetic_http", "http"))}
    )
    args = arguments(settings, Path(settings.job_root) / "synthetic")
    assert "mcp_servers.synthetic_stdio.enabled=false" in args
    assert 'mcp_servers.synthetic_stdio.command="pao-disabled-mcp"' in args
    assert "mcp_servers.synthetic_http.enabled=false" in args
    assert 'mcp_servers.synthetic_http.url="https://127.0.0.1:9/pao-disabled"' in args
    assert "project_doc_max_bytes=0" in args


def test_native_fixture_preparer_refuses_non_disposable_database_before_state_changes(tmp_path):
    from scripts.prepare_filebot_native_trial import create

    dsn = private(
        tmp_path / "database-url", "postgresql://synthetic:example@127.0.0.1/production_not_a_test"
    )
    root = tmp_path / "must-not-be-created"
    with pytest.raises(ValueError, match="explicit_disposable_database_required"):
        create(root, dsn, tmp_path / "unused-enrollment.json")
    assert not root.exists()


def test_pinned_native_sized_executable_is_stream_hashed_without_read_bytes(tmp_path, monkeypatch):
    from pao.filebot_exec import verify_executable

    settings, _, _ = fixture(tmp_path)
    exe = Path(settings.codex_executable)
    original_stat = Path.stat

    def native_stat(path, *args, **kwargs):
        actual = original_stat(path, *args, **kwargs)
        if path == exe:
            # Real CLI0.162.1 Windows binary measured318MiB; no giant fixture allocation.
            return SimpleNamespace(st_size=318 * 1024**2, st_mode=actual.st_mode)
        return actual

    monkeypatch.setattr(Path, "stat", native_stat)
    monkeypatch.setattr(Path, "read_bytes", lambda _: pytest.fail("must stream binary hashing"))
    assert verify_executable(settings) == exe
    with exe.open("ab") as f:
        f.write(b"changed")
    with pytest.raises(WorkflowError, match="executable_changed"):
        verify_executable(settings)


def test_existing_operational_git_ledger_is_read_only_but_pao_source_is_refused(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir(mode=0o700)
    (legacy / ".git").mkdir()
    audit = legacy / "audit"
    audit.mkdir(mode=0o700)
    ledger = private(
        audit / "ledger.json", json.dumps({"bySha256": {}, "observedRemoteAttachments": {}})
    )
    before = ledger.read_bytes()
    assert project(ledger, [], binding(ledger))["entries"] == {}
    assert ledger.read_bytes() == before
    (legacy / "PROJECT_SCOPE.md").write_text("Synthetic PAO checkout marker")
    (legacy / "pao").mkdir()
    with pytest.raises(WorkflowError, match="ledger_in_pao_source"):
        project(ledger, [], binding(ledger))
