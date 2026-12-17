"""Mock HTTP only; pinning, bounds and task formats without any model/network call."""

import asyncio
import json
import math
import threading
import time

import httpx
import pytest
from pydantic import ValidationError

from pao.embedding_provider import EmbeddingError, EmbeddingSpec, OllamaEmbeddingProvider

PIN = "a" * 64


def tags(digest=PIN):
    return {"models": [{"name": "embeddinggemma:300m", "digest": digest}]}


def vector():
    return [3.0, 4.0] + [0.0] * 766


class API:
    def __init__(self):
        self.calls = []
        self.tag_values = [tags(), tags()]
        self.reply = None
        self.status = 200
        self.during_embed = lambda: None

    def __call__(self, request):
        assert str(request.url).startswith("http://127.0.0.1:11434/api/")
        self.calls.append((request.method, request.url.path, json.loads(request.content or "null")))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=self.tag_values.pop(0))
        assert request.url.path == "/api/embed" and request.method == "POST"
        self.during_embed()
        payload = json.loads(request.content)
        value = (
            self.reply
            if self.reply is not None
            else {
                "model": "embeddinggemma:300m",
                "embeddings": [vector() for _ in payload["input"]],
            }
        )
        return httpx.Response(self.status, json=value)


@pytest.fixture
def provider():
    api = API()
    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(api), trust_env=False
        ),
    )
    yield instance, api
    instance.close()


def test_document_batch_exact_formats_pinning_and_normalization(provider):
    instance, api = provider
    result = instance.embed_documents(["Synthetic sailing delay.", "Synthetic GBP 12.50."])
    assert len(result) == 2 and all(len(row) == 768 for row in result)
    assert result[0][:2] == pytest.approx((0.6, 0.8))
    assert math.fsum(x * x for x in result[0]) == pytest.approx(1)
    assert [path for _, path, _ in api.calls] == ["/api/tags", "/api/embed", "/api/tags"]
    payload = api.calls[1][2]
    assert payload == {
        "model": "embeddinggemma:300m",
        "truncate": False,
        "dimensions": 768,
        "keep_alive": "60s",
        "input": [
            "title: none | text: Synthetic sailing delay.",
            "title: none | text: Synthetic GBP 12.50.",
        ],
    }


def test_query_task_prefix_and_unicode_are_not_normalized_or_clipped(provider):
    instance, api = provider
    query = "Who offered €12.50 for café delivery?"
    assert instance.embed_query(query)[:2] == pytest.approx((0.6, 0.8))
    assert api.calls[1][2]["input"] == ["task: search result | query: " + query]


def test_nonempty_blank_document_units_preserve_coverage_but_blank_queries_fail(provider):
    instance, api = provider
    assert len(instance.embed_documents([" \t\n "])[0]) == 768
    assert api.calls[1][2]["input"] == ["title: none | text:  \t\n "]
    with pytest.raises(EmbeddingError, match="^embedding_input_invalid$"):
        instance.embed_query(" \t\n ")


def test_parent_step_deadline_caps_all_http_timeouts(monkeypatch):
    api = API()
    requests = []

    def handler(request):
        requests.append(request)
        return api(request)

    monkeypatch.setattr("pao.embedding_provider.time.monotonic", lambda: 100.0)
    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    try:
        instance.embed_documents(["Synthetic fact"], deadline=100.25)
        assert len(requests) == 3
        assert all(
            all(0 < value <= 0.25 for value in request.extensions["timeout"].values())
            for request in requests
        )
    finally:
        instance.close()


def test_expired_parent_budget_makes_no_http_request(provider, monkeypatch):
    instance, api = provider
    monkeypatch.setattr("pao.embedding_provider.time.monotonic", lambda: 100.0)
    with pytest.raises(EmbeddingError, match="^embedding_deadline$"):
        instance.embed_query("Synthetic query", deadline=99.0)
    assert not api.calls


