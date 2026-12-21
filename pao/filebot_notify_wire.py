"""Enrolled forced-SSH admission to the EXISTING owner control-notification queue.

This is not a send tool. Only the fixed outage report or typed filing counts are accepted.
sshd's forced command hardcodes --settings/--principal, disables forwarding and PTY,
and admits exactly SSH_ORIGINAL_COMMAND=pao-filebot-notify-wire. Payload identity
is an enrollment check, never authentication. No Telegram/Trello token is loaded.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import unicodedata
from pathlib import Path

from pydantic import Field

from pao.chat_config import private_text
from pao.chat_identity import Owner
from pao.chat_store import ChatStore
from pao.export_gate import Digest, ExportContract, Identifier
from pao.filebot_contracts import WorkflowError
from pao.ingestion_report import enqueue_control
from pao.processes import background_options
from pao.trello_client import MAX_CATALOG_CARDS

REQUEST_LIMIT = 65536
RESPONSE_LIMIT = 4096
REPORT_CARD_LIMIT = 8
OUTAGE_TEXT = (
    "Mail intake is safe. Trello access is unavailable; filing candidates are retained "
    "and will be checked against existing attachments when access returns."
)
KEY_PATTERN = r"pao-filebot-summary:[a-f0-9]{64}"
QUEUE_STATES = frozenset(
    {
        "queued",
        "processing",
        "ready",
        "sending",
        "sent",
        "uncertain",
        "cancelled",
        "failed",
    }
)


class NotifyWireSettings(ExportContract):
    enabled: bool = False
    enrolled_principal: Identifier
    worker_binding: Digest
    chat_settings_file: str
    allowed_card_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_CATALOG_CARDS)


class NotificationSSHSettings(ExportContract):
    ssh_alias: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    worker_binding: Digest
    timeout_seconds: int = Field(default=30, ge=15, le=60)


def _validate_message(key, text):
    if (
        not isinstance(key, str)
        or not re.fullmatch(KEY_PATTERN, key)
        or not isinstance(text, str)
        or len(text) > 1000
        or text != OUTAGE_TEXT
    ):
        raise WorkflowError("filebot_notification_payload_refused")


def render_summary(cards, held, waiting, uncertain, *, allowed_card_ids):
    if (
        not isinstance(cards, (tuple, list))
        or len(cards) > REPORT_CARD_LIMIT
        or any(
            type(count) is not int or not 0 <= count <= 100000
            for count in (held, waiting, uncertain)
        )
    ):
        raise WorkflowError("filebot_summary_invalid")
    seen, rows, total = set(), [], 0
    for card in cards:
        if (
            not isinstance(card, dict)
            or not {"card_id", "name", "count"} <= set(card) <= {"card_id", "name", "count", "url"}
            or not isinstance(card["card_id"], str)
            or not re.fullmatch(r"[A-Za-z0-9]{1,64}", card["card_id"])
            or card["card_id"] not in allowed_card_ids
            or card["card_id"] in seen
            or not isinstance(card["name"], str)
            or not 1 <= len(card["name"]) <= 120
            or type(card["count"]) is not int
            or not 1 <= card["count"] <= 25
        ):
            raise WorkflowError("filebot_summary_invalid")
        url = card.get("url", f"https://trello.com/c/{card['card_id']}")
        if not isinstance(url, str) or not re.fullmatch(
            r"https://trello\.com/c/[A-Za-z0-9]{1,64}", url
        ):
            raise WorkflowError("filebot_summary_invalid")
        seen.add(card["card_id"])
        total += card["count"]
        if total > 25:
            raise WorkflowError("filebot_summary_invalid")
        name = (
            " ".join(
                "".join(
                    " " if unicodedata.category(char).startswith("C") else char
                    for char in card["name"]
                ).split()
            )
            or "Card"
        )
        rows.append((name, f": {card['count']} verified - {url}"))
    if not total and not held and not waiting and not uncertain:
        return (
            "No attachments were filed in this pass; no held, waiting or uncertain "
            "candidates were reported."
        )
    heading = f"Filebot filing pass: {total} attachments verified."
    pending = f"Held for review: {held}. Waiting: {waiting}. Uncertain uploads: {uncertain}."
    room = 1000 - len(heading) - len(pending) - len(rows) - 1 - sum(len(tail) for _, tail in rows)
    width = min(120, room // len(rows)) if rows else 120
    if width < 4:
        raise WorkflowError("filebot_summary_invalid")
    rendered = [name[:width] + tail for name, tail in rows]
    return "\n".join([heading, *rendered, pending])


def _queue_response(value):
    """Queue admission/status is not proof of recipient delivery, even for sent rows."""
    if not isinstance(value, dict):
        raise WorkflowError("filebot_notification_response_invalid")
    if "key" in value:
        if not isinstance(value["key"], str) or not re.fullmatch(KEY_PATTERN, value["key"]):
            raise WorkflowError("filebot_notification_response_invalid")
        key = value["key"]
        return {**_queue_response({k: v for k, v in value.items() if k != "key"}), "key": key}
    code = value.get("code")
    if code == "report_queued":
        if (
            set(value) - {"code", "delivery_verified"}
            or value.get("delivery_verified") is not False
        ):
            raise WorkflowError("filebot_notification_response_invalid")
    elif code == "report_already_recorded":
        if (
            set(value) - {"code", "state", "delivery_verified"}
            or value.get("state") not in QUEUE_STATES
        ):
            raise WorkflowError("filebot_notification_response_invalid")
    elif code == "report_paused":
        if set(value) - {"code", "delivery_verified"}:
            raise WorkflowError("filebot_notification_response_invalid")
    else:
        raise WorkflowError("filebot_notification_response_invalid")
    return {**value, "delivery_verified": False}


def _probe_response(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"code", "delivery_verified"}
        or value.get("code") not in {"notification_ready", "notification_paused"}
        or value.get("delivery_verified") is not False
    ):
        raise WorkflowError("filebot_notification_probe_invalid")
    return value


class NotificationBroker:
    def __init__(self, settings: NotifyWireSettings, chat_loader):
        self.settings = settings
        self._chat = chat_loader

    def dispatch(self, data, *, authenticated_principal):
        if (
            not self.settings.enabled
            or authenticated_principal != self.settings.enrolled_principal
            or not isinstance(data, dict)
            or data.get("worker_binding") != self.settings.worker_binding
        ):
            raise WorkflowError("filebot_notification_refused")
        if data.get("action") == "probe" and set(data) == {"action", "worker_binding"}:
            chat = self._chat()
            with chat.connect() as connection:
                row = connection.execute(
                    "SELECT paused FROM pao_chat.settings WHERE id=1 FOR SHARE"
                ).fetchone()
                chat._verify(connection)
                if not row or type(row.get("paused")) is not bool:
                    raise WorkflowError("filebot_notification_probe_invalid")
            return _probe_response(
                {
                    "code": "notification_paused" if row["paused"] else "notification_ready",
                    "delivery_verified": False,
                }
            )
        identity = {"action", "worker_binding", "key"}
        if not isinstance(data.get("key"), str) or not re.fullmatch(KEY_PATTERN, data["key"]):
            raise WorkflowError("filebot_notification_payload_refused")
        if data.get("action") == "notify" and set(data) == identity | {"text"}:
            _validate_message(data["key"], data["text"])
            text = OUTAGE_TEXT
        elif data.get("action") == "summary" and set(data) == identity | {
            "cards",
            "held",
            "waiting",
            "uncertain",
        }:
            text = render_summary(
                data["cards"],
                data["held"],
                data["waiting"],
                data["uncertain"],
                allowed_card_ids=self.settings.allowed_card_ids,
            )
        else:
            raise WorkflowError("filebot_notification_payload_refused")
        # This loader has no token reference, recipient parameter, schema installer,
        # model provider or sender. enqueue_control re-verifies the DB owner binding.
        return {
            **_queue_response(enqueue_control(self._chat(), data["key"], text)),
            "key": data["key"],
        }


def load_owner_chat(chat_settings_file: Path) -> ChatStore:
    """Read only private TOML/owner/DSN; never load tokens or install/reset a schema."""
    # Deliberately do NOT instantiate ChatConfig: that class loads a Telegram token.
    config = tomllib.loads(private_text(chat_settings_file))
    for field in ("owner_file", "database_url_file"):
        if not isinstance(config.get(field), str) or not config[field]:
            raise WorkflowError("filebot_notification_chat_settings_invalid")
    owner = json.loads(private_text(Path(config["owner_file"])))
    if (
        not isinstance(owner, dict)
        or set(owner) != {"user_id", "chat_id", "next_offset"}
        or type(owner["next_offset"]) is not int
        or not 0 <= owner["next_offset"] < 2**63
    ):
        raise WorkflowError("filebot_notification_owner_invalid")
    return ChatStore(
        private_text(Path(config["database_url_file"])),
        Owner(owner["user_id"], owner["chat_id"]),
    )


def load_broker(path):
    settings = NotifyWireSettings.model_validate_json(private_text(path))
    return NotificationBroker(settings, lambda: load_owner_chat(Path(settings.chat_settings_file)))


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise WorkflowError("filebot_notification_duplicate_field")
        value[key] = item
    return value


class NotificationSSHClient:
    """One finite request; uncertain queue admission is retried only with the SAME key.

    No automatic retry, direct send, token, recipient, shell expression or URL exists.
    The server's existing enqueue_control identity check makes later same-key requests
    idempotent, including sending/uncertain rows. This never reports actual delivery.
    """

    def __init__(self, settings: NotificationSSHSettings):
        self.settings = settings

    def enqueue(self, key, text):
        _validate_message(key, text)
        return self._call({"action": "notify", "key": key, "text": text})

    def probe(self):
        """Current owner/schema/pause readiness only; no outbox write or phone-send proof."""
        return self._call({"action": "probe"})

    def summary(self, key, *, cards, held, waiting, uncertain):
        if not isinstance(key, str) or not re.fullmatch(KEY_PATTERN, key):
            raise WorkflowError("filebot_notification_payload_refused")
        # Structural local validation is not server authority: the server separately
        # enforces its private card allowlist and renders the only permitted text.
        if not isinstance(cards, tuple):
            raise WorkflowError("filebot_summary_invalid")
        identifiers = {
            card["card_id"]
            for card in cards
            if isinstance(card, dict) and isinstance(card.get("card_id"), str)
        }
        render_summary(cards, held, waiting, uncertain, allowed_card_ids=identifiers)
        return self._call(
            {
                "action": "summary",
                "key": key,
                "cards": cards,
                "held": held,
                "waiting": waiting,
                "uncertain": uncertain,
            }
        )

    def _call(self, payload):
        raw = json.dumps(
            {**payload, "worker_binding": self.settings.worker_binding}, separators=(",", ":")
        ).encode()
        if len(raw) > REQUEST_LIMIT:
            raise WorkflowError("filebot_notification_request_quota")
        try:
            result = subprocess.run(
                [
                    "ssh",
                    "-T",
                    "-oBatchMode=yes",
                    "-oStrictHostKeyChecking=yes",
                    "-oIdentitiesOnly=yes",
                    "-oConnectTimeout=10",
                    self.settings.ssh_alias,
                    "pao-filebot-notify-wire",
                ],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=self.settings.timeout_seconds,
                check=False,
                **background_options(),
            )
            if result.returncode or len(result.stdout) > RESPONSE_LIMIT:
                raise WorkflowError("filebot_notification_pending")
            value = json.loads(result.stdout, object_pairs_hook=_unique_object)
            if payload["action"] == "probe":
                return _probe_response(value)
            if not isinstance(value, dict) or value.get("key") != payload["key"]:
                raise WorkflowError("filebot_notification_pending")
            return _queue_response(value)
        except Exception:  # noqa: BLE001 -- SSH/configuration/DB details never enter reports
            raise WorkflowError("filebot_notification_pending") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--principal", required=True)
    args = parser.parse_args()
    try:
        if (
            not os.environ.get("SSH_CONNECTION")
            or os.environ.get("SSH_ORIGINAL_COMMAND") != "pao-filebot-notify-wire"
        ):
            raise WorkflowError("filebot_notification_forced_ssh_required")
        raw = sys.stdin.buffer.read(REQUEST_LIMIT + 1)
        if len(raw) > REQUEST_LIMIT:
            raise WorkflowError("filebot_notification_request_quota")
        data = json.loads(raw, object_pairs_hook=_unique_object)
        result = load_broker(args.settings).dispatch(data, authenticated_principal=args.principal)
        output = json.dumps(result)
        if len(output.encode()) > RESPONSE_LIMIT:
            raise WorkflowError("filebot_notification_response_quota")
        print(output, flush=True)
        return 0
    except Exception:  # noqa: BLE001 -- do not expose token/DSN/owner/source/config details
        print('{"code":"filebot_notification_stopped","delivery_verified":false}', flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
