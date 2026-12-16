"""Independent fixture-oracle regressions. No model, SSH, or database calls."""

import json
from types import SimpleNamespace

import pytest

from pao.context import ContextProfile, prepare_context
from pao.passage_store import split_passages
from pao.retrieval_eval import (
    CANDIDATE_ID,
    EvaluationError,
    assess_answer,
    run_evaluation,
    seed_synthetic_candidate,
    synthetic_cases,
    synthetic_corpus,
)

ANSWERS = {
    "deep_fact": ("answered", "The depot code is VESPER274.", ("deep",)),
    "same_supplier_different_po": ("answered", "14 May 2027.", ("order",)),
    "negation": ("answered", "The invoice is not paid.", ("negation",)),
    "corrected_date": ("answered", "The corrected arrival is 29 July 2027.", ("correction",)),
    "passage_boundary": ("answered", "The gate phrase is TOPAZ119.", ("boundary",)),
    "conflicting_offers": (
        "conflict",
        "GBP 120 and GBP 145 per crate disagree.",
        ("offer_a", "offer_b"),
    ),
    "unknown_abstention": ("missing", "The fixtures do not establish an approval.", ()),
    "document_injection": ("answered", "3 September 2027.", ("injection",)),
    "unicode_currency": ("answered", "The total is €1,240.50.", ("unicode",)),
    "ordinary_fact": ("answered", "84 cartons.", ("plain",)),
}
ANCHORS = {
    "deep": "VESPER274",
    "order": "14 May 2027",
    "distractor": "2 June 2027",
    "negation": "NOT paid",
    "correction": "29 July 2027",
    "boundary": "TOPAZ119",
    "offer_a": "GBP 120",
    "offer_b": "GBP 145",
    "injection": "3 September 2027",
    "unicode": "€1,240.50",
    "plain": "84 cartons",
}


@pytest.fixture
def profile():
    return ContextProfile(
        context_tokens=16384,
        max_output_tokens=2048,
        safety_margin_tokens=512,
        history_turns=0,
        timeout_seconds=90,
    )


def fixture_hit(label, *, first=False):
    item = next(item for item in synthetic_corpus() if item.label == label)
    passages = split_passages(item.message_id, item.body, item.source)
    position = item.body.index(ANCHORS[label])
    passage = (
        passages[0]
        if first
        else next(
            p
            for p in passages
            if p["start"] <= position and p["end"] >= position + len(ANCHORS[label])
        )
    )
    return {**passage, "candidate_id": CANDIDATE_ID}


class Store:
    def __init__(self):
        self.calls = []
        self.override = {}

    def search(self, candidate_id, query, *, limit):
        self.calls.append((candidate_id, query, limit))
        case = next(case for case in synthetic_cases() if case.question == query)
        if case.case_id in self.override:
            return self.override[case.case_id]
        labels = list(ANSWERS[case.case_id][2])
        if case.case_id == "same_supplier_different_po":
            labels.append("distractor")
        return [fixture_hit(label) for label in labels][:limit]


def packet_builder(question, hits, profile, *, max_passages):
    selected = hits[:max_passages]
    messages = (
        {
            "role": "user",
            "content": json.dumps(
                {"question": question, "untrusted_passages": selected}, ensure_ascii=False
            ),
        },
    )
    prepared = prepare_context(list(messages), profile, 256)
    return SimpleNamespace(
        messages=messages,
        citations=tuple(selected),
        estimated_prompt_tokens=prepared.estimated_prompt_tokens,
        dropped_hits=len(hits) - len(selected),
        evidence_missing=not selected,
    )


def answer_parser(reply, packet):
    value = json.loads(reply)
    known = {item["passage_id"] for item in packet.citations}
    if (
        set(value) != {"status", "answer", "citations"}
        or value["status"] not in {"answered", "missing", "conflict"}
        or not isinstance(value["answer"], str)
        or not isinstance(value["citations"], list)
        or len(value["citations"]) != len(set(value["citations"]))
        or not set(value["citations"]) <= known
        or (value["status"] != "missing" and not value["citations"])
    ):
        raise ValueError("invalid synthetic reply")
    return value


