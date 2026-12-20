"""Finite operator-only derived-vector backfill. No originals or live routing are changed."""

import hashlib
import json
import time
import unicodedata
from contextlib import contextmanager

from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_store import candidate_identity, embedding_key
from pao.retrieval import _hit
from pao.schema import connect

DOCUMENT_PREFIX = "title: none | text: "
WINDOW_BYTES = 1024


class HybridBuildError(ValueError):
    """Fixed public-safe code only, never source text, vectors or connection details."""


def _check(deadline):
    if time.monotonic() >= deadline:
        raise HybridBuildError("hybrid_build_deadline")


@contextmanager
def scope_build_lock(dsn, scope):
    # Session lock excludes concurrent operator builds without holding intake rows.
    key = int.from_bytes(
        hashlib.sha256(("pao-hybrid-build-v1/" + str(scope)).encode()).digest()[:8],
        "big",
        signed=True,
    )
    with connect(dsn) as c:
        if not c.execute("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()[0]:
            raise HybridBuildError("hybrid_build_busy")
        c.commit()
        try:
            yield
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (key,))


def embedding_windows(hit, spec):
    """Versioned contiguous original-codepoint coverage; no clipping or whitespace loss.

    The maximum of original/NFKC UTF8 bytes conservatively bounds expansion. The
    entire formatted document window fits1024bytes; server truncate=false is still
    mandatory. This is not a claim to use the model's exact tokenizer.
    """
    core = _hit(hit)
    if spec.max_input_bytes < WINDOW_BYTES or spec.max_input_chars < WINDOW_BYTES:
        raise HybridBuildError("hybrid_window_limits_incompatible")
    text, units, start = core["text"], [], 0
    if "\x00" in text:
        raise HybridBuildError("hybrid_window_input_invalid")
    while start < len(text):
        end = start
        while end < len(text):
            proposed = DOCUMENT_PREFIX + text[start : end + 1]
            size = max(
                len(proposed.encode()), len(unicodedata.normalize("NFKC", proposed).encode())
            )
            if size > WINDOW_BYTES:
                break
            end += 1
        if end == start or len(units) >= 32:
            raise HybridBuildError("hybrid_window_limit")
        value = text[start:end]
        units.append(
            {
                "start": start,
                "end": end,
                "text": value,
                "content_key": embedding_key(value, spec.fingerprint),
            }
        )
        start = end
    return units


def safe_progress(info):
    return {
        "state": info["state"],
        "expected_passages": info["expected_passages"],
        "linked_passages": info["linked_passages"],
        "pending_passages": info["expected_passages"] - info["linked_passages"],
    }


def verification_prefix(pending):
    """Make progress without exceeding the original reader's32MiB body budget."""
    if not isinstance(pending, (tuple, list)) or len(pending) > 16:
        raise HybridBuildError("hybrid_pending_invalid")
    selected, sources, consumed = [], set(), 0
    for value in pending:
        hit = _hit(value)
        key = json.dumps(hit["source"], sort_keys=True, separators=(",", ":"))
        added = 0 if key in sources else hit["source"]["size"]
        if consumed + added > 32 * 1024 * 1024:
            break
        selected.append(hit)
        sources.add(key)
        consumed += added
    return selected


