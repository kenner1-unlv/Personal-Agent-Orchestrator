"""Synthetic finite build/window tests, plus disposable original-to-vector integration."""

import hashlib
import unicodedata
from contextlib import nullcontext
from itertools import pairwise
from types import SimpleNamespace
from uuid import UUID

import pytest

from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_build import (
    DOCUMENT_PREFIX,
    HybridBuilder,
    HybridBuildError,
    embedding_windows,
    verification_prefix,
)
from pao.hybrid_store import candidate_identity
from pao.passage_store import passage_id
from pao.retrieval import _hit
from tests.test_retrieval_packet import source


def hit(text, label="first", *, size=None):
    ptr = source(text).model_dump(mode="json")
    if size is not None:
        ptr.update(
            size=size,
            sha256="a" * 64,
            archive_id=str(
                UUID(int=int.from_bytes(hashlib.sha256(label.encode()).digest()[:16], "big"))
            ),
        )
    mid = hashlib.sha256(label.encode()).hexdigest()
    return {
        "message_id": mid,
        "body_sha256": ptr["sha256"],
        "start": 0,
        "end": len(text),
        "text": text,
        "source": ptr,
        "passage_id": passage_id(mid, ptr["sha256"], 0, len(text), text, source=ptr),
    }


@pytest.mark.parametrize(
    "text", ["factual text", "ﷺ" * 100, "😀" * 500, "fact" + " " * 3000 + "end"]
)
def test_windows_preserve_exact_unicode_whitespace_and_formatted_budget(text):
    spec = EmbeddingSpec(digest="a" * 64)
    units = embedding_windows(hit(text), spec)
    assert "".join(u["text"] for u in units) == text
    assert units[0]["start"] == 0 and units[-1]["end"] == len(text)
    assert all(a["end"] == b["start"] for a, b in pairwise(units))
    for unit in units:
        value = DOCUMENT_PREFIX + unit["text"]
        assert max(len(value.encode()), len(unicodedata.normalize("NFKC", value).encode())) <= 1024
    assert len(units) <= 32


def test_window_version_does_not_silently_repartition_for_smaller_operational_limit():
    spec = EmbeddingSpec(digest="a" * 64, max_input_bytes=256)
    with pytest.raises(HybridBuildError, match="limits_incompatible"):
        embedding_windows(hit("Synthetic fact"), spec)


def test_verification_prefix_limits_unique_original_bytes_and_reuses_shared_bodies():
    values = [hit("x", str(i), size=4 * 1024 * 1024) for i in range(16)]
    assert len(verification_prefix(values)) == 8
    assert len(verification_prefix([values[0]] * 16)) == 16