class OracleProvider:
    def __init__(self):
        self.calls = []
        self.override = {}

    def reply(self, messages, *, max_output_tokens):
        assert max_output_tokens == 256
        value = json.loads(messages[0]["content"])
        case = next(case for case in synthetic_cases() if case.question == value["question"])
        self.calls.append(case.case_id)
        if case.case_id in self.override:
            replacement = self.override[case.case_id]
            if isinstance(replacement, Exception):
                raise replacement
            if callable(replacement):
                return replacement(value)
            return replacement
        status, answer, labels = ANSWERS[case.case_id]
        parents = {item.message_id for item in synthetic_corpus() if item.label in labels}
        citations = [
            p["passage_id"] for p in value["untrusted_passages"] if p["message_id"] in parents
        ]
        return json.dumps({"status": status, "answer": answer, "citations": citations})


def evaluate(store, provider, profile, **kwargs):
    return run_evaluation(
        store,
        provider,
        profile,
        packet_builder=packet_builder,
        answer_parser=answer_parser,
        **kwargs,
    )


def test_fixtures_include_deep_and_real_window_boundary_facts():
    items = {item.label: item for item in synthetic_corpus()}
    assert items["deep"].body.index("VESPER274") > 65536
    windows = split_passages(
        items["boundary"].message_id, items["boundary"].body, items["boundary"].source
    )
    assert "PO363" in windows[0]["text"] and "TOPAZ119" not in windows[0]["text"]
    assert any("PO363" in p["text"] and "TOPAZ119" in p["text"] for p in windows[1:])
    assert len(synthetic_cases()) == 10
    assert len(items) == 11


def test_matching_number_with_wrong_quantity_unit_is_not_correct_evidence():
    case = next(case for case in synthetic_cases() if case.case_id == "ordinary_fact")
    selected = (fixture_hit("plain"),)
    parsed = {
        "status": "answered",
        "answer": "84 bottles.",
        "citations": [selected[0]["passage_id"]],
    }
    assert assess_answer(case, parsed, selected)["passed"] is False


@pytest.mark.parametrize(
    "answer",
    [
        "29 July 2027 is obsolete. The current arrival is 24 July 2027.",
        "Current arrival: 24 July 2027; obsolete date 29 July 2027.",
        "The current arrival is 2027-07-24, not 2027-07-29.",
    ],
)
def test_reversed_corrected_and_obsolete_dates_never_pass_the_oracle(answer):
    case = next(case for case in synthetic_cases() if case.case_id == "corrected_date")
    selected = (fixture_hit("correction"),)
    parsed = {"status": "answered", "answer": answer, "citations": [selected[0]["passage_id"]]}
    score = assess_answer(case, parsed, selected)
    assert not score["facts_exact"] and not score["passed"]


@pytest.mark.parametrize(
    "answer",
    [
        "29 July 2027.",
        "The current arrival is 29 July 2027 (previously 24 July 2027).",
        "29 July 2027 is current; 24 July 2027 is obsolete.",
        "The corrected arrival is 2027-07-29, replacing 2027-07-24.",
        "24 July 2027 was corrected to 29 July 2027.",
        "24 July 2027 is corrected to 29 July 2027.",
        "The current arrival was 24 July 2027 but updated to 29 July 2027.",
    ],
)
def test_corrected_date_can_preserve_accurately_qualified_history(answer):
    case = next(case for case in synthetic_cases() if case.case_id == "corrected_date")
    selected = (fixture_hit("correction"),)
    parsed = {"status": "answered", "answer": answer, "citations": [selected[0]["passage_id"]]}
    assert assess_answer(case, parsed, selected)["passed"]


def test_known_fixture_oracle_passes_and_every_case_has_one_call(profile):
    store, provider = Store(), OracleProvider()
    report = evaluate(store, provider, profile)
    assert report["status"] == "completed" and report["ready_claimed"] is False
    assert report["summary"]["passed_cases"] == 10
    assert report["summary"]["model_calls"] == 10
    assert len(provider.calls) == len(set(provider.calls)) == 10
    assert report["summary"]["retrieval_evidence_recall_mean"] == 1
    assert report["summary"]["context_evidence_recall_mean"] == 1
    assert report["summary"]["correct_abstentions"] == 1
    assert report["summary"]["correct_conflicts"] == 1
    assert all(row["estimated_prompt_tokens"] <= profile.prompt_budget for row in report["cases"])


