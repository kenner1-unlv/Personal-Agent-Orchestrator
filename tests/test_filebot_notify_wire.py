"""Existing-owner notification queue only; synthetic identity/configuration and no sends."""

import io
import json
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from pao import filebot_notify_wire as wire
from pao.filebot_contracts import WorkflowError
from tests import test_chat_postgres as chat_tests

KEY = "pao-filebot-summary:" + "a" * 64


def settings(**changes):
    return wire.NotifyWireSettings(
        enrolled_principal="worker1",
        worker_binding="b" * 64,
        chat_settings_file="synthetic-settings.toml",
        allowed_card_ids=("card1", "card2"),
        **changes,
    )


def request(**changes):
    return {
        "action": "notify",
        "worker_binding": "b" * 64,
        "key": KEY,
        "text": wire.OUTAGE_TEXT,
        **changes,
    }


def test_default_disabled_or_wrong_principal_never_loads_chat(monkeypatch):
    broker = wire.NotificationBroker(settings(), lambda: pytest.fail("must not load"))
    with pytest.raises(WorkflowError, match="refused"):
        broker.dispatch(request(), authenticated_principal="worker1")
    enabled = wire.NotificationBroker(settings(enabled=True), lambda: pytest.fail("must not load"))
    with pytest.raises(WorkflowError, match="refused"):
        enabled.dispatch(request(), authenticated_principal="other")


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "arbitrary model message"},
        {"key": "other"},
        {"recipient": 999},
        {"principal": "worker1"},
        {"worker_binding": "f" * 64},
        {"action": "send"},
        {"text": wire.OUTAGE_TEXT + "\n"},
        {"text": "x" * 1001},
    ],
)
def test_worker_or_model_payload_cannot_expand_notification(changes):
    broker = wire.NotificationBroker(settings(enabled=True), lambda: pytest.fail("must not load"))
    with pytest.raises(WorkflowError):
        broker.dispatch(request(**changes), authenticated_principal="worker1")


def test_broker_uses_existing_control_enqueue_only(monkeypatch):
    captured = []
    chat = object()

    def enqueue(actual, key, text):
        captured.append((actual, key, text))
        return {"code": "report_queued", "delivery_verified": False}

    monkeypatch.setattr(wire, "enqueue_control", enqueue)
    broker = wire.NotificationBroker(settings(enabled=True), lambda: chat)
    assert broker.dispatch(request(), authenticated_principal="worker1") == {
        "code": "report_queued",
        "delivery_verified": False,
        "key": KEY,
    }
    assert captured == [(chat, KEY, wire.OUTAGE_TEXT)]


def test_token_path_is_never_opened_or_chatconfig_constructed(tmp_path, monkeypatch):
    config = settings(enabled=True).model_copy(
        update={"chat_settings_file": str(tmp_path / "chat.toml")}
    )
    files = {
        str(tmp_path / "wire.json"): config.model_dump_json(),
        str(tmp_path / "chat.toml"): "\n".join(
            [
                f"owner_file={json.dumps(str(tmp_path / 'owner.json'))}",
                f"database_url_file={json.dumps(str(tmp_path / 'database.txt'))}",
                f"token_file={json.dumps(str(tmp_path / 'MUST-NOT-READ-token.txt'))}",
            ]
        ),
        str(tmp_path / "owner.json"): json.dumps(
            {"user_id": 101, "chat_id": 202, "next_offset": 0}
        ),
        str(tmp_path / "database.txt"): "synthetic-disposable-dsn",
    }
    reads = []

    def private(path):
        reads.append(str(path))
        return files[str(path)]

    monkeypatch.setattr(wire, "private_text", private)
    loaded = []
    monkeypatch.setattr(
        wire, "ChatStore", lambda dsn, owner: loaded.append((dsn, owner)) or object()
    )
    monkeypatch.setattr(wire, "enqueue_control", lambda *a: {"code": "report_paused"})
    broker = wire.load_broker(tmp_path / "wire.json")
    assert broker.dispatch(request(), authenticated_principal="worker1")["code"] == "report_paused"
    assert not any("token.txt" in path for path in reads)
    assert loaded[0][0] == "synthetic-disposable-dsn"
    assert loaded[0][1].user_id == 101