def test_spec_fingerprint_binds_semantics_not_operational_batch_timeout():
    first = EmbeddingSpec(digest=PIN)
    assert (
        first.fingerprint
        == EmbeddingSpec(
            digest=PIN, timeout_seconds=5, batch_size=1, keepalive_seconds=0, max_input_bytes=1024
        ).fingerprint
    )
    assert first.fingerprint != EmbeddingSpec(digest="b" * 64).fingerprint
    with pytest.raises(ValidationError):
        first.digest = "b" * 64
    assert len(first.fingerprint) == 64


@pytest.mark.parametrize(
    "settings",
    [
        {"model": "remote/model"},
        {"digest": "not-pinned"},
        {"dimensions": 384},
        {"timeout_seconds": 61},
        {"batch_size": 17},
        {"keepalive_seconds": 301},
        {"max_input_bytes": 8193},
        {"query_max_bytes": 1025},
        {"extra": "rejected"},
        {"timeout_seconds": "10"},
        {"prompt_version": "unknown"},
    ],
)
def test_spec_is_strict_bounded_and_fixed_model(settings):
    with pytest.raises(ValidationError):
        EmbeddingSpec(**({"digest": PIN} | settings))


@pytest.mark.parametrize(
    "texts",
    [[], ["x"] * 17, [""], [None], ["x\x00y"], ["x" * 8192], ["🙂" * 2048], ["\ud800"]],
)
def test_document_limits_include_formatted_prefix_and_reject_before_http(provider, texts):
    instance, api = provider
    with pytest.raises(EmbeddingError, match="^embedding_(input|batch)_invalid$"):
        instance.embed_documents(texts)
    assert not api.calls


@pytest.mark.parametrize("query", ["x" * 1025, "🙂" * 257, "", None])
def test_question_byte_limits_are_not_python_character_limits(provider, query):
    instance, api = provider
    with pytest.raises(EmbeddingError, match="^embedding_input_invalid$"):
        instance.embed_query(query)
    assert not api.calls


@pytest.mark.parametrize(
    "tagvalue",
    [tags("b" * 64), {"models": []}, {"models": [{}]}, {"models": [tags()["models"][0]] * 2}, {}],
)
def test_unpinned_or_ambiguous_model_rejected_without_embed(provider, tagvalue):
    instance, api = provider
    api.tag_values = [tagvalue]
    with pytest.raises(EmbeddingError):
        instance.embed_query("Synthetic question?")
    assert len(api.calls) == 1 and api.calls[0][1] == "/api/tags"


def test_digest_changed_during_embed_discards_vectors_no_retry(provider):
    instance, api = provider
    api.tag_values = [tags(), tags("b" * 64)]
    with pytest.raises(EmbeddingError, match="^embedding_model_changed$"):
        instance.embed_documents(["Synthetic source"])
    assert len(api.calls) == 3


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"embeddings": []},
        {"embeddings": [[1.0]]},
        {"embeddings": [[0.0] * 768]},
        {"embeddings": [[True] * 768]},
        {"embeddings": [["private-source"] * 768]},
        {"embeddings": [vector(), vector()]},
    ],
)
def test_bad_vectors_fail_closed_without_private_diagnostics(provider, reply):
    instance, api = provider
    api.reply = reply
    with pytest.raises(EmbeddingError, match="^embedding_vectors_invalid$"):
        instance.embed_query("Synthetic private question")
    assert len(api.calls) == 2


@pytest.mark.parametrize("status", [302, 400, 429, 500])
def test_http_rejection_has_no_redirect_retry_or_raw_error(provider, status):
    instance, api = provider
    api.status = status
    api.reply = {"error": "synthetic-private-text-must-not-escape"}
    with pytest.raises(EmbeddingError, match="^embedding_transport_rejected$"):
        instance.embed_query("Synthetic question")
    assert len(api.calls) == 2


def test_single_flight_rejects_reentrancy_without_extra_requests(provider):
    instance, api = provider

    def concurrent():
        with pytest.raises(EmbeddingError, match="^embedding_busy$"):
            instance.embed_query("Second synthetic question")

    api.during_embed = concurrent
    assert instance.embed_query("First synthetic question")
    assert len(api.calls) == 3


def test_failed_request_releases_single_flight_slot(provider):
    instance, api = provider
    api.tag_values = [tags("b" * 64), tags(), tags()]
    with pytest.raises(EmbeddingError):
        instance.embed_query("Synthetic question")
    assert instance.embed_query("Synthetic question")


