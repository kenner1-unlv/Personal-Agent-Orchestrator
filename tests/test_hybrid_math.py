"""Known-vector and independent rank-fusion arithmetic; synthetic identities only."""

import math

import pytest

from pao.hybrid_math import (
    HybridMathError,
    cosine_similarity,
    normalize_vector,
    reciprocal_rank_fusion,
    validate_vector,
)


def hit(identifier, **extra):
    return {
        "passage_id": identifier,
        "text": "Synthetic original",
        "source": {"sha256": "a" * 64},
    } | extra


def test_known_cosines_are_scale_independent_and_include_negative_values():
    assert cosine_similarity([3, 4], [30, 40]) == pytest.approx(1)
    assert cosine_similarity([3, 4], [-3, -4]) == pytest.approx(-1)
    assert cosine_similarity([1, 0], [0, 2]) == pytest.approx(0)
    assert cosine_similarity([1, 1], [1, 0]) == pytest.approx(1 / math.sqrt(2))
    assert cosine_similarity([1e308, 1e308], [1e-308, 1e-308]) == pytest.approx(1)


def test_validation_preserves_scale_but_normalization_is_unit_length():
    assert validate_vector([3, 4], 2) == (3.0, 4.0)
    assert normalize_vector([3, 4], 2) == pytest.approx((0.6, 0.8))


@pytest.mark.parametrize(
    "vector,dimensions",
    [
        ([], 0),
        ([1], 2),
        ([0, 0], 2),
        ([True], 1),
        (["1"], 1),
        ([math.nan], 1),
        ([math.inf], 1),
        ([-math.inf], 1),
        ([1], True),
        ([1], 1.0),
        ((x for x in [1]), 1),
        ([10**1000], 1),
    ],
)
def test_invalid_vector_rejects_with_safe_code(vector, dimensions):
    with pytest.raises(HybridMathError, match="^hybrid_vector_invalid$"):
        validate_vector(vector, dimensions)


@pytest.mark.parametrize("a,b", [([1], [1, 2]), ([0], [1]), (None, [1]), ([1], [math.nan])])
def test_cosine_rejects_invalid_dimensions_or_values(a, b):
    with pytest.raises(HybridMathError):
        cosine_similarity(a, b)


def test_rrf_hand_calculated_missing_leg_and_overlap():
    lexical = [hit("A"), hit("B"), hit("C")]
    semantic = [hit("C"), hit("D"), hit("B")]
    result = reciprocal_rank_fusion(lexical, semantic)
    assert [item["passage_id"] for item in result] == ["C", "B", "A", "D"]
    indexed = {item["passage_id"]: item for item in result}
    assert indexed["C"]["fusion_score"] == pytest.approx(1 / 63 + 1 / 61)
    assert indexed["B"]["fusion_score"] == pytest.approx(1 / 62 + 1 / 63)
    assert indexed["A"]["fusion_score"] == pytest.approx(1 / 61)
    assert indexed["A"]["semantic_rank"] is None
    assert indexed["D"]["lexical_rank"] is None


def test_deduplication_precedes_ranking_and_ties_use_best_leg_then_id():
    result = reciprocal_rank_fusion([hit("B"), hit("B"), hit("A")], [hit("A"), hit("C")])
    indexed = {item["passage_id"]: item for item in result}
    assert indexed["A"]["lexical_rank"] == 2
    assert indexed["A"]["fusion_score"] == pytest.approx(1 / 62 + 1 / 61)
    assert [item["passage_id"] for item in reciprocal_rank_fusion([hit("B")], [hit("A")])] == [
        "A",
        "B",
    ]
    # Equal score with different best ranks: rank1+rank3 versus two rank2, k1.
    assert (
        reciprocal_rank_fusion([hit("B"), hit("A")], [hit("A"), hit("B")], k=1)[0]["passage_id"]
        == "A"
    )


def test_weighted_rrf_is_not_normalized_probability_and_limit_is_bounded():
    result = reciprocal_rank_fusion(
        [hit("A"), hit("B")], [hit("B")], k=1, lexical_weight=10, semantic_weight=10, limit=1
    )
    assert len(result) == 1 and result[0]["passage_id"] == "B"
    assert result[0]["fusion_score"] == pytest.approx(10 / 3 + 10 / 2)


def test_provenance_is_preserved_but_not_mutable_through_result():
    original = hit("A", message_id="b" * 64, start=4, end=22, body_sha256="c" * 64)
    result = reciprocal_rank_fusion([original | {"score": 9}], [original | {"score": 0.1}])
    assert all(result[0][key] == value for key, value in original.items())
    result[0]["source"]["sha256"] = "changed"
    assert original["source"]["sha256"] == "a" * 64
    assert "score" not in result[0]


@pytest.mark.parametrize("key,value", [("text", "Changed"), ("start", 3), ("source", {})])
@pytest.mark.parametrize("same_leg", [True, False])
def test_same_id_conflicting_evidence_rejected_even_duplicate(key, value, same_leg):
    first, changed = hit("A"), hit("A", **{key: value})
    legs = ([first, changed], []) if same_leg else ([first], [changed])
    with pytest.raises(HybridMathError, match="^hybrid_passage_identity_conflict$"):
        reciprocal_rank_fusion(*legs)


@pytest.mark.parametrize(
    "settings",
    [
        {"k": 0},
        {"k": 1001},
        {"k": True},
        {"limit": 0},
        {"limit": 9},
        {"lexical_weight": 0},
        {"semantic_weight": -1},
        {"semantic_weight": math.nan},
        {"lexical_weight": math.inf},
        {"lexical_weight": True},
        {"semantic_weight": 10.1},
    ],
)
def test_rrf_rejects_unbounded_or_invalid_settings(settings):
    with pytest.raises(HybridMathError):
        reciprocal_rank_fusion([], [], **settings)


@pytest.mark.parametrize("leg", [[hit("A")] * 21, [{}], [None], "not a list"])
def test_leg_size_and_identity_validation(leg):
    with pytest.raises(HybridMathError):
        reciprocal_rank_fusion(leg, [])


def test_empty_legs_are_empty_not_a_fallback():
    assert reciprocal_rank_fusion([], []) == []


def test_extreme_weight_rejection_does_not_leak_overflow_exception():
    with pytest.raises(HybridMathError, match="^hybrid_rank_settings_invalid$"):
        reciprocal_rank_fusion([], [], lexical_weight=10**1000)


def test_equal_fusion_score_uses_best_leg_before_passage_id():
    result = reciprocal_rank_fusion(
        [hit("Z"), hit("A")],
        [hit("X"), hit("A"), hit("Y"), hit("W"), hit("Z")],
        k=1,
    )
    assert result[0]["fusion_score"] == result[1]["fusion_score"]
    assert [item["passage_id"] for item in result[:2]] == ["Z", "A"]


def test_semantic_score_is_transient_not_source_identity_or_probability():
    result = reciprocal_rank_fusion([hit("A")], [hit("A", semantic_score=0.75)])
    assert result[0]["lexical_rank"] == result[0]["semantic_rank"] == 1
    assert "semantic_score" not in result[0]
    assert result[0]["fusion_score"] == pytest.approx(2 / 61)
