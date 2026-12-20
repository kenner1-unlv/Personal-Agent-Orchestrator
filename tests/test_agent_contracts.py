from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pao.agent_contracts import (
    AgentProfile,
    ServiceAction,
    ServiceGrant,
    authorize_service,
    permission_digest,
)
from pao.filebot_contracts import WeeklyPolicy
from tests.test_filebot_contracts import policy


def profile():
    return AgentProfile(
        revision=1,
        workspace_uri="file:///C:/Synthetic/Filebot",
        role_sha256="a" * 64,
        host_config_sha256="b" * 64,
        ledger_binding="c" * 64,
        permission_policy_sha256="d" * 64,
    )


def grant(**change):
    result = ServiceGrant.model_validate(
        {
            "grant_id": uuid4(),
            "service": "trello",
            "operations": ("attach_document",),
            "resources": ("synthetic-board",),
            "origin": "https://api.example.invalid",
            "credential_handle": "private-handle",
            "policy_sha256": "a" * 64,
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
            "enabled": True,
            **change,
        }
    )
    return (
        result
        if "policy_sha256" in change
        else result.model_copy(update={"policy_sha256": permission_digest([result])})
    )


def action(**change):
    return ServiceAction.model_validate(
        {
            "run_id": uuid4(),
            "service": "trello",
            "operation": "attach_document",
            "resource": "synthetic-board",
            "origin": "https://api.example.invalid",
            "policy_sha256": permission_digest([grant()]),
            "artifact_sha256": "b" * 64,
            **change,
        }
    )


def test_new_job_new_session_same_job_same_session():
    p = profile()
    policy = uuid4()
    run = uuid4()
    assert p.session_uri(policy, run) == p.session_uri(policy, run)
    assert p.session_uri(policy, run) != p.session_uri(policy, uuid4())
    assert p.model_copy(update={"revision": 2}).session_uri(policy, run) != p.session_uri(
        policy, run
    )
    w = WeeklyPolicy(policy_id=policy, version=1, worker_binding="a" * 64, agent_profile=p)
    assert w.session_uri is None
    with pytest.raises(ValidationError):
        WeeklyPolicy(
            policy_id=policy,
            version=1,
            worker_binding="a" * 64,
            agent_profile=p,
            session_uri=p.session_uri(policy, run),
        )


def test_legacy_policy_serialization_does_not_gain_profile_or_change_digest():
    from pao.filebot_contracts import fingerprint

    p = policy()
    raw = p.model_dump(mode="json")
    assert "agent_profile" not in raw
    assert p.digest == fingerprint(raw)
    assert WeeklyPolicy.model_validate_json(p.model_dump_json()).digest == p.digest


def test_permissions_are_exact_revocable_and_artifact_bound():
    now = datetime.now(UTC)
    g = grant()
    a = action()
    assert authorize_service(a, [], now)["code"] == "permissions_required"
    assert authorize_service(a, [g], now)["code"] == "authorized"
    for changed in [
        grant(enabled=False),
        grant(expires_at=now - timedelta(seconds=1)),
        grant(resources=("another-board",)),
        grant(policy_sha256="c" * 64),
    ]:
        assert authorize_service(a, [changed], now)["code"] == "permissions_required"
    assert (
        authorize_service(action(artifact_sha256=None), [g], now)["code"]
        == "artifact_binding_required"
    )
    assert (
        authorize_service(action(operation="inventory_upload"), [g], now)["code"]
        == "permissions_required"
    )


@pytest.mark.parametrize(
    "service,operation",
    [
        ("park_street", "shipments"),
        ("distill_x5", "supplies_inventory"),
        ("bev_ops_tower", "read_inventory"),
    ],
)
def test_other_services_default_denied(service, operation):
    assert (
        authorize_service(action(service=service, operation=operation), [], datetime.now(UTC))[
            "code"
        ]
        == "permissions_required"
    )


def test_no_credentials_or_arbitrary_origins_in_grants():
    for patch in [
        {"origin": "https://user:secret@example.invalid"},
        {"operations": ("inventory_upload",)},
        {"token": "synthetic"},
    ]:
        with pytest.raises(ValidationError):
            grant(**patch)