def test_response_size_and_invalid_json_never_leak_input_or_error():
    for raw, expected in [
        (b"x" * (1024 * 1024 + 1), "embedding_response_too_large"),
        (b"private-invalid-json", "embedding_transport_failed"),
    ]:
        instance = OllamaEmbeddingProvider(
            EmbeddingSpec(digest=PIN),
            client_factory=lambda raw=raw: httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))
            ),
        )
        with pytest.raises(EmbeddingError, match="^" + expected + "$"):
            instance.embed_query("Synthetic private question")
        instance.close()


def test_timeout_is_safe_and_does_not_retry():
    calls = []

    def timeout(request):
        calls.append(request)
        raise httpx.ReadTimeout("synthetic-private-response", request=request)

    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(timeout)),
    )
    with pytest.raises(EmbeddingError, match="^embedding_deadline$"):
        instance.embed_query("Synthetic question")
    assert len(calls) == 1
    instance.close()


def test_production_client_disables_environment_proxy_and_is_fixed_loopback(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            calls.append("closed")

    monkeypatch.setattr("pao.embedding_provider.httpx.AsyncClient", FakeClient)
    instance = OllamaEmbeddingProvider(EmbeddingSpec(digest=PIN))
    assert not calls  # No client/event-loop is created until an actual batch.

    async def fake_requests(_client, _inputs, _deadline):
        return (tuple(vector()),)

    monkeypatch.setattr(instance, "_run_requests", fake_requests)
    instance.embed_query("Synthetic question")
    assert calls == [{"trust_env": False}, "closed"]
    instance.close()
    assert calls[-1] == "closed"


def test_dimensions_are_strict_integer_not_equal_float():
    with pytest.raises(ValidationError):
        EmbeddingSpec(digest=PIN, dimensions=768.0)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"models":[],"models":[{"name":"embeddinggemma:300m","digest":"' + PIN.encode() + b'"}]}',
        b'{"models":[{"name":"embeddinggemma:300m","digest":"wrong","digest":"'
        + PIN.encode()
        + b'"}]}',
    ],
)
def test_duplicate_json_fields_cannot_redefine_pinned_identity(raw):
    calls = []

    def response(request):
        calls.append(request)
        return httpx.Response(200, content=raw)

    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(response)),
    )
    with pytest.raises(EmbeddingError, match="^embedding_transport_failed$"):
        instance.embed_query("Synthetic query")
    assert len(calls) == 1
    instance.close()


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_nonfinite_json_coordinates_are_not_returned(number):
    def response(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=tags())
        raw = '{"embeddings":[[' + number + "," + ",".join(["0"] * 767) + "]]}"
        return httpx.Response(200, content=raw.encode())

    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(response)),
    )
    with pytest.raises(EmbeddingError, match="^embedding_vectors_invalid$"):
        instance.embed_query("Synthetic query")
    instance.close()


def test_shared_deadline_covers_all_three_http_operations(provider, monkeypatch):
    instance, api = provider
    now = [100.0]
    monkeypatch.setattr("pao.embedding_provider.time.monotonic", lambda: now[0])
    # HTTP completes within its own timeout, but the entire pin/embed/pin sequence
    # must not reset the 60-second wall budget at the post-embedding check.
    api.during_embed = lambda: now.__setitem__(0, 161.0)
    with pytest.raises(EmbeddingError, match="^embedding_deadline$"):
        instance.embed_query("Synthetic query")
    assert len(api.calls) == 2


def test_embed_response_cannot_name_another_model(provider):
    instance, api = provider
    api.reply = {"model": "another-model", "embeddings": [vector()]}
    with pytest.raises(EmbeddingError, match="^embedding_model_changed$"):
        instance.embed_query("Synthetic query")


def test_excessively_nested_json_is_fixed_error_not_parser_exception():
    raw = b'{"models":' + b"[" * 10000 + b"]" * 10000 + b"}"
    instance = OllamaEmbeddingProvider(
        EmbeddingSpec(digest=PIN),
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))
        ),
    )
    # Python JSON decoder recursion behavior varies; either reject at parsing or
    # reject the decoded invalid tags shape, never expose the parser exception.
    with pytest.raises(EmbeddingError, match="^embedding_(transport_failed|model_unverified)$"):
        instance.embed_query("Synthetic query")
    instance.close()


