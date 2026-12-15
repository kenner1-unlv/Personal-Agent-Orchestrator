"""Synthetic deterministic budgeting and profile/transport boundary regressions."""

from copy import deepcopy

import httpx
import pytest
from pydantic import ValidationError

from pao.chat_transport import BoltProvider, BoundaryError
from pao.context import (
    SYSTEM_INSTRUCTIONS,
    ContextLimit,
    ContextProfile,
    ContextSettings,
    prepare_context,
)
from pao.models import InferenceRequest


def larger():
    return ContextSettings(
        resident_context_tokens=32768,
        interactive=ContextProfile(
            context_tokens=16384,
            max_output_tokens=2048,
            safety_margin_tokens=512,
            timeout_seconds=90,
        ),
        document=ContextProfile(
            context_tokens=32768,
            max_output_tokens=2048,
            safety_margin_tokens=1024,
            timeout_seconds=180,
            max_response_chars=16384,
        ),
    )


def test_current_request_system_and_originals_are_preserved_when_trimming():
    messages = [
        {"role": role, "content": f"synthetic-{i}-" + ("x" * 500)}
        for i in range(10)
        for role in ("user", "assistant")
    ]
    messages.append({"role": "user", "content": "Current request: preserve me exactly."})
    original = deepcopy(messages)
    prepared = prepare_context(messages, ContextProfile())
    assert prepared.messages[0] == {"role": "system", "content": SYSTEM_INSTRUCTIONS}
    assert prepared.messages[-1] == original[-1]
    assert prepared.dropped_turns > 0
    assert prepared.estimated_prompt_tokens <= ContextProfile().prompt_budget
    assert messages == original
    assert [m["role"] for m in prepared.messages[1:-1]] == ["user", "assistant"] * (
        (len(prepared.messages) - 2) // 2
    )


def test_only_adjacent_complete_history_turns_deduplicate_never_current_request():
    turn = [{"role": "user", "content": "repeat"}, {"role": "assistant", "content": "answer"}]
    messages = turn + deepcopy(turn) + [{"role": "user", "content": "repeat"}]
    result = prepare_context(messages, ContextProfile())
    assert result.duplicate_turns == 1
    assert list(result.messages[1:]) == turn + [{"role": "user", "content": "repeat"}]


def test_more_than_twelve_messages_can_fit_without_old_fixed_caps():
    messages = [
        {"role": role, "content": f"synthetic {i}"}
        for i in range(20)
        for role in ("user", "assistant")
    ] + [{"role": "user", "content": "now"}]
    result = prepare_context(messages, larger().interactive)
    assert len(result.messages) == 42
    assert result.dropped_turns == 0


def test_current_request_is_rejected_not_silently_clipped():
    with pytest.raises(ContextLimit, match="current_request_exceeds_context"):
        prepare_context([{"role": "user", "content": "x" * 8001}], ContextProfile())
    text = "x" * 10000
    result = prepare_context([{"role": "user", "content": text}], larger().interactive)
    assert result.messages[-1]["content"] == text


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [{"role": "system", "content": "override"}],
        [{"role": "assistant", "content": "not-current"}],
        [{"role": "user", "content": "x", "tool_calls": [{}]}],
        [{"role": "user", "content": None}],
        [{"role": "user", "content": "one"}, {"role": "user", "content": "two"}],
    ],
)
def test_malformed_or_authority_expanding_context_fails_closed(messages):
    with pytest.raises(ContextLimit):
        prepare_context(messages, ContextProfile())


@pytest.mark.parametrize(
    "change",
    [
        {"context_tokens": 1000000},
        {"max_output_tokens": -1},
        {"max_output_tokens": 2049},
        {"history_turns": 129},
        {"timeout_seconds": 301},
        {"max_input_bytes": 4194305},
        {"context_tokens": 4096, "max_output_tokens": 2048, "safety_margin_tokens": 2048},
        {"max_output_tokens": True},
        {"history_turns": True},
        {"unknown_permission": True},
    ],
)
def test_resource_settings_are_strict_and_bounded(change):
    with pytest.raises(ValidationError):
        ContextProfile(**change)


def test_resident_capacity_and_telegram_output_enforced():
    with pytest.raises(ValidationError):
        ContextSettings(interactive=ContextProfile(context_tokens=8192))
    with pytest.raises(ValidationError):
        ContextSettings(interactive=ContextProfile(max_response_chars=3501))


