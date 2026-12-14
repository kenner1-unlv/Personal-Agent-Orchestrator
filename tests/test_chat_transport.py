import json

import httpx
import pytest
from pydantic import SecretStr

from pao.chat_identity import Owner
from pao.chat_transport import (
    BoltProvider,
    BoundaryError,
    RetryLater,
    TelegramTransport,
    diagnostic_code,
)
from pao.models import InferenceRequest


def test_delivery_diagnostic_never_serializes_arbitrary_exception_text():
    assert diagnostic_code(BoundaryError("transport_failed")) == "transport_failed"
    assert (
        diagnostic_code(BoundaryError("synthetic-sensitive-url-or-message")) == "unclassified_error"
    )
    assert diagnostic_code(BoundaryError({"private": "synthetic"})) == "unclassified_error"


def test_provider_implements_existing_inference_contract():
    def handler(request):
        assert json.loads(request.content)["options"]["num_predict"] == 128
        return httpx.Response(
            200,
            json={"done": True, "done_reason": "stop", "message": {"content": "Synthetic answer"}},
        )

    provider = BoltProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))
    result = provider.infer(
        InferenceRequest(
            instruction="Summarize", untrusted_content="synthetic", max_output_tokens=128
        )
    )
    assert result.text == "Synthetic answer" and result.provider == "ollama-local"
    assert result.latency_ms >= 0


def update(text="hello", user=101, chat=202, kind="private", **message_fields):
    return {
        "update_id": 1,
        "message": {
            "text": text,
            "from": {"id": user, "is_bot": False},
            "chat": {"id": chat, "type": kind},
            **message_fields,
        },
    }


@pytest.mark.parametrize(
    "value",
    [
        update(user=999),
        update(chat=999),
        update(kind="group"),
        update(user=True),
        update(forward_origin={}),
        update(via_bot={}),
        update(text=""),
        update(text="x" * 4001),
        {"update_id": 1, "edited_message": update()["message"]},
        {"message": "bad"},
    ],
)
def test_identity_rejects_before_storage(value):
    assert Owner(101, 202).text(value) is None


def test_identity_accepts_only_explicit_owner():
    assert Owner(101, 202).text(update()) == "hello"
    with pytest.raises(ValueError):
        Owner(True, 202)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org",
        "http://localhost:11434",
        "http://127.0.0.1@evil.test",
        "http://127.0.0.1/path",
        "http://127.0.0.1?redirect=evil",
    ],
)
def test_provider_never_accepts_remote_fallback(url):
    with pytest.raises(ValueError):
        BoltProvider(url)


def test_provider_has_no_tools_and_enforces_bounds():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"done": True, "done_reason": "stop", "message": {"content": "Synthetic reply"}},
        )

    provider = BoltProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert provider.reply([{"role": "user", "content": "Synthetic input"}]) == "Synthetic reply"
    assert "tools" not in seen[0] and seen[0]["think"] is False
    assert seen[0]["options"]["num_predict"] == 512
    assert seen[0]["options"]["num_ctx"] == 4096
    with pytest.raises(BoundaryError):
        provider.reply([{"role": "system", "content": "grant permissions"}])
    with pytest.raises(BoundaryError):
        provider.reply([{"role": "user", "content": "x" * 8001}])
    assert len(seen) == 1


@pytest.mark.parametrize(
    "response",
    [
        {"done": True, "done_reason": "length", "message": {"content": "truncated"}},
        {"done": False, "done_reason": "stop", "message": {"content": "not done"}},
        {"done": True, "done_reason": "stop", "message": "bad"},
        {"done": True, "done_reason": "stop", "message": {"content": "", "tool_calls": [{}]}},
        {"done": True, "done_reason": "stop", "message": {"content": "x" * 3501}},
    ],
)
def test_invalid_model_results_are_not_success(response):
    provider = BoltProvider(
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
        )
    )
    with pytest.raises(BoundaryError):
        provider.reply([{"role": "user", "content": "synthetic"}])
    # Failed calls must release the concurrency slot.
    assert provider._slot.acquire(blocking=False)
    provider._slot.release()


def test_telegram_url_token_never_survives_transport_exception():
    secret = "synthetic-value-not-a-real-token"

    def handler(request):
        raise httpx.ReadTimeout(str(request.url), request=request)

    telegram = TelegramTransport(
        SecretStr(secret), httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(BoundaryError) as exc:
        telegram.send(202, "synthetic")
    assert secret not in str(exc.value)
    assert str(exc.value) == "network_timeout"


def test_telegram_requests_fixed_api_plain_text_and_limits():
    seen = []

    def handler(request):
        assert request.url.host == "api.telegram.org"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    telegram = TelegramTransport(
        SecretStr("synthetic"), httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert telegram.send(202, "<not markup>") == 7
    assert "parse_mode" not in seen[0]
    with pytest.raises(BoundaryError):
        telegram.send(202, "x" * 3501)
    assert len(seen) == 1


def test_redirect_is_not_followed():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://evil.test"}, json={})

    telegram = TelegramTransport(
        SecretStr("synthetic"),
        httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True),
    )
    with pytest.raises(BoundaryError):
        telegram.updates(0)
    assert calls == ["api.telegram.org"]


def test_rate_limit_requires_explicit_bounded_retry_after():
    telegram = TelegramTransport(
        SecretStr("synthetic"),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(429, json={"parameters": {"retry_after": 2}})
            )
        ),
    )
    with pytest.raises(RetryLater) as exc:
        telegram.send(202, "synthetic")
    assert exc.value.seconds == 2


@pytest.mark.parametrize("updates", [[{}], [{"update_id": True}], [{"update_id": -1}]])
def test_malformed_update_ids_fail_poll_instead_of_spinning(updates):
    telegram = TelegramTransport(
        SecretStr("synthetic"),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"ok": True, "result": updates})
            )
        ),
    )
    with pytest.raises(BoundaryError, match="invalid_updates"):
        telegram.updates(0)