def test_typed_summary_is_rendered_server_side_and_private_allowlisted(monkeypatch):
    captured = []
    monkeypatch.setattr(
        wire,
        "enqueue_control",
        lambda chat, key, text: (
            captured.append(text) or {"code": "report_queued", "delivery_verified": False}
        ),
    )
    broker = wire.NotificationBroker(settings(enabled=True), lambda: object())
    payload = {
        "action": "summary",
        "worker_binding": "b" * 64,
        "key": KEY,
        "cards": [{"card_id": "card1", "name": "Synthetic\nSupplier\u202e", "count": 2}],
        "held": 1,
        "waiting": 0,
        "uncertain": 1,
    }
    result = broker.dispatch(payload, authenticated_principal="worker1")
    assert result["delivery_verified"] is False
    assert "Synthetic Supplier: 2 verified - https://trello.com/c/card1" in captured[0]
    assert "Held for review: 1" in captured[0] and "\u202e" not in captured[0]
    payload["cards"][0]["card_id"] = "notapproved"
    with pytest.raises(WorkflowError):
        broker.dispatch(payload, authenticated_principal="worker1")
    assert len(captured) == 1


@pytest.mark.parametrize(
    "cards,held",
    [
        ([{"card_id": "card1", "name": "Supplier", "count": True}], 0),
        ([{"card_id": "card1", "name": "Supplier", "count": 26}], 0),
        ([{"card_id": "card1", "name": "Supplier", "count": 0}], 0),
        ([{"card_id": "card1", "name": "Supplier", "count": 1}] * 2, 0),
        ([{"card_id": "card1", "name": "x" * 121, "count": 1}], 0),
        ([], -1),
        ([], True),
        ([], 100001),
    ],
)
def test_summary_schema_and_counts_fail_closed(cards, held):
    with pytest.raises(WorkflowError):
        wire.render_summary(cards, held, 0, 0, allowed_card_ids={"card1"})


def test_summary_preserves_every_per_card_count_and_link_within_transport_bound():
    cards = tuple({"card_id": str(i) * 64, "name": "x" * 120, "count": 1} for i in range(8))
    text = wire.render_summary(cards, 100000, 0, 1, allowed_card_ids={c["card_id"] for c in cards})
    assert len(text) <= 1000 and "8 attachments verified" in text
    for card in cards:
        assert ": 1 verified - https://trello.com/c/" + card["card_id"] in text
    zero = wire.render_summary((), 0, 0, 0, allowed_card_ids=set())
    assert "No attachments were filed" in zero and "all caught up" not in zero


def test_summary_uses_clean_observed_card_link_and_rejects_auth_query():
    card = {
        "card_id": "card1",
        "name": "Synthetic supplier",
        "count": 1,
        "url": "https://trello.com/c/AbCd1234",
    }
    assert card["url"] in wire.render_summary((card,), 0, 0, 0, allowed_card_ids={"card1"})
    with pytest.raises(ValueError):
        wire.render_summary(
            ({**card, "url": card["url"] + "?token=fixture-only"},),
            0,
            0,
            0,
            allowed_card_ids={"card1"},
        )


