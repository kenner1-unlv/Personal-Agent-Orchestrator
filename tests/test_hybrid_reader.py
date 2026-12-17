"""Synthetic composition tests; ranking scores are not model-quality evidence."""

import json
from types import SimpleNamespace
from uuid import UUID

import pytest

from pao.chat_evidence import NOT_FOUND, UNAVAILABLE, EvidenceProvider
from pao.context import ContextSettings
from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_reader import HybridRagReader, HybridReadError, HybridSettings
from pao.hybrid_store import candidate_identity
from pao.passage_store import passage_id
from pao.retrieval import _hit
from tests.test_retrieval_packet import hits, profile, source

SCOPE = UUID("00000000-0000-0000-0000-000000000002")
SNAPSHOT = "a" * 64


@pytest.fixture
def pipeline():
    spec = EmbeddingSpec(digest="b" * 64)
    settings = HybridSettings(enabled=True, embedding=spec, min_semantic_similarity=0.5)
    identity = candidate_identity(SCOPE, SNAPSHOT, spec.fingerprint)
    values = hits(2, "Synthetic invoice confirms GBP 12.50.")
    state = {"current": True, "ready": True, "empty": False}
    calls = {"query": 0, "verified": [], "closed": 0}
    lexical_values = list(values)
    semantic_values = [
        v | {"semantic_score": 0.8, "hybrid_candidate_id": identity} for v in reversed(values)
    ]

    def current(_snapshot, **kwargs):
        return state["current"]

    def verify(selected, snapshot, *, max_hits, deadline=None):
        assert snapshot == SNAPSHOT and max_hits == 8
        calls["verified"] = list(selected)
        return [_hit(v) for v in selected]

    def embed(_question, *, deadline=None):
        calls["query"] += 1
        assert deadline is not None
        return (1.0,) + (0.0,) * 767

    def info(_identity, **kwargs):
        return {
            "candidate_id": identity,
            "scope_id": SCOPE,
            "snapshot_sha256": SNAPSHOT,
            "spec_fingerprint": spec.fingerprint,
            "dimensions": 768,
            "expected_passages": 0 if state["empty"] else 2,
            "linked_passages": 0 if state["empty"] else 2,
            "state": "ready" if state["ready"] else "building",
        }

    lexical = SimpleNamespace(
        scope_id=SCOPE,
        candidate_search=lambda q, limit, **kwargs: (SNAPSHOT, lexical_values),
        assert_current=current,
        verify_hits=verify,
    )
    store = SimpleNamespace(candidate_info=info, search=lambda *args, **kwargs: semantic_values)
    embedder = SimpleNamespace(
        spec=spec, embed_query=embed, close=lambda: calls.update(closed=calls["closed"] + 1)
    )
    reader = HybridRagReader(lexical, store, embedder, settings)
    return SimpleNamespace(
        reader=reader,
        lexical=lexical,
        store=store,
        embedder=embedder,
        lexical_values=lexical_values,
        semantic_values=semantic_values,
        state=state,
        calls=calls,
        settings=settings,
    )


def test_default_off_and_threshold_not_a_hidden_constant():
    spec = EmbeddingSpec(digest="a" * 64)
    assert not HybridSettings(embedding=spec).enabled
    with pytest.raises(ValueError):
        HybridSettings(embedding=spec, enabled=True)
    with pytest.raises(ValueError):
        HybridSettings(embedding=spec, enabled=True, min_semantic_similarity=float("nan"))


def test_rank_fusion_canonicalizes_transient_fields_and_verifies_only_final_selection(pipeline):
    p = pipeline
    p.lexical_values[0]["candidate_id"] = "transient-component"
    snapshot, result = p.reader.search("What price was confirmed?")
    assert snapshot == SNAPSHOT and len(result) == 2 and p.calls["query"] == 1
    assert [v["passage_id"] for v in result] == sorted(v["passage_id"] for v in result)
    assert result[0]["fusion_score"] == pytest.approx(1 / 61 + 1 / 62)
    assert len(p.calls["verified"]) == 2
    assert all("hybrid_candidate_id" not in item for item in result)


def test_no_implicit_keyword_fallback_when_candidate_unready(pipeline):
    pipeline.state["ready"] = False
    with pytest.raises(HybridReadError):
        pipeline.reader.search("What price was confirmed?")
    assert pipeline.calls["query"] == 0


def test_false_currentness_report_rejected(pipeline):
    pipeline.state["current"] = False
    with pytest.raises(HybridReadError):
        pipeline.reader.search("What price was confirmed?")
    assert pipeline.calls["query"] == 0


