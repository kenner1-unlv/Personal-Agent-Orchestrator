"""Synthetic private standing-scope tests; no token, mail or real network."""

import hashlib
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pao.chat_identity import Owner
from pao.chat_rag_config import RetrievalBinding, RetrievalPolicy, connect_retrieval


def private(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


@pytest.fixture
def config(tmp_path):
    owner = Owner(101, 202)
    owner_path = private(
        tmp_path / "owner.json", json.dumps({"user_id": 101, "chat_id": 202, "next_offset": 0})
    )
    settings = private(tmp_path / "settings.toml", 'model="synthetic"')
    reader = private(tmp_path / "reader", "synthetic-private-reader")
    policy = RetrievalPolicy(
        enabled=True,
        scope_id=uuid4(),
        database_url_file=str(reader),
        archive_root=str(tmp_path),
        owner_binding_sha256=hashlib.sha256(owner_path.read_text().strip().encode()).hexdigest(),
    )
    policy_path = private(tmp_path / "policy.json", policy.model_dump_json())
    return SimpleNamespace(
        owner_file=owner_path,
        settings_file=settings,
        settings_sha256=hashlib.sha256(settings.read_text().strip().encode()).hexdigest(),
        retrieval_settings_file=policy_path,
        owner=lambda: (owner, 0),
        reader_file=reader,
        policy=policy,
    )


def test_unconfigured_chat_preserves_original_provider():
    provider = object()
    assert connect_retrieval(SimpleNamespace(retrieval_settings_file=None), provider) is provider


def test_policy_swap_during_read_cannot_bless_old_enabled_scope(config, monkeypatch):
    from pao import chat_rag_config as module

    original = module.private_text
    swapped = False

    def read(path):
        nonlocal swapped
        value = original(path)
        if path == config.retrieval_settings_file and not swapped:
            swapped = True
            path.write_text(config.policy.model_copy(update={"enabled": False}).model_dump_json())
        return value

    monkeypatch.setattr(module, "private_text", read)
    binding = RetrievalBinding(config, Owner(101, 202))
    with pytest.raises(ValueError):
        binding.check()


def test_settings_parsed_before_replacement_cannot_be_blessed(config):
    config.settings_file.write_text('model="replacement"')
    with pytest.raises(ValueError, match="retrieval_settings_binding"):
        RetrievalBinding(config, Owner(101, 202))


def test_retrieval_cannot_bind_new_owner_while_chat_store_uses_previous_owner(config):
    # Valid policy for the current file still cannot authorize a different runtime recipient.
    with pytest.raises(ValueError, match="retrieval_owner_binding"):
        connect_retrieval(config, object(), runtime_owner=Owner(303, 404))


def test_configured_retrieval_requires_explicit_runtime_owner(config):
    with pytest.raises(ValueError, match="retrieval_owner_binding"):
        connect_retrieval(config, object())


def test_reader_credential_swap_cannot_change_connection_snapshot(config, monkeypatch):
    from pao import chat_rag_config as module

    original = module.private_text
    swapped = False

    def read(path):
        nonlocal swapped
        value = original(path)
        if path == config.reader_file and not swapped:
            swapped = True
            path.write_text("different-synthetic-reader")
        return value

    monkeypatch.setattr(module, "private_text", read)
    binding = RetrievalBinding(config, Owner(101, 202))
    assert binding.reader_secret.get_secret_value() == "synthetic-private-reader"
    assert "synthetic-private-reader" not in repr(binding.reader_secret)
    with pytest.raises(ValueError):
        binding.check()


@pytest.mark.parametrize("pause_during_model", [False, True])
def test_existing_conversation_routes_verified_evidence_and_honors_pause(pause_during_model):
    from pao.chat import Conversation
    from pao.chat_evidence import EvidenceProvider
    from pao.context import ContextSettings
    from tests.test_retrieval_packet import hits, profile

    evidence = hits(1, "Synthetic PO715 delivery is 14 May 2027.")
    captured, sent = [], []

    class Store:
        owner = Owner(101, 202)
        paused = False
        reply = None

        def claim(self):
            return {"update_id": 1, "model_attempts": 1}

        def history(self, _id):
            return [
                {"role": "assistant", "content": "WRONG_OLD_FACT"},
                {"role": "user", "content": "When is PO715 delivery?"},
            ]

        def finish(self, _id, answer, *, attempt, evidence=False):
            assert attempt == 1
            assert evidence is True
            if self.paused:
                return False
            self.reply = answer
            return True

        def outgoing(self):
            return None if self.reply is None else {"update_id": 1, "reply": self.reply}

        def delivered(self, _id, receipt):
            assert receipt == 42

    store = Store()

    class Base:
        context = ContextSettings(resident_context_tokens=16384, interactive=profile())

        def reply(self, messages):
            captured.extend(messages)
            if pause_during_model:
                store.paused = True
            return json.dumps({"status": "answered", "answer": "14 May 2027.", "citations": ["C1"]})

    reader = SimpleNamespace(
        search=lambda q, limit: ("a" * 64, evidence), assert_current=lambda s: True
    )
    transport = SimpleNamespace(send=lambda owner, text: sent.append(text) or 42)
    provider = EvidenceProvider(Base(), reader, lambda: None)
    conversation = Conversation(store, provider, transport)
    assert conversation.generate_once() is (not pause_during_model)
    assert conversation.send_once() is (not pause_during_model)
    assert "WRONG_OLD_FACT" not in json.dumps(captured)
    if not pause_during_model:
        assert len(sent) == 1 and "14 May 2027" in sent[0]
        assert (
            evidence[0]["message_id"] not in sent[0] and evidence[0]["body_sha256"] not in sent[0]
        )
        assert (
            evidence[0]["message_id"] in store.reply and evidence[0]["body_sha256"] in store.reply
        )


def test_default_disabled_and_unknown_fields(config):
    raw = json.loads(config.policy.model_dump_json())
    raw.pop("enabled")
    assert RetrievalPolicy.model_validate_json(json.dumps(raw)).enabled is False
    raw["cloud_fallback"] = True
    with pytest.raises(ValueError):
        RetrievalPolicy.model_validate_json(json.dumps(raw))


@pytest.mark.parametrize(
    "field", ["retrieval_settings_file", "settings_file", "owner_file", "reader_file"]
)
def test_changed_trusted_file_revokes_binding(config, field):
    binding = RetrievalBinding(config, Owner(101, 202))
    binding.check()
    path = getattr(config, field)
    path.write_text(path.read_text() + " changed")
    with pytest.raises(ValueError, match="retrieval_scope_unavailable"):
        binding.check()


def test_disabled_and_owner_mismatch_fail_closed(config):
    config.retrieval_settings_file.write_text(
        config.policy.model_copy(update={"enabled": False}).model_dump_json()
    )
    binding = RetrievalBinding(config, Owner(101, 202))
    with pytest.raises(ValueError):
        binding.check()
    config.owner_file.write_text("{}")
    with pytest.raises(ValueError, match="retrieval_owner_binding"):
        RetrievalBinding(config, Owner(101, 202))


def test_current_owner_change_revokes_without_modifying_binding_files(config):
    binding = RetrievalBinding(config, Owner(101, 202))
    config.owner = lambda: (Owner(303, 404), 0)
    with pytest.raises(ValueError):
        binding.check()


def test_factory_wires_only_explicit_reader_scope(config, monkeypatch):
    from pao import chat_evidence, chat_retrieval

    calls = []
    monkeypatch.setattr(chat_retrieval, "RagReader", lambda *args: calls.append(args) or "reader")
    monkeypatch.setattr(chat_evidence, "EvidenceProvider", lambda *args: args)
    base = object()
    actual = connect_retrieval(config, base, runtime_owner=Owner(101, 202))
    assert actual[:2] == (base, "reader")
    actual[2]()
    assert calls == [("synthetic-private-reader", config.policy.scope_id, config.owner_file.parent)]