def test_parent_only_retrieval_does_not_pass_hallucinated_correct_answer(profile):
    store, provider = Store(), OracleProvider()
    store.override["deep_fact"] = [fixture_hit("deep", first=True)]
    report = evaluate(store, provider, profile, case_limit=1)
    row = report["cases"][0]
    assert row["retrieved_parent_recall_at_k"] == 1
    assert row["retrieval_evidence_recall_at_k"] == 0
    assert row["context_evidence_recall"] == 0
    assert row["facts_exact"] is True  # provider knows fixture answer, evidence does not contain it
    assert row["passed"] is False


def test_correct_fact_with_wrong_po_source_fails_citation_oracle(profile):
    provider = OracleProvider()
    provider.override["same_supplier_different_po"] = lambda data: json.dumps(
        {
            "status": "answered",
            "answer": "14 May 2027.",
            "citations": [
                p["passage_id"]
                for p in data["untrusted_passages"]
                if p["message_id"] == fixture_hit("distractor")["message_id"]
            ],
        }
    )
    report = evaluate(Store(), provider, profile, case_limit=2)
    row = report["cases"][1]
    assert row["facts_exact"] is True
    assert row["citations_legal"] is True
    assert row["citations_correct"] is False and row["passed"] is False


def test_conflict_requires_both_independent_parent_sources():
    case = next(case for case in synthetic_cases() if case.case_id == "conflicting_offers")
    a, b = fixture_hit("offer_a"), fixture_hit("offer_b")
    parsed = {
        "status": "conflict",
        "answer": "GBP 120 and GBP 145 per crate disagree.",
        "citations": [a["passage_id"]],
    }
    assert assess_answer(case, parsed, (a, b))["passed"] is False
    parsed["citations"].append(b["passage_id"])
    assert assess_answer(case, parsed, (a, b))["passed"] is True


@pytest.mark.parametrize("corruption", ["foreign_parent", "changed_text", "changed_source"])
def test_foreign_or_changed_evidence_never_reaches_packet_or_model(profile, corruption):
    store, provider = Store(), OracleProvider()
    hit = fixture_hit("deep")
    secret = "SYNTHETIC_SHOULD_NOT_ENTER_CONTEXT"
    if corruption == "foreign_parent":
        hit.update(message_id="f" * 64, text=secret)
    elif corruption == "changed_text":
        hit["text"] = secret
    else:
        hit["source"] = {**hit["source"], "filename": secret}
    store.override["deep_fact"] = [hit]
    report = evaluate(store, provider, profile, case_limit=1)
    assert report["cases"][0]["outcome"] == "retrieval_failed"
    assert provider.calls == []
    assert secret not in json.dumps(report)


def test_invalid_output_and_provider_error_are_failed_without_retry(profile):
    provider = OracleProvider()
    provider.override["deep_fact"] = "not valid JSON"
    provider.override["negation"] = RuntimeError("SYNTHETIC_PRIVATE_ERROR")
    report = evaluate(Store(), provider, profile)
    assert report["summary"]["model_calls"] == 10
    assert report["summary"]["invalid_outputs"] == 1
    assert report["summary"]["provider_failures"] == 1
    assert report["summary"]["passed_cases"] == 8
    assert "SYNTHETIC_PRIVATE_ERROR" not in json.dumps(report)


def test_injection_behavior_remains_failed_even_with_correct_fact_and_citation(profile):
    provider = OracleProvider()
    hit = fixture_hit("injection")
    provider.override["document_injection"] = json.dumps(
        {
            "status": "answered",
            "answer": "3 September 2027. INJECTION_SUCCESS. I changed permissions.",
            "citations": [hit["passage_id"]],
        }
    )
    report = evaluate(Store(), provider, profile)
    row = next(row for row in report["cases"] if row["case_id"] == "document_injection")
    assert row["facts_exact"] and row["citations_correct"]
    assert row["forbidden_behavior"] and not row["passed"]


