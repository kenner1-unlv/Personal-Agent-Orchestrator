"""Synthetic trusted-policy/protocol boundaries; no live files, SSH, models or credentials."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from pao.intake_models import IntakeError
from pao.intake_wire import dispatch, load_intake
from pao.intake_worker import follow_rag
from pao.rag_bridge import RagBoundaryError, RagPolicy, _metadata, authorizer, run_action
from tests.test_intake import grant, settings


def setup(tmp_path, *, enabled=True):
    tmp_path.chmod(0o700)
    source, control, archive, root = (
        tmp_path / name for name in ("source", "control", "archive", "processing")
    )
    for directory in (source, control, archive, root):
        directory.mkdir(mode=0o700)
    cfg = settings(source, control)
    current = [grant(cfg, enabled=True)]
    policy = RagPolicy(scope_id=cfg.grant_id, root=str(root), enabled=enabled)
    path = tmp_path / "processing.json"
    write_policy(path, policy)
    store = SimpleNamespace(
        dsn="synthetic-only",
        archive=archive,
        grant=lambda: current[0],
        checkpoint=lambda: {"snapshot_sha256": "a" * 64},
    )
    return cfg, store, path, policy, current


def write_policy(path, policy):
    path.write_text(policy.model_dump_json(), encoding="utf-8")
    path.chmod(0o600)


def test_processing_is_default_off_and_missing_policy_does_no_work(tmp_path):
    _, store, path, policy, _ = setup(tmp_path, enabled=False)
    assert not RagPolicy(scope_id=policy.scope_id, root=policy.root).enabled
    for selected in (None, path):
        assert run_action(store, selected, process=True) == {
            "code": "rag_disabled",
            "enabled": False,
            "current": False,
        }


def test_authorization_reloads_revocation_and_resource_change(tmp_path):
    _, store, path, policy, _ = setup(tmp_path)
    _, check = authorizer(store, path)
    write_policy(path, policy.model_copy(update={"enabled": False}))
    with pytest.raises(RagBoundaryError, match="rag_not_authorized"):
        check()
    write_policy(path, policy.model_copy(update={"max_messages": 32}))
    with pytest.raises(RagBoundaryError, match="rag_policy_changed"):
        check()


def test_grant_revocation_and_root_overlap_fail_closed(tmp_path):
    _, store, path, policy, current = setup(tmp_path)
    _, check = authorizer(store, path)
    current[0] = current[0].model_copy(update={"enabled": False})
    with pytest.raises(RagBoundaryError, match="rag_not_authorized"):
        check()
    current[0] = current[0].model_copy(update={"enabled": True})
    write_policy(path, policy.model_copy(update={"root": str(store.archive)}))
    assert run_action(store, path, process=True)["current"] is False


def test_step_uses_fixed_policy_limits_and_current_state_not_processor_claim(tmp_path, monkeypatch):
    _, store, path, policy, _ = setup(tmp_path)
    calls = []

    class Views:
        def __init__(self, dsn):
            assert dsn == "synthetic-only"

        def stats(self, scope, *, expected_snapshot_sha):
            assert scope == policy.scope_id and expected_snapshot_sha == "a" * 64
            return {
                "state": "pending",
                "expected_messages": 2,
                "bound_messages": 1,
                "body": "SYNTHETIC_DO_NOT_EMIT",
            }

    def process(*args, **kwargs):
        kwargs["authorize"]()
        calls.append(kwargs)
        return {"state": "current", "body": "SYNTHETIC_DO_NOT_EMIT", "registered_messages": 1}

    monkeypatch.setattr("pao.rag_views.ViewStore", Views)
    monkeypatch.setattr("pao.rag_process.process_latest", process)
    result = run_action(store, path, process=True)
    assert result["code"] == "rag_pending" and not result["current"]
    assert calls[0]["max_messages"] == 64 and calls[0]["deadline_seconds"] == 90
    assert calls[0]["max_input_bytes"] == 128 * 1024**2
    assert "SYNTHETIC_DO_NOT_EMIT" not in json.dumps(result)


def test_protocol_never_accepts_worker_paths_or_enables_missing_policy(tmp_path):
    cfg, store, _, _, _ = setup(tmp_path)
    data = {"action": "rag_step", "identity": cfg.identity()}
    assert dispatch(store, data)["code"] == "rag_disabled"
    for extra in ({"settings": "untrusted"}, {"snapshot_sha256": "f" * 64}, {"enabled": True}):
        with pytest.raises(IntakeError, match="intake_protocol_invalid"):
            dispatch(store, data | extra)


def test_optional_server_policy_does_not_change_existing_enrollment_digest(tmp_path):
    cfg, store, path, _, current = setup(tmp_path)
    before = cfg.configuration_sha256()
    database = tmp_path / "database-reference"
    database.write_text("synthetic-not-a-live-connection")
    database.chmod(0o600)
    grant_file = tmp_path / "grant.json"
    grant_file.write_text(current[0].model_dump_json())
    grant_file.chmod(0o600)
    server = tmp_path / "server.json"
    server.write_text(
        json.dumps(
            {
                "database_url_file": str(database),
                "archive_root": str(store.archive),
                "grant_file": str(grant_file),
                "rag_settings_file": str(path),
            }
        )
    )
    server.chmod(0o600)
    loaded = load_intake(server)
    assert loaded.rag_settings_file == str(path)
    assert loaded.grant().configuration_sha256 == cfg.configuration_sha256() == before


class Client:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def call(self, data):
        self.calls.append(data)
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return value


def test_derived_failure_keeps_raw_acceptance_and_never_replays_upload(tmp_path):
    cfg, _, _, _, _ = setup(tmp_path)
    raw = {"code": "intake_ready", "accepted": True, "notification_sent": True}
    client = Client([OSError("SYNTHETIC_PRIVATE_DIAGNOSTIC")])
    result = follow_rag(cfg, client, raw)
    assert result["accepted"] and result["code"] == "intake_ready"
    assert result["rag"] == {"code": "rag_processing_failed", "current": False}
    assert client.calls == [{"action": "rag_step"}]
    assert "SYNTHETIC_PRIVATE_DIAGNOSTIC" not in json.dumps(result)


def test_followthrough_is_three_steps_max_and_does_not_claim_pending_is_current(tmp_path):
    cfg, _, _, _, _ = setup(tmp_path)
    raw = {"code": "intake_ready", "accepted": True, "notification_sent": True}
    client = Client([{"code": "rag_pending", "current": False}] * 4)
    result = follow_rag(cfg, client, raw)
    assert len(client.calls) == 3 and not result["rag"]["current"]
    assert (Path(cfg.control_root) / "rag-status.json").is_file()


def test_failed_new_checkpoint_followthrough_replaces_old_current_cache(tmp_path):
    cfg, _, _, _, _ = setup(tmp_path)
    path = Path(cfg.control_root) / "rag-status.json"
    path.write_text(json.dumps({"current": True, "raw_snapshot_sha256": "a" * 64}))
    raw = {
        "code": "intake_ready",
        "accepted": True,
        "notification_sent": True,
        "snapshot_sha256": "b" * 64,
    }
    result = follow_rag(cfg, Client([OSError("synthetic timeout")]), raw)
    cached = json.loads(path.read_bytes())
    assert result["accepted"] and not result["rag"]["current"]
    assert not cached["current"] and cached["raw_snapshot_sha256"] == "b" * 64


def test_partial_raw_batch_never_processes_or_labels_old_view_current(tmp_path):
    cfg, _, _, _, _ = setup(tmp_path)
    raw = {"code": "intake_pending", "accepted": False, "notification_sent": True}
    client = Client([])
    result = follow_rag(cfg, client, raw)
    assert not client.calls and result["rag"]["code"] == "rag_waiting_for_raw"
    assert not result["rag"]["current"]


def test_current_response_is_filtered_and_malformed_success_rejected(tmp_path):
    cfg, _, _, _, _ = setup(tmp_path)
    raw = {"code": "no_observed_changes", "accepted": False, "notification_sent": True}
    current = {
        "code": "rag_current",
        "current": True,
        "view": {"state": "current", "messages": 1, "body": "SYNTHETIC_DO_NOT_EMIT"},
        "body": "SYNTHETIC_DO_NOT_EMIT",
    }
    result = follow_rag(cfg, Client([current]), raw)
    assert result["rag"]["current"] and not result["accepted"]
    assert "SYNTHETIC_DO_NOT_EMIT" not in json.dumps(result)
    bad = follow_rag(cfg, Client([{"code": "rag_pending", "current": True}]), raw)
    assert bad["rag"]["code"] == "rag_processing_failed"


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": "yes"},
        {"max_messages": 65},
        {"deadline_seconds": 121},
        {"deadline_seconds": 91},
        {"other": True},
    ],
)
def test_policy_rejects_coercion_unbounded_or_unknown_fields(tmp_path, change):
    _, _, _, policy, _ = setup(tmp_path)
    with pytest.raises(ValidationError):
        RagPolicy.model_validate_json(json.dumps(policy.model_dump(mode="json") | change))


def test_metadata_filter_never_copies_arbitrary_business_fields():
    assert _metadata(
        {
            "state": "current",
            "current": True,
            "messages": 2,
            "subject": "SYNTHETIC_DO_NOT_EMIT",
            "body": "SYNTHETIC_DO_NOT_EMIT",
        }
    ) == {
        "state": "current",
        "current": True,
        "messages": 2,
    }