@pytest.mark.parametrize("stage", ["before_pin", "embed", "after_pin"])
@pytest.mark.parametrize("waiting_for", ["headers", "buffered_body"])
def test_absolute_deadline_cancels_awaiting_io_before_slot_release(stage, waiting_for):
    """Real async awaits, not immediate mock replies or a clock-only timeout test.

    Each tiny body chunk arrives well before a per-read timeout. None fills the
    64KiB iterator buffer, so only cancellation of the pending await bounds it.
    No socket is opened and the production Ollama port is never bound.
    """
    state = {
        "slow": True,
        "cancelled": False,
        "active": False,
        "chunks": 0,
        "stream_closed": False,
        "client_closed_with_slot": [],
    }
    transports = []

    class Drip(httpx.AsyncByteStream):
        async def __aiter__(self):
            state["active"] = True
            try:
                while True:
                    await asyncio.sleep(0.005)
                    state["chunks"] += 1
                    yield b"x"
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise
            finally:
                state["active"] = False

        async def aclose(self):
            state["stream_closed"] = True
            assert instance._slot.locked()

    class Transport(httpx.AsyncBaseTransport):
        def __init__(self):
            self.pin_count = 0
            self.api = API()
            self.closed = False
            self.requests = []

        async def handle_async_request(self, request):
            self.requests.append(request.url.path)
            if request.url.path == "/api/tags":
                self.pin_count += 1
                current = "before_pin" if self.pin_count == 1 else "after_pin"
            else:
                current = "embed"
            if state["slow"] and current == stage:
                if waiting_for == "buffered_body":
                    return httpx.Response(200, stream=Drip())
                state["active"] = True
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    state["cancelled"] = True
                    raise
                finally:
                    state["active"] = False
            return self.api(request)

        async def aclose(self):
            self.closed = True
            state["client_closed_with_slot"].append(instance._slot.locked())
            assert not state["active"]

    def factory():
        transport = Transport()
        transports.append(transport)
        return httpx.AsyncClient(transport=transport, trust_env=False)

    instance = OllamaEmbeddingProvider(EmbeddingSpec(digest=PIN), client_factory=factory)
    before_threads = {thread.ident for thread in threading.enumerate()}
    started = time.monotonic()
    with pytest.raises(EmbeddingError, match="^embedding_deadline$"):
        instance.embed_query("Synthetic question", deadline=started + 0.08)
    elapsed = time.monotonic() - started
    assert elapsed < 1.0
    assert state["cancelled"] and not state["active"]
    if waiting_for == "buffered_body":
        assert state["chunks"] > 0 and state["stream_closed"]
    assert len(transports) == 1 and transports[0].closed
    assert state["client_closed_with_slot"] == [True]
    assert not instance._slot.locked()
    assert {thread.ident for thread in threading.enumerate()} == before_threads
    # Cancellation has completely unwound before a second operation gets a NEW
    # client/loop. No prior in-flight request can overlap this successful batch.
    state["slow"] = False
    assert instance.embed_query("Synthetic retry as a new owner call")[:2] == pytest.approx(
        (0.6, 0.8)
    )
    assert len(transports) == 2 and all(transport.closed for transport in transports)
    assert state["client_closed_with_slot"] == [True, True]
    instance.close()


def test_synchronous_api_refuses_running_event_loop_without_leaking_coroutine(provider):
    instance, api = provider

    async def caller():
        with pytest.raises(EmbeddingError, match="^embedding_async_context$"):
            instance.embed_query("Synthetic question")

    asyncio.run(caller())
    assert not api.calls and not instance._slot.locked()
    assert instance.embed_query("Synthetic question")


def test_closed_provider_does_not_create_client_or_issue_request(provider):
    instance, api = provider
    instance.close()
    with pytest.raises(EmbeddingError, match="^embedding_closed$"):
        instance.embed_query("Synthetic question")
    assert not api.calls