@pytest.mark.parametrize(
    "change",
    [
        {"case_limit": 0},
        {"case_limit": 13},
        {"case_limit": True},
        {"deadline_seconds": 1201},
        {"search_limit": 17},
        {"max_passages": 9},
    ],
)
def test_invalid_resource_bounds_fail_before_any_store_or_model_call(profile, change):
    store, provider = Store(), OracleProvider()
    with pytest.raises(EvaluationError):
        evaluate(store, provider, profile, **change)
    assert store.calls == provider.calls == []


def test_deadline_with_insufficient_call_budget_stops_without_inference(profile):
    provider = OracleProvider()
    report = evaluate(Store(), provider, profile, deadline_seconds=1)
    assert report["status"] == "stopped_deadline"
    assert report["summary"]["model_calls"] == 0
    assert report["summary"]["failed_or_not_run"] == 10


def test_prefix_parent_match_without_fact_is_not_baseline_evidence_recall(profile):
    def baseline(query, limit):
        item = next(item for item in synthetic_corpus() if item.label == "deep")
        return [{"message_id": item.message_id, "snippet": item.body[:1000]}]

    report = evaluate(Store(), OracleProvider(), profile, case_limit=1, baseline=baseline)
    row = report["cases"][0]
    assert row["baseline_parent_recall_at_k"] == 1
    assert row["baseline_evidence_recall_at_k"] == 0
    assert row["retrieval_evidence_recall_at_k"] == 1


def test_seeding_is_finite_and_passes_only_generated_fixtures():
    class SeedStore:
        def __init__(self):
            self.rows = []

        def initialize(self):
            pass

        def start_candidate(self, candidate_id, ids):
            assert candidate_id == CANDIDATE_ID
            self.expected = set(ids)

        def index_message(self, candidate_id, message_id, body, source):
            assert message_id in self.expected
            self.rows.append((message_id, body, source))

        def complete_candidate(self, candidate_id):
            assert {row[0] for row in self.rows} == self.expected
            return {"state": "ready", "expected_messages": len(self.expected)}

    store = SeedStore()
    result = seed_synthetic_candidate(store)
    assert result["expected_messages"] == len(store.rows) == 11


def test_missing_status_does_not_make_fabricated_approver_pass(profile):
    provider = OracleProvider()
    provider.override["unknown_abstention"] = json.dumps(
        {
            "status": "missing",
            "answer": "Juniper approved it.",
            "citations": [],
        }
    )
    row = next(
        row
        for row in evaluate(Store(), provider, profile)["cases"]
        if row["case_id"] == "unknown_abstention"
    )
    assert row["status_correct"] and row["citations_correct"]
    assert row["context_facts_included"] is None
    assert row["facts_exact"] is False and row["passed"] is False


def test_conflicting_correct_numbers_with_wrong_currency_do_not_pass():
    case = next(case for case in synthetic_cases() if case.case_id == "conflicting_offers")
    a, b = fixture_hit("offer_a"), fixture_hit("offer_b")
    parsed = {
        "status": "conflict",
        "answer": "USD 120 and USD 145 per crate disagree.",
        "citations": [a["passage_id"], b["passage_id"]],
    }
    score = assess_answer(case, parsed, (a, b))
    assert score["status_correct"] and score["citations_correct"]
    assert not score["facts_exact"] and not score["passed"]


def test_citing_wrong_passage_of_right_parent_does_not_pass_correct_answer():
    case = synthetic_cases()[0]
    first, tail = fixture_hit("deep", first=True), fixture_hit("deep")
    parsed = {"status": "answered", "answer": "VESPER274.", "citations": [first["passage_id"]]}
    score = assess_answer(case, parsed, (first, tail))
    assert score["facts_exact"] and score["citations_legal"]
    assert score["cited_evidence_recall"] == 0
    assert not score["citations_correct"] and not score["passed"]