@pytest.mark.parametrize(
    "reply",
    [
        {"code": "report_queued", "delivery_verified": False},
        {"code": "report_already_recorded", "state": "uncertain"},
        {"code": "report_already_recorded", "state": "sent"},
        {"code": "report_paused"},
    ],
)
def test_ssh_admits_only_fixed_request_and_never_claims_delivery(monkeypatch, reply):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps({**reply, "key": KEY}).encode())

    monkeypatch.setattr(wire.subprocess, "run", run)
    client = wire.NotificationSSHClient(
        wire.NotificationSSHSettings(ssh_alias="synthetic-orin", worker_binding="b" * 64)
    )
    assert client.enqueue(KEY, wire.OUTAGE_TEXT)["delivery_verified"] is False
    assert calls[0][0][-2:] == ["synthetic-orin", "pao-filebot-notify-wire"]
    assert "-oStrictHostKeyChecking=yes" in calls[0][0]
    assert json.loads(calls[0][1]["input"]) == request()
    client.summary(
        KEY,
        cards=({"card_id": "card1", "name": "Synthetic", "count": 1},),
        held=0,
        waiting=0,
        uncertain=0,
    )
    assert json.loads(calls[1][1]["input"])["action"] == "summary"


@pytest.mark.parametrize("case", ["timeout", "oversize", "badjson", "extra", "delivery", "nonzero"])
def test_uncertain_admission_does_not_retry_or_claim_send(monkeypatch, case):
    calls = []

    def run(*args, **kwargs):
        calls.append(True)
        if case == "timeout":
            raise subprocess.TimeoutExpired("synthetic", 30)
        value = {"code": "report_queued", "delivery_verified": case == "delivery", "key": KEY}
        if case == "extra":
            value["token"] = "synthetic-private-value"
        raw = (
            b"x" * (wire.RESPONSE_LIMIT + 1)
            if case == "oversize"
            else b"bad"
            if case == "badjson"
            else json.dumps(value).encode()
        )
        return SimpleNamespace(returncode=1 if case == "nonzero" else 0, stdout=raw)

    monkeypatch.setattr(wire.subprocess, "run", run)
    client = wire.NotificationSSHClient(
        wire.NotificationSSHSettings(ssh_alias="synthetic-orin", worker_binding="b" * 64)
    )
    with pytest.raises(WorkflowError, match="pending"):
        client.enqueue(KEY, wire.OUTAGE_TEXT)
    assert calls == [True]


def test_cli_wrong_or_missing_forced_command_stops_before_loading(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["wire", "--settings", "synthetic", "--principal", "worker1"])
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(wire, "load_broker", lambda path: pytest.fail("must not load"))
    assert wire.main() == 1
    assert json.loads(capsys.readouterr().out)["delivery_verified"] is False


def test_cli_forced_command_roundtrip(monkeypatch, capsys):
    broker = wire.NotificationBroker(settings(enabled=True), lambda: object())
    monkeypatch.setattr(
        wire, "enqueue_control", lambda *a: {"code": "report_queued", "delivery_verified": False}
    )
    monkeypatch.setattr(wire, "load_broker", lambda path: broker)
    monkeypatch.setattr(sys, "argv", ["wire", "--settings", "synthetic", "--principal", "worker1"])
    monkeypatch.setenv("SSH_CONNECTION", "synthetic-metadata")
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", "pao-filebot-notify-wire")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(request()).encode())))
    assert wire.main() == 0
    assert json.loads(capsys.readouterr().out)["code"] == "report_queued"


@pytest.fixture
def chat_store():
    yield from chat_tests.store.__wrapped__()


@pytest.mark.integration
def test_actual_existing_outbox_dedup_pause_owner_and_uncertain_without_send(chat_store):
    broker = wire.NotificationBroker(settings(enabled=True), lambda: chat_store)
    assert broker.dispatch(request(), authenticated_principal="worker1")["code"] == "report_queued"
    assert broker.dispatch(request(), authenticated_principal="worker1")["state"] == "ready"
    assert chat_store.outgoing() is not None
    chat_store.recover()
    assert broker.dispatch(request(), authenticated_principal="worker1")["state"] == "uncertain"
    assert chat_store.outgoing() is None
    with chat_store.connect() as connection:
        connection.execute("UPDATE pao_chat.settings SET paused=true")
    assert (
        broker.dispatch(
            request(key="pao-filebot-summary:" + "c" * 64), authenticated_principal="worker1"
        )["code"]
        == "report_paused"
    )