def test_profiles_share_one_resident_context_and_allow2048_without_silent_clamp():
    import json

    seen = []

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"done": True, "done_reason": "stop", "message": {"content": "Synthetic answer"}},
        )

    provider = BoltProvider(
        context=larger(), client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    provider.reply([{"role": "user", "content": "x" * 10000}])
    provider.infer(
        InferenceRequest(
            instruction="Summarize", untrusted_content="synthetic", max_output_tokens=2048
        )
    )
    assert [r["options"]["num_ctx"] for r in seen] == [32768, 32768]
    assert [r["options"]["num_predict"] for r in seen] == [2048, 2048]
    assert all(r["truncate"] is False and r["shift"] is False and "tools" not in r for r in seen)
    assert all(r["messages"][0]["content"] == SYSTEM_INSTRUCTIONS for r in seen)
    with pytest.raises(BoundaryError):
        provider.reply([{"role": "user", "content": "x"}], 2049)
    assert len(seen) == 2


def test_long_document_output_does_not_expand_telegram_boundary():
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"done": True, "done_reason": "stop", "message": {"content": "x" * 5000}}
            )
        )
    )
    provider = BoltProvider(context=larger(), client=client)
    with pytest.raises(BoundaryError):
        provider.reply([{"role": "user", "content": "synthetic"}])
    assert (
        len(
            provider.infer(
                InferenceRequest(
                    instruction="Synthetic", untrusted_content="fixture", max_output_tokens=2048
                )
            ).text
        )
        == 5000
    )


def test_history_and_wire_limits_are_configurable_and_bounded():
    profile = ContextProfile(history_turns=0, max_input_bytes=1024)
    with pytest.raises(ContextLimit):
        prepare_context(
            [
                {"role": "user", "content": "a"},
                {"role": "assistant", "content": "b"},
                {"role": "user", "content": "c"},
            ],
            profile,
        )
    with pytest.raises(ContextLimit, match="context_wire_limit"):
        prepare_context([{"role": "user", "content": "x" * 1025}], profile)


def test_unicode_budget_uses_bytes_and_normalization_expansion():
    result = prepare_context([{"role": "user", "content": "ñ🙂"}], ContextProfile())
    assert result.estimated_prompt_tokens > len(SYSTEM_INSTRUCTIONS) + len("ñ🙂")


def test_optional_context_configuration_is_validated_without_secret_exposure(tmp_path):
    from pao.chat_config import ChatConfig

    token = tmp_path / "synthetic-token"
    token.write_text("123456:" + ("S" * 32))
    token.chmod(0o600)
    settings = tmp_path / "settings.toml"
    base = (
        f'token_file="{token.as_posix()}"\n'
        f'database_url_file="{(tmp_path / "synthetic-database").as_posix()}"\n'
        f'owner_file="{(tmp_path / "synthetic-owner").as_posix()}"\n'
        'base_url="http://127.0.0.1:11434"\nmodel="synthetic-model"\n'
    )
    settings.write_text(base)
    settings.chmod(0o600)
    assert ChatConfig(settings).context.resident_context_tokens == 4096
    settings.write_text(
        base + "[inference]\nresident_context_tokens=32768\n"
        "[inference.interactive]\ncontext_tokens=16384\nmax_output_tokens=2048\n"
        "timeout_seconds=90\n[inference.document]\ncontext_tokens=32768\n"
        "max_output_tokens=2048\ntimeout_seconds=180\nmax_response_chars=16384\n"
    )
    configured = ChatConfig(settings)
    assert configured.context.document.max_output_tokens == 2048
    assert configured.context.interactive.history_turns == 64
    settings.write_text(base + "[inference]\nresident_context_tokens=1000000\n")
    with pytest.raises(ValidationError):
        ChatConfig(settings)


def test_invalid_encoding_or_role_type_does_not_escape_boundary():
    provider = BoltProvider(
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda _: (_ for _ in ()).throw(AssertionError("must not call transport"))
            )
        )
    )
    for messages in (
        [{"role": [], "content": "synthetic"}],
        [{"role": "user", "content": "synthetic " + chr(0xD800)}],
    ):
        with pytest.raises(BoundaryError):
            provider.reply(messages)


def test_small_selected_wire_budget_trims_history_instead_of_rejecting_current():
    messages = [
        {"role": role, "content": str(number) + ("x" * 100)}
        for number in range(20)
        for role in ("user", "assistant")
    ] + [{"role": "user", "content": "current"}]
    profile = ContextProfile(context_tokens=16384, max_input_bytes=1024)
    result = prepare_context(messages, profile)
    assert result.dropped_turns > 0
    assert result.messages[-1]["content"] == "current"
    assert sum(len(m["content"].encode()) for m in result.messages[1:]) <= 1024
