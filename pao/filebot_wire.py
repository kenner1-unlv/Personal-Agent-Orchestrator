"""Fixed authenticated bridge wire. Never queue collections, migrate, or enable schedules here."""

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

from pao.chat_config import private_text
from pao.filebot_contracts import FilebotSummary, WeeklyPolicy, WorkflowError
from pao.filebot_store import FilebotStore

WIRE_LIMIT = 8 * 1024 * 1024


def load_server(path):
    data = json.loads(private_text(path))
    if (
        not {"database_url_file", "policy_file", "dispatch_enabled"} <= set(data)
        or set(data)
        - {"database_url_file", "policy_file", "dispatch_enabled", "intake_settings_file"}
        or type(data["dispatch_enabled"]) is not bool
    ):
        raise WorkflowError("filebot_settings_invalid")
    policy = WeeklyPolicy.model_validate_json(private_text(Path(data["policy_file"])))
    store = FilebotStore(private_text(Path(data["database_url_file"])))
    store.intake_settings_file = data.get("intake_settings_file")
    return store, policy, data["dispatch_enabled"]


def verify_material(store, handoff):
    if handoff.documents:
        from pao.filebot_material import verify_documents
        from pao.intake_wire import load_intake

        path = getattr(store, "intake_settings_file", None)
        if path is None:
            raise WorkflowError("filebot_source_interface_unconfigured")
        verify_documents(load_intake(Path(path)), handoff)


def dispatch(store, policy, data, *, dispatch_enabled=False):
    if not isinstance(data, dict):
        raise WorkflowError("filebot_protocol_invalid")
    identity = {"action", "worker_binding", "policy_sha256"}
    if (
        data.get("worker_binding") != policy.worker_binding
        or data.get("policy_sha256") != policy.digest
        or not policy.collection_enabled
    ):
        raise WorkflowError("filebot_identity_mismatch")
    action = data.get("action")
    if action == "pending" and set(data) == identity:
        from pao.agent_sessions import state

        pending = store.next_handoff(policy)
        if pending:
            verify_material(store, pending[0])
        return {
            "handoff": pending[0].model_dump(mode="json") if pending else None,
            "handoff_sha256": pending[0].digest if pending else None,
            "state": pending[1] if pending else None,
            "dispatch_enabled": dispatch_enabled,
            "agent_state": state(store, pending[0])
            if pending and pending[0].agent_profile
            else None,
        }
    scope = identity | {"run_id", "handoff_sha256", "turn_id"}
    if action not in {"begin", "ack", "summary", "agent_begin", "agent_ready"}:
        raise WorkflowError("filebot_protocol_invalid")
    extra = {"summary"} if action == "summary" else set()
    exec_mode = policy.agent_profile and policy.agent_profile.transport == "codex_exec"
    if action == "ack" and exec_mode:
        extra.add("ledger_snapshot_sha256")
    if set(data) != scope | extra:
        raise WorkflowError("filebot_protocol_invalid")
    handoff, _ = store.pending_handoff(UUID(data["run_id"]))
    if (
        handoff.policy_sha256 != policy.digest
        or handoff.session_uri
        != (
            policy.agent_profile.session_uri(policy.policy_id, handoff.run_id)
            if policy.agent_profile
            else policy.session_uri
        )
        or handoff.digest != data["handoff_sha256"]
        or str(handoff.turn_id) != data["turn_id"]
    ):
        raise WorkflowError("filebot_scope_mismatch")
    if not dispatch_enabled:
        raise WorkflowError("filebot_dispatch_disabled")
    verify_material(store, handoff)
    if action in {"agent_begin", "agent_ready"}:
        from pao.agent_sessions import transition

        return transition(store, handoff, ready=action == "agent_ready")
    if action == "begin" and handoff.agent_profile:
        from pao.agent_sessions import state

        if state(store, handoff) != "ready":
            raise WorkflowError("agent_not_ready")
    # Client identity and sequence are deterministic, never supplied by the model/worker.
    client_id = "pao-filebot-" + handoff.run_id.hex
    if action == "begin":
        store.begin_dispatch(handoff.run_id, handoff.digest, client_id, 1)
        return {"code": "dispatch_permitted", "client_id": client_id, "client_seq": 1}
    if action == "ack":
        store.acknowledge_handoff(
            handoff.run_id,
            handoff.digest,
            handoff.turn_id,
            "host_turn_accepted",
            **({"ledger_snapshot_sha256": data["ledger_snapshot_sha256"]} if exec_mode else {}),
        )
        return {"code": "handoff_acknowledged"}
    summary = FilebotSummary.model_validate_json(json.dumps(data["summary"]))
    # Validate against this request, not merely another existing run's stored handoff.
    summary.verify_handoff(handoff)
    store.summary(summary)
    return {"code": "summary_received", "owner_review_required": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(WIRE_LIMIT + 1)
        if len(raw) > WIRE_LIMIT:
            raise WorkflowError("filebot_request_too_large")
        data = json.loads(raw)
        store, policy, enabled = load_server(args.settings)
        result = dispatch(store, policy, data, dispatch_enabled=enabled)
        print(json.dumps(result), flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- never emit DSNs, private payloads or exception text
        print('{"code":"filebot_operation_failed"}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
