"""Synthetic retrieval metrics validate exact original spans, not parent IDs alone."""

import hashlib
import json
from dataclasses import FrozenInstanceError, replace
from uuid import UUID

import pytest

from pao.hybrid_eval import (
    FIXTURE_VERSION,
    HybridEvaluationError,
    run_retrieval_evaluation,
    synthetic_cases,
    synthetic_documents,
)
from pao.knowledge import Source
from pao.passage_store import passage_id

DOCUMENTS = {item.message_id: item for item in synthetic_documents()}
CASES = {item.question: item for item in synthetic_cases()}


def hit(document, start, end, *, text=None, message_id=None, size=None):
    text = document.body[start:end] if text is None else text
    source = Source(
        filename="body.txt",
        sha256=hashlib.sha256(document.body.encode()).hexdigest(),
        size=len(document.body.encode()) if size is None else size,
        archive_id=UUID("00000000-0000-0000-0000-000000000001"),
        object_path="synthetic/" + document.label + "/body.txt",
    )
    message_id = message_id or document.message_id
    return {
        "message_id": message_id,
        "body_sha256": source.sha256,
        "start": start,
        "end": end,
        "text": text,
        "source": source.model_dump(mode="json"),
        "passage_id": passage_id(message_id, source.sha256, start, end, text, source=source),
    }


def fact_hit(case):
    start, end = case.required_spans[0]
    return hit(DOCUMENTS[case.message_id], start, end)


class Reader:
    def __init__(self, mode="perfect", transform=None):
        self.mode = mode
        self.transform = transform
        self.calls = []

    def search(self, question, *, limit):
        assert limit == 8
        self.calls.append(question)
        case = CASES[question]
        if self.transform is not None:
            result = self.transform(case)
        elif (
            case.message_id is None
            or self.mode == "empty"
            or self.mode == "calibration_only"
            and case.split == "heldout"
        ):
            result = []
        else:
            result = [fact_hit(case)]
        return "a" * 64, result


def test_fixtures_are_frozen_stable_36_answerable_plus_six_absent():
    documents, cases = synthetic_documents(), synthetic_cases()
    assert len(documents) == 36 and len(cases) == 42
    assert documents == synthetic_documents() and cases == synthetic_cases()
    assert len({item.message_id for item in documents}) == 36
    assert len({item.case_id for item in cases}) == 42
    assert [
        sum(case.split == split for case in cases)
        for split in (
            "calibration",
            "heldout",
            "absent",
        )
    ] == [24, 12, 6]
    with pytest.raises(FrozenInstanceError):
        documents[0].body = "mutated"
    assert cases[0].required_spans[0][0] > 64000
    for case in cases:
        if case.message_id is None:
            assert not case.required_spans and not case.answer_aliases
            continue
        document = DOCUMENTS[case.message_id]
        assert document.label not in case.question and case.message_id not in case.question
        assert case.answer_aliases and case.required_spans
        assert all(0 <= start < end <= len(document.body) for start, end in case.required_spans)


def test_perfect_retrieval_reports_splits_and_no_model_quality_claim():
    lexical, hybrid = Reader(), Reader()
    result = run_retrieval_evaluation(lexical, hybrid)
    assert result["fixture_version"] == FIXTURE_VERSION
    assert result["simulated_embeddings"] is True
    assert result["actual_model_quality"] == "not_measured"
    assert len(lexical.calls) == len(hybrid.calls) == 42
    for name in ("lexical", "hybrid"):
        assert result[name]["overall"] == {
            "answerable_cases": 36,
            "absent_cases": 6,
            "recall_at_8": 1.0,
            "hit_at_8": 1.0,
            "mrr_at_8": 1.0,
            "packet_recall": 1.0,
            "absent_nonempty_rate": 0.0,
            "absent_packet_nonempty_rate": 0.0,
        }
        assert result[name]["calibration"]["answerable_cases"] == 24
        assert result[name]["heldout"]["answerable_cases"] == 12
        assert result[name]["absent"]["absent_cases"] == 6
    serialized = json.dumps(result)
    assert all(case.question not in serialized for case in synthetic_cases())


def test_found_at_rank_five_but_dropped_from_four_passage_packet_is_not_context_success():
    target = synthetic_cases()[0]
    document = DOCUMENTS[target.message_id]

    def transform(case):
        if case.message_id is None:
            return []
        if case.case_id != target.case_id:
            return [fact_hit(case)]
        distractors = [hit(document, i * 100, i * 100 + 80) for i in range(4)]
        return distractors + [fact_hit(case)]

    result = run_retrieval_evaluation(Reader(transform=transform), Reader(transform=transform))
    metrics = result["hybrid"]["overall"]
    assert metrics["recall_at_8"] == 1.0
    assert metrics["packet_recall"] == pytest.approx(35 / 36)
    assert result["packet_context_tokens"] == 16384 and result["packet_max_passages"] == 4
    serialized = json.dumps(result)
    assert all(document.body not in serialized for document in synthetic_documents())
    assert "answer_accuracy" not in serialized


def test_heldout_misses_do_not_get_hidden_by_calibration_success():
    result = run_retrieval_evaluation(
        Reader("calibration_only"), Reader(), simulated_embeddings=False
    )
    assert result["simulated_embeddings"] is False
    assert result["actual_model_quality"] == "not_measured"
    assert result["lexical"]["calibration"]["recall_at_8"] == 1
    assert result["lexical"]["heldout"]["recall_at_8"] == 0
    assert result["lexical"]["overall"]["recall_at_8"] == pytest.approx(24 / 36)
    assert result["hybrid"]["heldout"]["recall_at_8"] == 1


