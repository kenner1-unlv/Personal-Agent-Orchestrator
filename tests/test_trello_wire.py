"""Forced-SSH broker fixtures use invented credentials and mocked official HTTP only."""

import base64
import hashlib
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from pao import trello_wire as wire
from pao.agent_contracts import ServiceGrant, permission_digest
from pao.trello_client import TrelloCredentials

SOURCE = b"synthetic invoice content"
SHA = hashlib.sha256(SOURCE).hexdigest()


def fixture(*, enabled=False, operations=("read_cards", "attach_document")):
    grant = ServiceGrant(
        grant_id=uuid4(),
        service="trello",
        operations=operations,
        resources=("board1",),
        origin="https://api.trello.com",
        credential_handle="trello-synthetic",
        policy_sha256="a" * 64,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        enabled=True,
    )
    digest = permission_digest((grant,))
    grant = grant.model_copy(update={"policy_sha256": digest})
    settings = wire.TrelloWireSettings(
        worker_binding="b" * 64,
        enrolled_principal="worker1",
        allowed_board_ids=("board1",),
        permission_policy_sha256=digest,
        upload_enabled=enabled,
    )
    return settings, [grant]


def request(action="catalog", **changes):
    value = {"action": action, "worker_binding": "b" * 64}
    if action != "catalog":
        value.update(
            card_id="card1", source_sha256=SHA, data_base64=base64.b64encode(SOURCE).decode()
        )
    if action == "upload":
        value["filename"] = "Synthetic invoice.txt"
    value.update(changes)
    return value


class Remote:
    def __init__(self):
        self.requests = []
        self.uploaded = False
        self.allowed = True

    def handle(self, req):
        self.requests.append(req)
        path = req.url.path
        if path == "/1/boards/board1":
            value = {"id": "board1", "name": "Synthetic board", "closed": False}
        elif path.endswith("/lists"):
            value = [{"id": "list1", "name": "Synthetic Suppliers"}]
        elif path == "/1/boards/board1/cards":
            value = [
                {
                    "id": "card1",
                    "name": "Synthetic supplier",
                    "idBoard": "board1",
                    "idList": "list1",
                    "closed": False,
                }
            ]
        elif path == "/1/cards/card1":
            value = {
                "id": "card1",
                "name": "Synthetic supplier",
                "idBoard": "board1" if self.allowed else "otherboard",
                "closed": False,
            }
        elif path.endswith("/download/synthetic.txt"):
            return httpx.Response(200, content=SOURCE)
        elif req.method == "POST":
            self.uploaded = True
            value = {"id": "attachment1", "name": "Synthetic invoice.txt"}
        elif path.endswith("/attachments/attachment1"):
            value = {
                "id": "attachment1",
                "name": "Synthetic invoice.txt",
                "isUpload": True,
                "url": "https://api.trello.com/1/cards/card1/attachments/attachment1/download/synthetic.txt",
            }
        elif path.endswith("/attachments"):
            value = []
        else:
            raise AssertionError("unexpected synthetic route")
        return httpx.Response(200, json=value)


def broker(settings=None, grants=None, remote=None, credential_loader=None):
    if settings is None:
        settings, grants = fixture()
    remote = remote or Remote()
    credentials = credential_loader or (
        lambda handle: TrelloCredentials("synthetickey", "synthetictoken")
    )
    return wire.TrelloBroker(
        settings, lambda: tuple(grants), credentials, transport=httpx.MockTransport(remote.handle)
    ), remote


def test_catalog_returns_only_current_scope_metadata():
    service, remote = broker()
    result = service.dispatch(request(), authenticated_principal="worker1")
    assert result["state"] == "ready"
    assert result["cards"] == [
        {
            "id": "card1",
            "board_id": "board1",
            "list_id": "list1",
            "list_name": "Synthetic Suppliers",
            "name": "Synthetic supplier",
        }
    ]
    assert all(req.method == "GET" for req in remote.requests)
    assert "synthetictoken" not in json.dumps(result)
    assert "https://" not in json.dumps(result)


@pytest.mark.parametrize(
    "changes,principal",
    [
        ({}, "not-enrolled"),
        ({"worker_binding": "c" * 64}, "worker1"),
        ({"principal": "worker1"}, "worker1"),
        ({"action": "delete"}, "worker1"),
        ({"url": "https://example.invalid"}, "worker1"),
        ({"path": "secret"}, "worker1"),
    ],
)
def test_json_cannot_authenticate_or_expand_protocol(changes, principal):
    service, remote = broker()
    assert (
        service.dispatch(request(**changes), authenticated_principal=principal)["state"] == "denied"
    )
    assert not remote.requests