@pytest.mark.parametrize("paused", [False, True])
def test_probe_reads_owner_pause_only_and_never_enqueues(monkeypatch, paused):
    queries = []
    verified = []

    class Chat:
        @contextmanager
        def connect(self):
            class Connection:
                def execute(self, sql):
                    queries.append(sql)
                    assert sql.startswith("SELECT") and "inbox" not in sql
                    return self

                def fetchone(self):
                    return {"paused": paused}

            yield Connection()

        def _verify(self, connection):
            verified.append(True)

    monkeypatch.setattr(wire, "enqueue_control", lambda *a: pytest.fail("probe never enqueues"))
    broker = wire.NotificationBroker(settings(enabled=True), Chat)
    result = broker.dispatch(
        {"action": "probe", "worker_binding": "b" * 64}, authenticated_principal="worker1"
    )
    assert result == {
        "code": "notification_paused" if paused else "notification_ready",
        "delivery_verified": False,
    }
    assert len(queries) == 1 and verified == [True]


def test_probe_cannot_add_recipient_or_key_or_bypass_principal():
    broker = wire.NotificationBroker(settings(enabled=True), lambda: pytest.fail("must not load"))
    with pytest.raises(WorkflowError):
        broker.dispatch(
            {"action": "probe", "worker_binding": "b" * 64, "recipient": 999},
            authenticated_principal="worker1",
        )
    with pytest.raises(WorkflowError):
        broker.dispatch(
            {"action": "probe", "worker_binding": "b" * 64}, authenticated_principal="other"
        )


@pytest.mark.parametrize("code", ["notification_ready", "notification_paused"])
def test_client_probe_validates_keyless_readiness_without_delivery_claim(monkeypatch, code):
    calls = []

    def run(args, **kwargs):
        calls.append(json.loads(kwargs["input"]))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "code": code,
                    "delivery_verified": False,
                }
            ).encode(),
        )

    monkeypatch.setattr(wire.subprocess, "run", run)
    client = wire.NotificationSSHClient(
        wire.NotificationSSHSettings(
            ssh_alias="synthetic-orin",
            worker_binding="b" * 64,
        )
    )
    assert client.probe() == {"code": code, "delivery_verified": False}
    assert calls == [{"action": "probe", "worker_binding": "b" * 64}]


@pytest.mark.parametrize(
    "value",
    [
        {"code": "report_queued", "delivery_verified": False},
        {"code": "notification_ready", "delivery_verified": True},
        {"code": "notification_ready", "delivery_verified": False, "key": KEY},
    ],
)
def test_probe_rejects_queued_delivery_or_extra_response(monkeypatch, value):
    monkeypatch.setattr(
        wire.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout=json.dumps(value).encode(),
        ),
    )
    client = wire.NotificationSSHClient(
        wire.NotificationSSHSettings(
            ssh_alias="synthetic-orin",
            worker_binding="b" * 64,
        )
    )
    with pytest.raises(WorkflowError, match="pending"):
        client.probe()


@pytest.mark.integration
def test_probe_real_owner_schema_pause_read_does_not_create_outbox_rows(chat_store):
    broker = wire.NotificationBroker(settings(enabled=True), lambda: chat_store)
    payload = {"action": "probe", "worker_binding": "b" * 64}
    assert (
        broker.dispatch(payload, authenticated_principal="worker1")["code"] == "notification_ready"
    )
    with chat_store.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 0
        connection.execute("UPDATE pao_chat.settings SET paused=true")
    assert (
        broker.dispatch(payload, authenticated_principal="worker1")["code"] == "notification_paused"
    )
    with chat_store.connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM pao_chat.inbox").fetchone()["n"] == 0