def test_correct_parent_with_wrong_span_is_not_a_relevant_hit():
    def wrong_span(case):
        return [hit(DOCUMENTS[case.message_id], 0, 40)] if case.message_id else []

    result = run_retrieval_evaluation(Reader(transform=wrong_span), Reader())
    metrics = result["lexical"]["overall"]
    assert metrics["recall_at_8"] == metrics["hit_at_8"] == metrics["mrr_at_8"] == 0


def test_fact_anchor_cannot_be_only_partially_visible():
    def partial(case):
        if not case.message_id:
            return []
        start, end = case.required_spans[0]
        return [hit(DOCUMENTS[case.message_id], start, end - 1)]

    result = run_retrieval_evaluation(Reader(transform=partial), Reader())
    assert result["lexical"]["overall"]["recall_at_8"] == 0
    assert result["lexical"]["overall"]["hit_at_8"] == 0


def test_recall_counts_required_spans_not_merely_binary_parent_success(monkeypatch):
    case = synthetic_cases()[0]
    two_anchors = replace(case, required_spans=case.required_spans + ((0, 40),))
    monkeypatch.setattr("pao.hybrid_eval.synthetic_cases", lambda: (two_anchors,))
    result = run_retrieval_evaluation(Reader(), Reader())
    metrics = result["hybrid"]["overall"]
    assert metrics["recall_at_8"] == 0.5
    assert metrics["hit_at_8"] == metrics["mrr_at_8"] == 1


def test_mrr_is_first_relevant_rank_not_parent_rank():
    def third(case):
        if not case.message_id:
            return []
        document = DOCUMENTS[case.message_id]
        return [hit(document, 0, 20), hit(document, 20, 40), fact_hit(case)]

    result = run_retrieval_evaluation(Reader(transform=third), Reader())
    assert result["lexical"]["overall"]["mrr_at_8"] == pytest.approx(1 / 3)
    assert result["lexical"]["overall"]["recall_at_8"] == 1


def test_absent_nonempty_rate_counts_any_returned_distractor_not_fake_relevance():
    distractor = fact_hit(next(case for case in synthetic_cases() if case.message_id))
    result = run_retrieval_evaluation(Reader(transform=lambda _: [distractor]), Reader())
    assert result["lexical"]["absent"]["absent_nonempty_rate"] == 1
    assert result["hybrid"]["absent"]["absent_nonempty_rate"] == 0


@pytest.mark.parametrize("mutation", ["foreign_id", "body_revision", "forged_slice", "wrong_size"])
def test_foreign_or_unverified_originals_rejected_not_scored_or_printed(mutation, capsys, caplog):
    def foreign(case):
        if not case.message_id:
            return []
        document = DOCUMENTS[case.message_id]
        start, end = case.required_spans[0]
        if mutation == "foreign_id":
            return [hit(document, start, end, message_id="f" * 64)]
        if mutation == "body_revision":
            changed = type(document)(
                document.message_id, "SYNTHETIC-PRIVATE-SENTINEL", document.label
            )
            return [hit(changed, 0, len(changed.body))]
        if mutation == "forged_slice":
            return [hit(document, start, end, text="X" * (end - start))]
        return [hit(document, start, end, size=len(document.body.encode()) + 1)]

    with pytest.raises(HybridEvaluationError, match="^hybrid_eval_foreign_or_invalid_evidence$"):
        run_retrieval_evaluation(Reader(transform=foreign), Reader())
    assert "SYNTHETIC-PRIVATE-SENTINEL" not in capsys.readouterr().out + caplog.text


@pytest.mark.parametrize("bad", [[{}], [None], "not hits", [1] * 9])
def test_malformed_or_unbounded_hits_fail_closed(bad):
    with pytest.raises(HybridEvaluationError):
        run_retrieval_evaluation(Reader(transform=lambda _: bad), Reader())


def test_reader_exception_is_sanitized_and_never_retried(capsys, caplog):
    class FailedReader:
        calls = 0

        def search(self, *_args, **_kwargs):
            self.calls += 1
            raise RuntimeError("SYNTHETIC-PRIVATE-DSN")

    reader = FailedReader()
    with pytest.raises(HybridEvaluationError, match="^hybrid_eval_reader_failed$"):
        run_retrieval_evaluation(reader, Reader())
    assert reader.calls == 1
    assert "SYNTHETIC-PRIVATE-DSN" not in capsys.readouterr().out + caplog.text


@pytest.mark.parametrize(
    "settings",
    [
        {"simulated_embeddings": 1},
        {"deadline_seconds": 0},
        {"deadline_seconds": 3601},
        {"deadline_seconds": True},
    ],
)
def test_evaluation_settings_are_bounded(settings):
    with pytest.raises(HybridEvaluationError, match="^hybrid_eval_settings_invalid$"):
        run_retrieval_evaluation(Reader(), Reader(), **settings)


def test_global_deadline_stops_new_reader_calls(monkeypatch):
    now = [0.0]
    lexical, hybrid = Reader(), Reader()
    original = lexical.search

    def first(*args, **kwargs):
        result = original(*args, **kwargs)
        now[0] = 2.0
        return result

    lexical.search = first
    monkeypatch.setattr("pao.hybrid_eval.time.monotonic", lambda: now[0])
    with pytest.raises(HybridEvaluationError, match="^hybrid_eval_deadline$"):
        run_retrieval_evaluation(lexical, hybrid, deadline_seconds=1)
    assert len(lexical.calls) == 1 and not hybrid.calls