def test_upload_disabled_by_default_without_credential_read():
    service, remote = broker(credential_loader=lambda handle: pytest.fail("must not read secret"))
    assert (
        service.dispatch(request("upload"), authenticated_principal="worker1")["state"] == "denied"
    )
    assert not remote.requests


@pytest.mark.parametrize(
    "changes",
    [
        {"data_base64": "!invalid"},
        {"source_sha256": "a" * 64},
        {"data_base64": ""},
        {"data_base64": "A" * (wire.MAX_BASE64 + 1)},
        {"card_id": "../../other"},
        {"filename": "../escape.txt"},
        {"filename": "secret\n.txt"},
        {"filename": ""},
        {"filename": None},
    ],
)
def test_bad_bytes_or_filename_refused_before_http(changes):
    config, grants = fixture(enabled=True)
    service, remote = broker(config, grants)
    assert (
        service.dispatch(request("upload", **changes), authenticated_principal="worker1")["state"]
        == "denied"
    )
    assert not remote.requests


@pytest.mark.parametrize("change", ["disabled", "expired", "policy_changed", "resource_changed"])
def test_current_grant_checked_every_dispatch(change):
    config, grants = fixture(enabled=True)
    service, remote = broker(config, grants)
    assert service.dispatch(request(), authenticated_principal="worker1")["state"] == "ready"
    updates = {
        "disabled": {"enabled": False},
        "expired": {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
        "policy_changed": {"policy_sha256": "f" * 64},
        "resource_changed": {"resources": ("otherboard",)},
    }
    grants[0] = grants[0].model_copy(update=updates[change])
    before = len(remote.requests)
    assert (
        service.dispatch(request("upload"), authenticated_principal="worker1")["state"] == "denied"
    )
    assert len(remote.requests) == before


def test_read_only_grant_cannot_upload():
    config, grants = fixture(enabled=True, operations=("read_cards",))
    service, remote = broker(config, grants)
    assert (
        service.dispatch(request("upload"), authenticated_principal="worker1")["state"] == "denied"
    )
    assert not remote.requests


def test_upload_verifies_remote_bytes_and_returns_no_credentials():
    config, grants = fixture(enabled=True)
    service, remote = broker(config, grants)
    result = service.dispatch(request("upload"), authenticated_principal="worker1")
    assert result["state"] == "verified" and result["sha256"] == SHA
    assert result["posted"] is True and result["attachment_id"] == "attachment1"
    assert sum(req.method == "POST" for req in remote.requests) == 1
    assert "synthetickey" not in json.dumps(result)


def test_out_of_board_destination_is_refused_by_remote_check():
    config, grants = fixture(enabled=True)
    service, remote = broker(config, grants)
    remote.allowed = False
    assert (
        service.dispatch(request("upload"), authenticated_principal="worker1")["state"] == "denied"
    )
    assert all(req.method != "POST" for req in remote.requests)


def test_verify_is_read_only_even_with_upload_enabled():
    config, grants = fixture(enabled=True)
    service, remote = broker(config, grants)
    assert (
        service.dispatch(request("verify"), authenticated_principal="worker1")["state"] == "absent"
    )
    assert all(req.method == "GET" for req in remote.requests)


def test_secret_callback_failure_has_generic_response():
    def failure(handle):
        raise RuntimeError("synthetic-secret-never-output")

    service, remote = broker(credential_loader=failure)
    result = service.dispatch(request(), authenticated_principal="worker1")
    assert result["state"] == "auth_required"
    assert "synthetic-secret" not in json.dumps(result)
    assert not remote.requests


def test_duplicate_json_fields_refused():
    with pytest.raises(ValueError, match="duplicate"):
        json.loads('{"action":"catalog","action":"upload"}', object_pairs_hook=wire._unique_object)


def test_cli_requires_forced_ssh_not_payload_binding(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["wire", "--settings", "synthetic", "--principal", "worker1"])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert wire.main() == 1
    assert "trello_broker_stopped" in capsys.readouterr().out


def test_cli_bounded_json_roundtrip(monkeypatch, capsys):
    service, _ = broker()
    monkeypatch.setattr(sys, "argv", ["wire", "--settings", "synthetic", "--principal", "worker1"])
    monkeypatch.setenv("SSH_CONNECTION", "synthetic SSH metadata")
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", "pao-trello-wire")
    monkeypatch.setattr(wire, "load_broker", lambda path: service)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(request()).encode())))
    assert wire.main() == 0
    assert json.loads(capsys.readouterr().out)["state"] == "ready"


