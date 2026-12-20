"""Bounded deterministic hybrid ranking. Fusion scores are ranks, not probabilities."""

import math
from copy import deepcopy


class HybridMathError(ValueError):
    """Fixed public validation codes; never include source text or vectors."""


def validate_vector(value, dimensions):
    """Return finite floats without changing their scale; zero vectors are invalid."""
    if (
        type(dimensions) is not int
        or not 1 <= dimensions <= 8192
        or not isinstance(value, (tuple, list))
        or len(value) != dimensions
    ):
        raise HybridMathError("hybrid_vector_invalid")
    try:
        if any(type(item) not in (int, float) for item in value):
            raise ValueError("number")
        result = tuple(float(item) for item in value)
        if not all(math.isfinite(item) for item in result) or not any(result):
            raise ValueError("norm")
        return result
    except (ValueError, TypeError, OverflowError):
        raise HybridMathError("hybrid_vector_invalid") from None


def normalize_vector(value, dimensions):
    """L2-normalize without overflow/underflow when finite coordinates are extreme."""
    vector = validate_vector(value, dimensions)
    scale = max(abs(item) for item in vector)
    scaled = tuple(item / scale for item in vector)
    norm = math.sqrt(math.fsum(item * item for item in scaled))
    return tuple(item / norm for item in scaled)


def cosine_similarity(a, b):
    if not isinstance(a, (list, tuple)):
        raise HybridMathError("hybrid_vector_invalid")
    first, second = normalize_vector(a, len(a)), normalize_vector(b, len(a))
    # Roundoff must not turn a valid cosine into an impossible distance.
    return max(-1.0, min(1.0, math.fsum(x * y for x, y in zip(first, second, strict=True))))


_RANK_FIELDS = {"score", "rank", "semantic_score", "fusion_score", "lexical_rank", "semantic_rank"}


def reciprocal_rank_fusion(
    lexical, semantic, *, k=60, lexical_weight=1.0, semantic_weight=1.0, limit=8
):
    return _rank_fusion(
        lexical,
        semantic,
        k=k,
        lexical_weight=lexical_weight,
        semantic_weight=semantic_weight,
        limit=limit,
        maximum=8,
    )


def metadata_rank_fusion(lexical, metadata, *, limit=20):
    """Bounded first-stage lexical/metadata ranks before existing semantic fusion."""
    return _rank_fusion(
        lexical, metadata, k=60, lexical_weight=1.0, semantic_weight=1.0, limit=limit, maximum=20
    )


def _rank_fusion(lexical, semantic, *, k, lexical_weight, semantic_weight, limit, maximum):
    """Deduplicate each bounded leg before ranking and reject conflicting identities.

    Readers validate source authenticity. Here every non-ranking field is part of
    identity: the same passage ID cannot silently name different source evidence.
    Returned hits are independent copies, preserving original provenance.
    """
    if (
        type(k) is not int
        or not 1 <= k <= 1000
        or type(limit) is not int
        or not 1 <= limit <= maximum
    ):
        raise HybridMathError("hybrid_rank_settings_invalid")
    for weight in (lexical_weight, semantic_weight):
        if type(weight) not in (float, int) or not 0 < weight <= 10 or not math.isfinite(weight):
            raise HybridMathError("hybrid_rank_settings_invalid")
    merged = {}
    for name, hits in (("lexical", lexical), ("semantic", semantic)):
        if not isinstance(hits, (list, tuple)) or len(hits) > 20:
            raise HybridMathError("hybrid_rank_input_invalid")
        seen = set()
        for item in hits:
            if not isinstance(item, dict):
                raise HybridMathError("hybrid_rank_input_invalid")
            identity = {key: value for key, value in item.items() if key not in _RANK_FIELDS}
            passage = item.get("passage_id")
            if not isinstance(passage, str) or not passage or len(passage) > 256:
                raise HybridMathError("hybrid_rank_input_invalid")
            if passage in merged and merged[passage]["identity"] != identity:
                raise HybridMathError("hybrid_passage_identity_conflict")
            if passage in seen:
                continue
            seen.add(passage)
            entry = merged.setdefault(passage, {"identity": deepcopy(identity)})
            entry[name + "_rank"] = len(seen)
    result = []
    for entry in merged.values():
        lexical_rank, semantic_rank = entry.get("lexical_rank"), entry.get("semantic_rank")
        score = (lexical_weight / (k + lexical_rank) if lexical_rank is not None else 0.0) + (
            semantic_weight / (k + semantic_rank) if semantic_rank is not None else 0.0
        )
        result.append(
            entry["identity"]
            | {
                "fusion_score": score,
                "lexical_rank": lexical_rank,
                "semantic_rank": semantic_rank,
            }
        )
    result.sort(
        key=lambda item: (
            -item["fusion_score"],
            min(rank for rank in (item["lexical_rank"], item["semantic_rank"]) if rank is not None),
            item["passage_id"],
        )
    )
    return result[:limit]