@pytest.fixture
def build():
    spec = EmbeddingSpec(digest="a" * 64, batch_size=1)
    scope = UUID(int=2)
    snapshot = "b" * 64
    identity = candidate_identity(scope, snapshot, spec.fingerprint)
    data = [hit("Synthetic first fact", "first"), hit("Synthetic other fact", "second")]
    cache = {}
    linked = set()
    calls = []
    flags = {"verified": False, "fail": False, "ready": False}
    info = lambda: {
        "candidate_id": identity,
        "scope_id": scope,
        "snapshot_sha256": snapshot,
        "spec_fingerprint": spec.fingerprint,
        "dimensions": 768,
        "state": "ready" if flags["ready"] else "building",
        "expected_passages": len(data),
        "linked_passages": len(linked),
    }

    def verify(values, _snapshot, *, max_hits, deadline=None):
        assert max_hits == 16
        if flags["fail"]:
            raise ValueError("synthetic source integrity failed")
        flags["verified"] = True
        return [_hit(v) for v in values]

    def embed(texts, *, deadline=None):
        assert flags["verified"] and deadline is not None
        calls.extend(texts)
        return [(1.0,) + (0.0,) * 767 for _ in texts]

    def link(_identity, value, units, *, deadline=None):
        assert all(u["content_key"] in cache for u in units)
        linked.add(value["passage_id"])

    def complete(*args, **kwargs):
        if len(linked) != len(data):
            raise HybridBuildError("incomplete")
        flags["ready"] = True

    def put_batch(values, _fp, **kwargs):
        added = sum(key not in cache for key, _vector in values)
        for key, vector in values:
            cache.setdefault(key, vector)
        return added

    def link_batch(identity, values, **kwargs):
        before = len(linked)
        for item, units in values:
            link(identity, item, units)
        return len(linked) - before

    store = SimpleNamespace(
        dsn="synthetic",
        candidate_info=lambda _, **kwargs: info(),
        all_passages=lambda *args, **kwargs: data,
        start_candidate=lambda *args, **kwargs: identity,
        pending_passages=lambda _, limit, **kwargs: tuple(
            v for v in data if v["passage_id"] not in linked
        )[:limit],
        get_embedding=lambda key, fp, **kwargs: cache.get(key),
        put_embedding=lambda key, v, fp, **kwargs: cache.setdefault(key, v),
        link_passage=link,
        get_embeddings=lambda keys, fp, **kwargs: {key: cache[key] for key in keys if key in cache},
        put_embeddings=put_batch,
        link_passages=link_batch,
        complete_candidate=complete,
    )
    reader = SimpleNamespace(
        scope_id=scope, assert_current=lambda _, **kwargs: True, verify_hits=verify
    )
    embedder = SimpleNamespace(spec=spec, embed_documents=embed)
    builder = HybridBuilder(store, reader, embedder, spec, lock_factory=lambda *args: nullcontext())
    return SimpleNamespace(
        builder=builder,
        store=store,
        reader=reader,
        embedder=embedder,
        spec=spec,
        id=identity,
        snapshot=snapshot,
        cache=cache,
        calls=calls,
        linked=linked,
        data=data,
        flags=flags,
    )


def test_step_resumes_reuses_cache_and_finalizes_only_complete_coverage(build):
    b = build
    assert b.builder.start(b.snapshot) == b.id
    first = b.builder.step(b.id, max_requests=1)
    assert first["pending_passages"] == 1 and first["embedding_requests"] == 1
    b.builder.step(b.id, max_requests=1)
    assert b.builder.finalize(b.id)["state"] == "ready" and len(b.calls) == 2
    assert b.builder.step(b.id)["embedding_requests"] == 0


def test_no_document_embedding_before_original_proof(build):
    build.flags["fail"] = True
    with pytest.raises(ValueError):
        build.builder.step(build.id)
    assert not build.calls and not build.cache and not build.linked


def test_short_step_deadline_reaches_embedding_request_not_a_fresh_sixty_seconds(build):
    import time

    captured = []
    old = build.embedder.embed_documents

    def embed(values, *, deadline=None):
        captured.append(deadline - time.monotonic())
        return old(values, deadline=deadline)

    build.embedder.embed_documents = embed
    build.builder.step(build.id, deadline_seconds=1)
    assert all(0 < remaining <= 1 for remaining in captured)


def test_default_step_shrinks_large_body_batch_and_makes_progress(build):
    b = build
    b.data[:] = [hit("x", str(i), size=4 * 1024 * 1024) for i in range(16)]
    first = b.builder.step(b.id)
    # All windows have identical text, so one embedding is shared across8 verified bodies.
    assert first["linked_passages"] == 8 and first["embedding_requests"] == 1
    assert b.builder.step(b.id)["linked_passages"] == 16


@pytest.mark.parametrize(
    "kwargs",
    [{"max_requests": 9}, {"max_passages": 17}, {"deadline_seconds": 0}, {"max_requests": True}],
)
def test_step_limits_are_validated_before_work(build, kwargs):
    with pytest.raises(HybridBuildError):
        build.builder.step(build.id, **kwargs)
    assert not build.calls