def test_private_loader_reuses_existing_agent_permissions_format(tmp_path, monkeypatch):
    settings, grants = fixture()
    root = tmp_path / "secrets"
    root.mkdir(mode=0o700)
    secret = root / "trello-synthetic.json"
    secret.write_text(
        json.dumps(
            {
                "kind": "api_credentials",
                "values": {
                    "api_key": "synthetickey",
                    "token": "synthetictoken",
                },
            }
        )
    )
    secret.chmod(0o600)
    grant_file = tmp_path / "grants.json"
    grant_file.write_text(json.dumps([grant.model_dump(mode="json") for grant in grants]))
    grant_file.chmod(0o600)
    config_file = tmp_path / "broker.json"
    config_file.write_text(
        json.dumps(
            {
                **settings.model_dump(mode="json"),
                "grant_file": str(grant_file),
                "credential_root": str(root),
            }
        )
    )
    config_file.chmod(0o600)
    remote = Remote()
    real_client = wire.TrelloClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(remote.handle)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(wire, "TrelloClient", client)
    service = wire.load_broker(config_file)
    assert service.dispatch(request(), authenticated_principal="worker1")["state"] == "ready"
    secret.unlink()
    assert (
        service.dispatch(request(), authenticated_principal="worker1")["state"] == "auth_required"
    )


def test_grant_loader_error_does_not_claim_upload_started():
    settings, _ = fixture(enabled=True)

    def failure():
        raise ValueError("synthetic private config failure")

    service = wire.TrelloBroker(settings, failure, lambda handle: None)
    result = service.dispatch(request("upload"), authenticated_principal="worker1")
    assert result == {"state": "incomplete", "reason": "trello_operation_stopped", "posted": False}


def test_exact_verify_strict_read_only_protocol_and_expected_attachment_response():
    config, grants = fixture(enabled=False, operations=("read_cards",))
    service, remote = broker(config, grants)
    result = service.dispatch(
        request("verify_exact", attachment_id="attachment1"), authenticated_principal="worker1"
    )
    assert result["state"] == "verified" and result["attachment_id"] == "attachment1"
    assert result["sha256"] == SHA and result["posted"] is False
    assert all(req.method == "GET" for req in remote.requests)
    assert not any(req.url.path.endswith("/attachments") for req in remote.requests)


@pytest.mark.parametrize(
    "change",
    [
        {"attachment_id": "../bad"},
        {"attachment_id": 1},
        {"filename": "not-allowed"},
        {"worker_binding": "f" * 64},
    ],
)
def test_exact_verify_rejects_unbound_or_expanded_arguments_before_http(change):
    service, remote = broker()
    result = service.dispatch(
        request("verify_exact", attachment_id="attachment1", **change)
        if "attachment_id" not in change
        else request("verify_exact", **change),
        authenticated_principal="worker1",
    )
    assert result["state"] == "denied" and not remote.requests


def test_exact_verify_requires_current_nonexpired_read_grant():
    config, grants = fixture(operations=("read_cards",))
    service, remote = broker(config, grants)
    grants[0] = grants[0].model_copy(
        update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)}
    )
    result = service.dispatch(
        request("verify_exact", attachment_id="attachment1"), authenticated_principal="worker1"
    )
    assert result["state"] == "denied" and not remote.requests


class MetadataRemote(Remote):
    def handle(self, req):
        response = super().handle(req)
        if "/download/" in req.url.path:
            return response
        value = response.json()
        if req.url.path == "/1/cards/card1":
            value.update(shortLink="Card1234", url="https://evil.test/?token=syntheticPrivate")
        elif req.url.path == "/1/boards/board1/cards":
            value[0].update(shortLink="Card1234")
        elif req.method == "GET" and req.url.path.endswith("/attachments/attachment1"):
            value.update(
                name="Actual remote display title",
                fileName="actual-original.txt",
                mimeType="text/plain",
            )
        return httpx.Response(200, json=value)


def test_verified_wire_response_has_actual_scalar_metadata_and_clean_catalog_card_url():
    service, remote = broker(remote=MetadataRemote())
    result = service.dispatch(
        request("verify_exact", attachment_id="attachment1"), authenticated_principal="worker1"
    )
    assert (
        result["state"] == "verified" and result["attachment_name"] == "Actual remote display title"
    )
    assert (
        result["attachment_filename"] == "actual-original.txt"
        and result["mime_type"] == "text/plain"
    )
    assert result["card_url"] == "https://trello.com/c/Card1234"
    assert "syntheticPrivate" not in json.dumps(result)
    assert "url" not in result and "downloadURL" not in result
    catalog = service.dispatch(request(), authenticated_principal="worker1")
    assert catalog["cards"][0]["card_url"] == "https://trello.com/c/Card1234"
    assert all(req.method == "GET" for req in remote.requests)
