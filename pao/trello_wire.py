"""Forced-SSH Trello broker. Authentication is supplied by sshd, never request JSON.

An enrolled key's authorized_keys forced command must hardcode --settings and --principal,
disable forwarding/PTY, and invoke this module. The client requests only pao-trello-wire.
The settings/credential/grant files belong to the private server, not the worker/model.
The caller must journal upload intent before dispatch and never replay uncertain POSTs.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import Field

from pao.agent_contracts import ServiceAction, authorize_service
from pao.agent_permissions import load_grants
from pao.chat_config import private_text
from pao.export_gate import Digest, ExportContract, Identifier
from pao.export_store import private_root
from pao.trello_client import MAX_CATALOG_CARDS, TrelloClient, TrelloCredentials, TrelloLimits

MAX_ATTACHMENT_BYTES = 8 * 1024**2
MAX_BASE64 = ((MAX_ATTACHMENT_BYTES + 2) // 3) * 4
WIRE_LIMIT = MAX_BASE64 + 4096
RESPONSE_LIMIT = 256000
REMOTE_ID = r"^[A-Za-z0-9]{1,64}$"


class TrelloWireSettings(ExportContract):
    worker_binding: Digest
    enrolled_principal: Identifier
    allowed_board_ids: tuple[str, ...] = Field(min_length=1, max_length=16)
    permission_policy_sha256: Digest
    download_hosts: tuple[str, ...] = Field(default=(), max_length=16)
    upload_enabled: bool = False


class TrelloWireConfig(TrelloWireSettings):
    grant_file: str
    credential_root: str


def _denied():
    return {"state": "denied", "reason": "trello_broker_refused", "posted": False}


class TrelloBroker:
    """Credentials are loaded deterministically after current server-side authorization.

    authenticated_principal is trusted entrypoint state, not a payload attribute. The
    worker binding is an additional enrollment check, not proof of authentication.
    """

    def __init__(self, settings, grant_loader, credential_loader, *, transport=None):
        self.settings = TrelloWireSettings.model_validate_json(settings.model_dump_json())
        if len(set(settings.allowed_board_ids)) != len(settings.allowed_board_ids) or any(
            not re.fullmatch(REMOTE_ID, value) for value in settings.allowed_board_ids
        ):
            raise ValueError("trello_broker_settings_invalid")
        self._grants = grant_loader
        self._credentials = credential_loader
        self._transport = transport

    def dispatch(self, data, *, authenticated_principal):
        if (
            authenticated_principal != self.settings.enrolled_principal
            or not isinstance(data, dict)
            or data.get("worker_binding") != self.settings.worker_binding
        ):
            return _denied()
        action = data.get("action")
        identity = {"action", "worker_binding"}
        fields = {"card_id", "source_sha256", "data_base64"}
        if action == "catalog":
            expected = identity
        elif action == "verify":
            expected = identity | fields
        elif action == "verify_exact":
            expected = identity | fields | {"attachment_id"}
        elif action == "upload":
            expected = identity | fields | {"filename"}
            if not self.settings.upload_enabled:
                return _denied()
        else:
            return _denied()
        if set(data) != expected:
            return _denied()
        source = b""
        if action != "catalog":
            if (
                not isinstance(data["card_id"], str)
                or not re.fullmatch(REMOTE_ID, data["card_id"])
                or not isinstance(data["source_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", data["source_sha256"])
                or not isinstance(data["data_base64"], str)
                or not 1 <= len(data["data_base64"]) <= MAX_BASE64
            ):
                return _denied()
            try:
                source = base64.b64decode(data["data_base64"], validate=True)
            except ValueError:
                return _denied()
            if (
                not 1 <= len(source) <= MAX_ATTACHMENT_BYTES
                or hashlib.sha256(source).hexdigest() != data["source_sha256"]
            ):
                return _denied()
        if action == "verify_exact" and (
            not isinstance(data["attachment_id"], str)
            or not re.fullmatch(REMOTE_ID, data["attachment_id"])
        ):
            return _denied()
        if action == "upload" and (
            not isinstance(data["filename"], str)
            or not 1 <= len(data["filename"]) <= 180
            or data["filename"] in {".", ".."}
            or any(char in "/\\" or ord(char) < 32 for char in data["filename"])
        ):
            return _denied()
        upload_started = False
        try:
            grants = self._grants()
            handles = set()
            # Authorization must cover the entire bounded network operation, not just start.
            until = datetime.now(UTC) + timedelta(seconds=35)
            for board in self.settings.allowed_board_ids:
                authorized = authorize_service(
                    ServiceAction(
                        run_id=uuid4(),
                        service="trello",
                        operation="attach_document" if action == "upload" else "read_cards",
                        resource=board,
                        origin="https://api.trello.com",
                        policy_sha256=self.settings.permission_policy_sha256,
                        artifact_sha256=data.get("source_sha256"),
                    ),
                    grants,
                    until,
                )
                if authorized.get("code") != "authorized":
                    return _denied()
                handles.add(authorized["credential_handle"])
            if len(handles) != 1:
                return _denied()
            handle = handles.pop()
            client = TrelloClient(
                lambda: self._credentials(handle),
                frozenset(self.settings.allowed_board_ids),
                download_hosts=frozenset(self.settings.download_hosts),
                limits=TrelloLimits(
                    max_attachment_bytes=MAX_ATTACHMENT_BYTES, max_items=MAX_CATALOG_CARDS + 1
                ),
                transport=self._transport,
            )
            if action == "catalog":
                result = client.catalog()
            elif action == "verify":
                result = client.verify_upload(data["card_id"], source, data["source_sha256"])
            elif action == "verify_exact":
                result = client.verify_attachment(
                    data["card_id"], data["attachment_id"], source, data["source_sha256"]
                )
            else:
                upload_started = True
                result = client.upload(
                    data["card_id"], data["filename"], source, data["source_sha256"]
                )
            response = {
                "state": str(result.state),
                "reason": result.reason
                if re.fullmatch(r"[a-z_]{1,100}", result.reason)
                else "trello_operation_stopped",
                "posted": result.posted,
                "attachment_id": result.attachment_id,
                "sha256": result.sha256,
            }
            if result.state == "verified":
                for field_name in (
                    "attachment_name",
                    "attachment_filename",
                    "card_url",
                    "mime_type",
                ):
                    value = getattr(result, field_name)
                    if value is not None:
                        response[field_name] = value
            if action == "catalog":
                response["cards"] = [
                    {
                        "id": card.id,
                        "board_id": card.board_id,
                        "list_id": card.list_id,
                        "list_name": card.list_name,
                        "name": card.name,
                        **({"card_url": card.card_url} if card.card_url is not None else {}),
                    }
                    for card in result.cards
                ]
            if len(json.dumps(response, ensure_ascii=True).encode()) > RESPONSE_LIMIT:
                return {"state": "incomplete", "reason": "trello_response_quota", "posted": False}
            return response
        except Exception:  # noqa: BLE001 -- never emit credentials, HTTP URLs or source text
            return {
                "state": "uncertain" if upload_started else "incomplete",
                "reason": "trello_operation_stopped",
                "posted": upload_started,
            }


def load_broker(path):
    config = TrelloWireConfig.model_validate_json(private_text(path))
    root = private_root(Path(config.credential_root))

    def credentials(handle):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", handle):
            return None
        value = json.loads(private_text(root / (handle + ".json")))
        if set(value) != {"kind", "values"} or value["kind"] != "api_credentials":
            return None
        fields = value["values"]
        if not isinstance(fields, dict) or set(fields) != {"api_key", "token"}:
            return None
        return TrelloCredentials(key=fields["api_key"], token=fields["token"])

    settings = TrelloWireSettings.model_validate(
        config.model_dump(
            exclude={
                "grant_file",
                "credential_root",
            }
        )
    )
    return TrelloBroker(settings, lambda: load_grants(Path(config.grant_file)), credentials)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("trello_duplicate_field")
        value[key] = item
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--principal", required=True)
    args = parser.parse_args()
    try:
        if (
            not os.environ.get("SSH_CONNECTION")
            or os.environ.get("SSH_ORIGINAL_COMMAND") != "pao-trello-wire"
        ):
            raise ValueError("trello_forced_ssh_required")
        raw = sys.stdin.buffer.read(WIRE_LIMIT + 1)
        if len(raw) > WIRE_LIMIT:
            raise ValueError("trello_request_quota")
        data = json.loads(raw, object_pairs_hook=_unique_object)
        result = load_broker(args.settings).dispatch(data, authenticated_principal=args.principal)
        output = json.dumps(result, ensure_ascii=True)
        if len(output.encode()) > RESPONSE_LIMIT:
            raise ValueError("trello_response_quota")
        print(output, flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- private runtime failures never produce tracebacks
        print('{"state":"incomplete","reason":"trello_broker_stopped","posted":false}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