class HybridBuilder:
    def __init__(self, store, original_reader, embedder, spec, lock_factory=None):
        self.spec = EmbeddingSpec.model_validate_json(spec.model_dump_json())
        if self.spec.fingerprint != embedder.spec.fingerprint:
            raise HybridBuildError("hybrid_builder_spec_mismatch")
        self.store, self.reader, self.embedder = store, original_reader, embedder
        self.lock = lock_factory or scope_build_lock

    def _info(self, identity, *, deadline=None):
        if deadline is not None:
            _check(deadline)
        info = self.store.candidate_info(identity, deadline=deadline)
        if (
            str(info["scope_id"]) != str(self.reader.scope_id)
            or info["spec_fingerprint"] != self.spec.fingerprint
            or info["dimensions"] != self.spec.dimensions
            or candidate_identity(
                self.reader.scope_id, info["snapshot_sha256"], self.spec.fingerprint
            )
            != identity
        ):
            raise HybridBuildError("hybrid_builder_identity_mismatch")
        if self.reader.assert_current(info["snapshot_sha256"], deadline=deadline) is False:
            raise HybridBuildError("hybrid_builder_snapshot_stale")
        if deadline is not None:
            _check(deadline)
        return info

    def start(self, snapshot):
        deadline = time.monotonic() + 300
        with self.lock(self.store.dsn, self.reader.scope_id):
            if self.reader.assert_current(snapshot, deadline=deadline) is False:
                raise HybridBuildError("hybrid_builder_snapshot_stale")
            passages = self.store.all_passages(self.reader.scope_id, snapshot, deadline=deadline)
            return self.store.start_candidate(
                self.reader.scope_id,
                snapshot,
                self.spec.fingerprint,
                passages,
                dimensions=self.spec.dimensions,
                deadline=deadline,
            )

    def step(self, candidate_id, *, max_passages=16, max_requests=8, deadline_seconds=90):
        if (
            type(max_passages) is not int
            or not 1 <= max_passages <= 16
            or type(max_requests) is not int
            or not 1 <= max_requests <= 8
            or type(deadline_seconds) is not int
            or not 1 <= deadline_seconds <= 300
        ):
            raise HybridBuildError("hybrid_step_limits_invalid")
        deadline = time.monotonic() + deadline_seconds
        counts = {"embedding_requests": 0, "embedded_windows": 0, "reused_windows": 0}
        with self.lock(self.store.dsn, self.reader.scope_id):
            info = self._info(candidate_id, deadline=deadline)
            if info["state"] == "ready":
                return safe_progress(info) | counts
            pending = verification_prefix(
                self.store.pending_passages(candidate_id, limit=max_passages, deadline=deadline)
            )
            # Before any document embedding, prove the selected text against current originals.
            verified = self.reader.verify_hits(
                list(pending), info["snapshot_sha256"], max_hits=16, deadline=deadline
            )
            if [_hit(p) for p in pending] != verified:
                raise HybridBuildError("hybrid_builder_source_mismatch")
            plans, inputs = [], {}
            for hit in verified:
                _check(deadline)
                units = embedding_windows(hit, self.spec)
                plans.append((hit, units))
                for unit in units:
                    _check(deadline)
                    key = unit["content_key"]
                    inputs.setdefault(key, unit["text"])
            cached = (
                self.store.get_embeddings(tuple(inputs), self.spec.fingerprint, deadline=deadline)
                if inputs
                else {}
            )
            if not isinstance(cached, dict) or set(cached) - inputs.keys():
                raise HybridBuildError("hybrid_builder_cache_invalid")
            available = set(cached)
            counts["reused_windows"] = sum(
                unit["content_key"] in available for _hit_value, units in plans for unit in units
            )
            # Pack across passages, not just within one passage: one bounded API batch
            # can carry16 independent inputs while identical input keys are computed once.
            items = [(key, text) for key, text in inputs.items() if key not in available]
            for offset in range(0, len(items), self.spec.batch_size):
                if counts["embedding_requests"] >= max_requests:
                    break
                _check(deadline)
                batch = items[offset : offset + self.spec.batch_size]
                vectors = self.embedder.embed_documents(
                    [text for _key, text in batch], deadline=deadline
                )
                counts["embedding_requests"] += 1
                _check(deadline)
                if not isinstance(vectors, (tuple, list)) or len(vectors) != len(batch):
                    raise HybridBuildError("hybrid_builder_vectors_invalid")
                values = [
                    (key, vector) for (key, _text), vector in zip(batch, vectors, strict=True)
                ]
                self.store.put_embeddings(values, self.spec.fingerprint, deadline=deadline)
                available.update(key for key, _vector in values)
                counts["embedded_windows"] += len(values)
            complete = [
                (hit, units)
                for hit, units in plans
                if all(unit["content_key"] in available for unit in units)
            ]
            _check(deadline)
            if complete:
                if self.reader.assert_current(info["snapshot_sha256"], deadline=deadline) is False:
                    raise HybridBuildError("hybrid_builder_snapshot_stale")
                self.store.link_passages(candidate_id, complete, deadline=deadline)
            _check(deadline)
            return safe_progress(self._info(candidate_id, deadline=deadline)) | counts

    def finalize(self, candidate_id, *, deadline_seconds=300):
        if type(deadline_seconds) is not int or not 1 <= deadline_seconds <= 3600:
            raise HybridBuildError("hybrid_finalize_limits_invalid")
        deadline = time.monotonic() + deadline_seconds
        with self.lock(self.store.dsn, self.reader.scope_id):
            self._info(candidate_id, deadline=deadline)
            self.store.complete_candidate(candidate_id, deadline=deadline)
            _check(deadline)
            return safe_progress(self._info(candidate_id, deadline=deadline))
