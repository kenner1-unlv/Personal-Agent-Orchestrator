"""Synthetic one-shot bot delivery tests. No token, mail, model, database, or network calls."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr

from pao.chat_identity import Owner
from pao.chat_transport import BoundaryError, RetryLater

BODY = "SYNTHETIC_PRIVATE_EMAIL_BODY"
SUBJECT = "SYNTHETIC_SUBJECT_NOT_FOR_OUTPUT"
HANDLE = "SYNTHETIC_READER_HANDLE_NOT_FOR_OUTPUT"
TOKEN = "SYNTHETIC_TOKEN_NOT_FOR_OUTPUT"
USER_ID = 76543210987654321
CHAT_ID = 87654321098765432
SNAPSHOT = "a" * 64


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def private_file(path, raw):
    path.write_bytes(raw)
    path.chmod(0o600)
    return path


class Selection:
    status = "selected"
    snapshot_sha256 = SNAPSHOT
    citation_verified = True
    message_text = SUBJECT + "\n" + BODY + "\nSynthetic verified source reference."

    def safe_summary(self):
        # The application must not blindly forward this object into its public summary.
        return {
            "selection_status": self.status,
            "citation_verified": self.citation_verified,
            "private_extra": BODY,
        }


class Harness:
    def __init__(self, module, tmp_path):
        self.module = module
        self.root = tmp_path
        tmp_path.chmod(0o700)
        self.owner_file = private_file(
            tmp_path / "paired-owner.json",
            json.dumps({"user_id": USER_ID, "chat_id": CHAT_ID, "next_offset": 0}).encode(),
        )
        self.token_file = tmp_path / "must-not-be-opened-token"
        self.settings = private_file(
            tmp_path / "synthetic-chat.toml",
            (
                f'owner_file="{self.owner_file.as_posix()}"\n'
                f'token_file="{self.token_file.as_posix()}"\n'
                'database_url_file="/synthetic/not-consumed"\n'
                'base_url="http://127.0.0.1:11434"\n'
                'model="synthetic-unused"\n'
            ).encode(),
        )
        self.reader = private_file(tmp_path / "synthetic-reader", HANDLE.encode())
        self.cache, self.archive = tmp_path / "cache", tmp_path / "archive"
        self.cache.mkdir(mode=0o700)
        self.archive.mkdir(mode=0o700)
        self.grant_id = uuid4()
        self.data = {
            "version": 1,
            "grant_id": str(self.grant_id),
            "enabled": True,
            "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
            "scope_id": str(uuid4()),
            "sender_query": "Synthetic Riley",
            "reader_database_url_file": str(self.reader),
            "cache_root": str(self.cache),
            "archive_root": str(self.archive),
            "bootstrap_trial_root": None,
            "chat_settings_file": str(self.settings),
            "chat_settings_sha256": sha(self.settings.read_bytes()),
            "owner_file": str(self.owner_file),
            "owner_binding_sha256": sha(self.owner_file.read_bytes()),
        }
        self.grant = tmp_path / "one-shot-grant.json"
        self.write_grant()
        self.selection = Selection()
        self.selector_calls = 0
        self.current_calls = 0
        self.config_calls = 0
        self.factory_calls = 0
        self.send_calls = []
        self.closed = 0
        self.selector_hook = None
        self.config_hook = None
        self.current = True
        self.send_error = None
        self.owner = Owner(USER_ID, CHAT_ID)
        self.config = SimpleNamespace(
            owner_file=self.owner_file, token=SecretStr(TOKEN), owner=lambda: (self.owner, 0)
        )

    @property
    def claim(self):
        return self.owner_file.parent / "email-trial-claims" / (str(self.grant_id) + ".json")

    def write_grant(self):
        private_file(self.grant, json.dumps(self.data).encode())

    def selector(self, *args, **kwargs):
        self.selector_calls += 1
        assert args[0] == HANDLE
        assert kwargs["sender_query"] == "Synthetic Riley"
        if self.selector_hook:
            self.selector_hook()
        return self.selection

    def current_check(self, *args, **kwargs):
        self.current_calls += 1
        if isinstance(self.current, Exception):
            raise self.current
        return self.current

    def config_factory(self, path):
        self.config_calls += 1
        assert self.selector_calls > 0  # token/config consumption must follow selection
        assert str(path) == str(self.settings)
        assert not self.token_file.exists()  # no actual token was provisioned/read
        if self.config_hook:
            self.config_hook()
        return self.config

    def transport_factory(self, token):
        self.factory_calls += 1
        assert token is self.config.token
        outer = self

        class Transport:
            def send(self, chat_id, text):
                state = json.loads(outer.claim.read_text())
                assert state["state"] == "send_started"  # persisted BEFORE external call
                outer.send_calls.append((chat_id, text))
                assert chat_id == CHAT_ID and text == outer.selection.message_text
                if outer.send_error:
                    raise outer.send_error
                return 98765

            def close(self):
                outer.closed += 1

        return Transport()

    def run(self, grant=None):
        return self.module.run_trial(
            grant or self.grant,
            selector=self.selector,
            current_check=self.current_check,
            config_factory=self.config_factory,
            transport_factory=self.transport_factory,
        )


@pytest.fixture
def harness(tmp_path, monkeypatch):
    import socket

    def blocked_connect(*_args, **_kwargs):
        pytest.fail("Synthetic one-shot tests must never make network calls")

    monkeypatch.setattr(socket.socket, "connect", blocked_connect)
    from pao import email_trial

    return Harness(email_trial, tmp_path)


def assert_safe(result, capsys):
    assert isinstance(result, dict)
    captured = capsys.readouterr()
    output = json.dumps(result) + captured.out + captured.err
    for secret in (BODY, SUBJECT, HANDLE, TOKEN, str(USER_ID), str(CHAT_ID)):
        assert secret not in output


def test_one_attempt_confirms_delivery_without_public_private_content(harness, capsys):
    result = harness.run()
    assert result["code"] == "email_trial_sent"
    assert result["delivery_confirmed"] is True and result["citation_verified"] is True
    assert result["selection_status"] == "selected"
    assert harness.selector_calls == harness.config_calls == len(harness.send_calls) == 1
    assert harness.closed == 1
    assert json.loads(harness.claim.read_text())["state"] == "sent"
    assert_safe(result, capsys)
    second = harness.run()
    assert second["code"] == "email_trial_used"
    assert harness.selector_calls == len(harness.send_calls) == 1
    assert_safe(second, capsys)


def test_copying_grant_file_does_not_bypass_stable_owner_claim(harness):
    assert harness.run()["code"] == "email_trial_sent"
    other = harness.root / "another-folder"
    other.mkdir(mode=0o700)
    copied = private_file(other / "copied-grant.json", harness.grant.read_bytes())
    assert harness.run(copied)["code"] == "email_trial_used"
    assert len(harness.send_calls) == harness.selector_calls == 1


@pytest.mark.parametrize(
    "change,code",
    [
        ({"enabled": False}, "email_trial_disabled"),
        (
            {"expires_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()},
            "email_trial_expired",
        ),
    ],
)
def test_disabled_or_expired_grant_never_selects_or_opens_config(harness, change, code):
    harness.data.update(change)
    harness.write_grant()
    result = harness.run()
    assert result["code"] == code
    assert harness.selector_calls == harness.config_calls == harness.factory_calls == 0


@pytest.mark.parametrize("target", ["settings", "owner"])
def test_raw_binding_change_rejected_before_claim_or_token(harness, target):
    path = harness.settings if target == "settings" else harness.owner_file
    path.write_bytes(path.read_bytes() + b"\n")  # same semantics, different approved bytes
    result = harness.run()
    assert result["code"] == "email_trial_binding_changed"
    assert not harness.claim.exists()
    assert harness.selector_calls == harness.config_calls == 0


def test_owner_swap_during_selection_cannot_redirect_delivery(harness, capsys):
    def swap():
        harness.owner_file.write_text(
            json.dumps({"user_id": USER_ID + 1, "chat_id": CHAT_ID + 1, "next_offset": 0})
        )

    harness.selector_hook = swap
    result = harness.run()
    assert result["code"] == "email_trial_binding_changed"
    assert harness.config_calls == 0 and not harness.send_calls
    assert harness.run()["code"] in {"email_trial_used", "email_trial_binding_changed"}
    assert_safe(result, capsys)


def test_source_becomes_stale_before_send_without_opening_token(harness):
    harness.current = False
    result = harness.run()
    assert result["code"] == "email_trial_stale"
    assert harness.config_calls == harness.factory_calls == 0
    assert harness.run()["code"] == "email_trial_used"


def test_source_current_check_error_is_safe_and_never_falls_back(harness, capsys):
    harness.current = RuntimeError(BODY + HANDLE)
    result = harness.run()
    assert result["code"] in {"email_trial_stale", "email_trial_failed"}
    assert not harness.send_calls and harness.config_calls == 0
    assert harness.run()["code"] == "email_trial_used"
    assert_safe(result, capsys)


@pytest.mark.parametrize("status", ["missing", "ambiguous_sender", "ambiguous_latest"])
def test_missing_or_ambiguous_selection_is_consumed_without_send(harness, status):
    harness.selection = SimpleNamespace(
        status=status, message_text=None, snapshot_sha256=SNAPSHOT, citation_verified=False
    )
    result = harness.run()
    assert result["code"] != "email_trial_sent"
    assert harness.config_calls == harness.factory_calls == 0
    assert harness.run()["code"] == "email_trial_used"
    assert harness.selector_calls == 1


def test_unverified_selected_citation_cannot_open_token_or_send(harness):
    harness.selection.citation_verified = False
    result = harness.run()
    assert result["code"] != "email_trial_sent"
    assert harness.config_calls == 0 and not harness.send_calls


def test_config_owner_disagrees_with_bound_owner_file(harness):
    harness.owner = Owner(USER_ID + 1, CHAT_ID + 1)
    result = harness.run()
    assert result["code"] == "email_trial_binding_changed"
    assert harness.factory_calls == 0 and not harness.send_calls


def test_config_owner_path_cannot_select_an_unbound_destination(harness):
    harness.config.owner_file = harness.root / "different-owner.json"
    result = harness.run()
    assert result["code"] == "email_trial_binding_changed"
    assert not harness.send_calls


@pytest.mark.parametrize(
    "error,code,state",
    [
        (BoundaryError("SYNTHETIC_TOKEN_NOT_FOR_OUTPUT"), "email_trial_uncertain", "uncertain"),
        (RetryLater(2), "email_trial_rejected", "rejected"),
    ],
)
def test_ambiguous_or_rejected_send_is_durable_and_never_retried(
    harness,
    capsys,
    error,
    code,
    state,
):
    harness.send_error = error
    result = harness.run()
    assert result["code"] == code and result["delivery_confirmed"] is False
    assert json.loads(harness.claim.read_text())["state"] == state
    assert_safe(result, capsys)
    second = harness.run()
    assert second["code"] == "email_trial_used"
    assert len(harness.send_calls) == 1 and harness.selector_calls == 1
    claim = harness.claim.read_text()
    assert BODY not in claim and TOKEN not in claim and SUBJECT not in claim


def test_selection_failure_consumes_claim_before_any_private_config(harness, capsys):
    def fail():
        assert harness.claim.is_file()
        raise RuntimeError(SUBJECT + HANDLE)

    harness.selector_hook = fail
    result = harness.run()
    assert result["code"] == "email_trial_failed"
    assert not harness.send_calls and harness.config_calls == 0
    assert harness.run()["code"] == "email_trial_used"
    assert_safe(result, capsys)


def test_concurrent_invocations_cannot_double_send(harness):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: harness.run(), range(2)))
    assert sorted(result["code"] for result in results) == ["email_trial_sent", "email_trial_used"]
    assert harness.selector_calls == len(harness.send_calls) == 1


def test_grant_disabled_during_config_is_consumed_without_send(harness):
    original = harness.grant.read_bytes()

    def disable():
        harness.data["enabled"] = False
        harness.write_grant()

    harness.config_hook = disable
    result = harness.run()
    assert result["code"] in {"email_trial_binding_changed", "email_trial_disabled"}
    assert not harness.send_calls and harness.claim.exists()
    # Restoring the originally approved bytes does not restore the consumed one-shot authority.
    private_file(harness.grant, original)
    assert harness.run()["code"] == "email_trial_used"
    assert harness.selector_calls == 1 and not harness.send_calls


def test_snapshot_moves_during_config_and_final_check_prevents_send(harness):
    harness.config_hook = lambda: setattr(harness, "current", False)
    result = harness.run()
    assert result["code"] == "email_trial_stale"
    assert not harness.send_calls
    assert harness.run()["code"] == "email_trial_used"


@pytest.mark.parametrize("truthy_or_missing", [None, 1, "true"])
def test_current_check_requires_exact_true_not_truthiness(harness, truthy_or_missing):
    harness.current = truthy_or_missing
    result = harness.run()
    assert result["code"] == "email_trial_stale"
    assert harness.config_calls == 0 and not harness.send_calls


def test_omitted_enable_is_disabled_and_overlong_lifetime_is_not_authority(harness):
    del harness.data["enabled"]
    harness.write_grant()
    assert harness.run()["code"] == "email_trial_disabled"
    assert harness.selector_calls == 0
    harness.data["enabled"] = True
    harness.data["expires_at"] = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    harness.write_grant()
    assert harness.run()["code"] != "email_trial_sent"
    assert harness.selector_calls == harness.config_calls == 0


@pytest.mark.parametrize("preexisting_directory", [False, True])
def test_claim_parent_directory_is_synced_before_exclusive_claim_and_send(
    harness,
    monkeypatch,
    preexisting_directory,
):
    if preexisting_directory:
        harness.claim.parent.mkdir(mode=0o700)
    events = []
    original_sync = harness.module.sync_directory
    original_state = harness.module._state
    original_factory = harness.transport_factory

    def sync(path):
        events.append(("sync", path))
        return original_sync(path)

    def state(path, data, *, exclusive=False):
        if exclusive:
            assert ("sync", harness.owner_file.parent) in events
            events.append(("exclusive", path))
        return original_state(path, data, exclusive=exclusive)

    def factory(token):
        wrapped = original_factory(token)

        class Transport:
            def send(self, chat_id, text):
                assert ("sync", harness.owner_file.parent) in events
                assert ("exclusive", harness.claim) in events
                events.append(("send", None))
                return wrapped.send(chat_id, text)

            def close(self):
                wrapped.close()

        return Transport()

    monkeypatch.setattr(harness.module, "sync_directory", sync)
    monkeypatch.setattr(harness.module, "_state", state)
    monkeypatch.setattr(harness, "transport_factory", factory)
    assert harness.run()["code"] == "email_trial_sent"
    parent_sync = events.index(("sync", harness.owner_file.parent))
    exclusive_claim = events.index(("exclusive", harness.claim))
    delivery = events.index(("send", None))
    assert parent_sync < exclusive_claim < delivery
    assert len(harness.send_calls) == 1


def test_claim_parent_sync_failure_prevents_claim_config_and_send(harness, monkeypatch, capsys):
    marker = "SYNTHETIC_PRIVATE_SYNC_ERROR"

    def fail_parent_sync(path):
        assert path == harness.owner_file.parent
        raise OSError(marker + TOKEN)

    def no_claim(*_args, **_kwargs):
        pytest.fail("A failed parent fsync must prevent even an exclusive claim attempt")

    monkeypatch.setattr(harness.module, "sync_directory", fail_parent_sync)
    monkeypatch.setattr(harness.module, "_state", no_claim)
    result = harness.run()
    assert result["code"] == "email_trial_failed"
    assert result["delivery_confirmed"] is False
    assert not harness.claim.exists()
    assert harness.selector_calls == harness.config_calls == harness.factory_calls == 0
    assert harness.send_calls == []
    assert marker not in json.dumps(result)
    assert_safe(result, capsys)
