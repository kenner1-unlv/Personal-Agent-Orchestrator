"""Explicit opt-in scoped hybrid retrieval; scores are not correctness probabilities."""

import math
import time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_math import reciprocal_rank_fusion
from pao.hybrid_store import candidate_identity
from pao.retrieval import _hit


class HybridReadError(ValueError):
    """Fixed codes only, never query, source, model result or credential values."""


class HybridSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: bool = False
    embedding: EmbeddingSpec
    min_semantic_similarity: float | None = Field(default=None, ge=-1, le=1, allow_inf_nan=False)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    lexical_weight: float = Field(default=1.0, gt=0, le=10, allow_inf_nan=False)
    semantic_weight: float = Field(default=1.0, gt=0, le=10, allow_inf_nan=False)
    query_deadline_seconds: int = Field(default=90, ge=10, le=300)

    @model_validator(mode="after")
    def calibrated_threshold(self):
        if self.enabled and self.min_semantic_similarity is None:
            raise ValueError("hybrid_threshold_required")
        if self.enabled and (
            self.embedding.max_input_bytes < 1024 + len("task: search result | query: ")
            or self.embedding.max_input_chars < 1024
        ):
            raise ValueError("hybrid_input_limits_incompatible")
        return self


class HybridRagReader:
    def __init__(self, lexical, store, embedder, settings):
        self.settings = HybridSettings.model_validate_json(settings.model_dump_json())
        if not self.settings.enabled:
            raise HybridReadError("hybrid_disabled")
        if embedder.spec.fingerprint != self.settings.embedding.fingerprint:
            raise HybridReadError("hybrid_model_spec_mismatch")
        self.lexical, self.store, self.embedder = lexical, store, embedder
        self.scope_id = lexical.scope_id

    @property
    def extra_shutdown_seconds(self):
        return self.settings.query_deadline_seconds + 30 + (30 if self.metadata_enabled else 0)

    @property
    def metadata_enabled(self):
        return getattr(self.lexical, "metadata_enabled", False)

    def metadata_for_hits(self, hits, snapshot):
        return self.lexical.metadata_for_hits(hits, snapshot) if self.metadata_enabled else {}

    def resolve_sources(self, refs):
        # Source lookup does not need embeddings, but original/current scope proof still applies.
        result = self.lexical.resolve_sources(refs)
        self.assert_current(result[0])
        return result

    def close(self):
        self.embedder.close()

    def _ready(self, snapshot, *, deadline=None):
        fp = self.settings.embedding.fingerprint
        identity = candidate_identity(self.scope_id, snapshot, fp)
        info = self.store.candidate_info(identity, deadline=deadline)
        if (
            info["candidate_id"] != identity
            or str(info["scope_id"]) != str(self.scope_id)
            or info["snapshot_sha256"] != snapshot
            or info["spec_fingerprint"] != fp
            or info["dimensions"] != self.settings.embedding.dimensions
            or info["state"] != "ready"
            or type(info["expected_passages"]) is not int
            or info["expected_passages"] < 0
            or info["expected_passages"] > 100000
            or type(info["linked_passages"]) is not int
            or info["linked_passages"] != info["expected_passages"]
        ):
            raise HybridReadError("hybrid_generation_unavailable")
        return info

    def assert_current(self, snapshot, *, deadline=None):
        try:
            deadline = (
                deadline
                if deadline is not None
                else time.monotonic() + min(30, self.settings.query_deadline_seconds)
            )
            if self.lexical.assert_current(snapshot, deadline=deadline) is False:
                raise HybridReadError("hybrid_generation_unavailable")
            self._ready(snapshot, deadline=deadline)
            if time.monotonic() >= deadline:
                raise HybridReadError("hybrid_query_deadline")
        except Exception:  # noqa: BLE001 -- do not expose DB/source details
            raise HybridReadError("hybrid_generation_unavailable") from None

    def search(self, question, limit=8):
        if type(limit) is not int or not 1 <= limit <= 8:
            raise HybridReadError("hybrid_query_invalid")
        try:
            deadline = time.monotonic() + self.settings.query_deadline_seconds
            snapshot, lexical = self.lexical.candidate_search(question, limit=20, deadline=deadline)
            if time.monotonic() >= deadline:
                raise HybridReadError("hybrid_query_deadline")
            info = self._ready(snapshot, deadline=deadline)
            if self.lexical.assert_current(snapshot, deadline=deadline) is False:
                raise HybridReadError("hybrid_generation_unavailable")
            if info["expected_passages"] == 0:
                if lexical:
                    raise HybridReadError("hybrid_generation_unavailable")
                self.assert_current(snapshot, deadline=deadline)
                if time.monotonic() >= deadline:
                    raise HybridReadError("hybrid_query_deadline")
                return snapshot, []
            vector = self.embedder.embed_query(question, deadline=deadline)
            semantic = self.store.search(
                self.scope_id,
                snapshot,
                self.settings.embedding.fingerprint,
                vector,
                limit=20,
                deadline=deadline,
            )
            if not isinstance(lexical, (list, tuple)) or len(lexical) > 20:
                raise HybridReadError("hybrid_results_invalid")
            if not isinstance(semantic, (list, tuple)) or len(semantic) > 20:
                raise HybridReadError("hybrid_results_invalid")
            admitted = []
            for item in semantic:
                score = item["semantic_score"]
                if (
                    type(score) not in (int, float)
                    or not math.isfinite(score)
                    or not -1.000001 <= score <= 1.000001
                    or item["hybrid_candidate_id"] != info["candidate_id"]
                ):
                    raise HybridReadError("hybrid_results_invalid")
                if (
                    max(-1.0, min(1.0, score)) >= self.settings.min_semantic_similarity
                    and item["text"].strip()
                ):
                    admitted.append(_hit(item))
            # Normalize both legs to identical original provenance. Transient generation/
            # ranking fields cannot grant identity or cause false same-source conflicts.
            ranked = reciprocal_rank_fusion(
                [_hit(item) for item in lexical if item["text"].strip()],
                admitted,
                k=self.settings.rrf_k,
                lexical_weight=self.settings.lexical_weight,
                semantic_weight=self.settings.semantic_weight,
                limit=limit,
            )
            verified = self.lexical.verify_hits(ranked, snapshot, max_hits=8, deadline=deadline)
            if time.monotonic() >= deadline:
                raise HybridReadError("hybrid_query_deadline")
            if not isinstance(verified, (list, tuple)) or len(verified) != len(ranked):
                raise HybridReadError("hybrid_results_invalid")
            proofs = [_hit(item) for item in verified]
            if [_hit(item) for item in ranked] != proofs:
                raise HybridReadError("hybrid_results_invalid")
            self.assert_current(snapshot, deadline=deadline)
            if time.monotonic() >= deadline:
                raise HybridReadError("hybrid_query_deadline")
            # Ranking metadata is deterministic, but only original-verified text reaches Bolt.
            return snapshot, [rank | proof for rank, proof in zip(ranked, proofs, strict=True)]
        except HybridReadError:
            raise
        except Exception:  # noqa: BLE001 -- no implicit keyword-only or cloud fallback
            raise HybridReadError("hybrid_search_unavailable") from None