def test_real_empty_generation_requires_no_query_embedding(pipeline):
    pipeline.state["empty"] = True
    pipeline.lexical_values.clear()
    assert pipeline.reader.search("Any supporting fact?") == (SNAPSHOT, [])
    assert pipeline.calls["query"] == 0


@pytest.mark.parametrize("malformation", ["generation", "nonfinite", "provenance"])
def test_bad_semantic_hit_rejected_not_fused(pipeline, malformation):
    value = pipeline.semantic_values[0]
    if malformation == "generation":
        value["hybrid_candidate_id"] = "c" * 64
    elif malformation == "nonfinite":
        value["semantic_score"] = float("nan")
    else:
        value["body_sha256"] = "d" * 64
    with pytest.raises(HybridReadError):
        pipeline.reader.search("What price was confirmed?")


def test_post_fusion_original_mismatch_prevents_evidence(pipeline):
    pipeline.lexical.verify_hits = lambda *args, **kwargs: []
    with pytest.raises(HybridReadError):
        pipeline.reader.search("What price was confirmed?")


@pytest.mark.parametrize("blank", [False, True])
def test_irrelevant_or_blank_semantic_results_produce_zero_bolt_calls(pipeline, blank):
    p = pipeline
    p.lexical_values.clear()
    if blank:
        body = " \t\n "
        ptr = source(body).model_dump(mode="json")
        item = {
            "message_id": "c" * 64,
            "start": 0,
            "end": len(body),
            "text": body,
            "body_sha256": ptr["sha256"],
            "source": ptr,
        }
        item["passage_id"] = passage_id(
            item["message_id"], ptr["sha256"], 0, len(body), body, source=ptr
        )
        p.semantic_values[:] = [
            item
            | {
                "semantic_score": 1.0,
                "hybrid_candidate_id": candidate_identity(
                    SCOPE, SNAPSHOT, p.settings.embedding.fingerprint
                ),
            }
        ]
    else:
        for item in p.semantic_values:
            item["semantic_score"] = 0.49
    calls = []
    base = SimpleNamespace(
        context=ContextSettings(resident_context_tokens=16384, interactive=profile()),
        reply=lambda m: calls.append(m) or "SHOULD_NOT_RUN",
    )
    wrapper = EvidenceProvider(base, p.reader, lambda: None)
    assert (
        wrapper.reply([{"role": "user", "content": "Which unsupported fact is present?"}])
        == NOT_FOUND
    )
    assert not calls and p.calls["query"] == 1


def test_valid_packet_keeps_existing_generation_and_delivery_guards(pipeline):
    calls = []
    base = SimpleNamespace(
        context=ContextSettings(resident_context_tokens=16384, interactive=profile()),
        shutdown_timeout_seconds=125,
        close=lambda: None,
        reply=lambda m: (
            calls.append(m)
            or json.dumps({"status": "answered", "answer": "GBP 12.50", "citations": ["C1"]})
        ),
    )
    provider = EvidenceProvider(base, pipeline.reader, lambda: None)
    result = provider.reply([{"role": "user", "content": "What price was confirmed?"}])
    assert "Sources:" in result and len(calls) == 1 and provider.authorize_delivery(result)
    assert provider.shutdown_timeout_seconds == 290
    pipeline.state["ready"] = False
    assert not provider.authorize_delivery(result)
    provider.close()
    assert pipeline.calls["closed"] == 1


def test_embedding_failure_does_not_become_uncited_base_answer(pipeline):
    def failed(*args, **kwargs):
        raise ValueError("synthetic private embedding response")

    pipeline.embedder.embed_query = failed
    base = SimpleNamespace(reply=lambda _: pytest.fail("uncited fallback"))
    assert (
        EvidenceProvider(base, pipeline.reader, lambda: None).reply(
            [{"role": "user", "content": "Which delivery fact?"}]
        )
        == UNAVAILABLE
    )


@pytest.mark.parametrize("empty", [False, True])
def test_final_current_check_cannot_return_after_query_deadline(pipeline, monkeypatch, empty):
    now = [100.0]
    monkeypatch.setattr("pao.hybrid_reader.time.monotonic", lambda: now[0])
    if empty:
        pipeline.state["empty"] = True
        pipeline.lexical_values.clear()
    original = pipeline.reader.assert_current

    def late(snapshot, **kwargs):
        original(snapshot, **kwargs)
        now[0] = 191.0

    pipeline.reader.assert_current = late
    with pytest.raises(HybridReadError, match="deadline"):
        pipeline.reader.search("Which synthetic supported fact?")
