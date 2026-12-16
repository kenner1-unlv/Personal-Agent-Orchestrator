"""Real disposable PG + real packet/parser integration; inference remains explicitly mocked."""

import json

import pytest

from pao.context import ContextProfile
from pao.knowledge import KnowledgeStore
from pao.passage_store import PassageStore
from pao.retrieval_eval import (
    BASELINE_ID,
    run_evaluation,
    seed_prefix_baseline,
    seed_synthetic_candidate,
    synthetic_cases,
    synthetic_corpus,
)
from tests.test_recovery import database  # noqa: F401
from tests.test_retrieval_eval import ANCHORS, ANSWERS


class PacketOracle:
    def __init__(self):
        self.calls = 0

    def reply(self, messages, *, max_output_tokens):
        assert max_output_tokens == 256
        self.calls += 1
        prompt = messages[0]["content"]
        question = json.loads(
            prompt.split("\nQUESTION_JSON:", 1)[1].split("\nUNTRUSTED_EVIDENCE_JSON:", 1)[0]
        )
        passages = json.loads(
            prompt.split("\nUNTRUSTED_EVIDENCE_JSON:", 1)[1].split("\nSELECTION_JSON:", 1)[0]
        )
        case = next(case for case in synthetic_cases() if case.question == question)
        status, answer, labels = ANSWERS[case.case_id]
        citations = [
            passage["citation_id"]
            for passage in passages
            if any(ANCHORS[label] in passage["text"] for label in labels)
        ]
        return json.dumps({"status": status, "answer": answer, "citations": citations})


@pytest.mark.integration
def test_actual_pg_packets_and_oracle_find_deep_facts_without_baseline_mutation(database):  # noqa: F811
    dsn, _ = database
    store = PassageStore(dsn)
    seed_synthetic_candidate(store)
    baseline = KnowledgeStore(dsn)
    seed_prefix_baseline(baseline)
    before = baseline.stats(BASELINE_ID)
    cfg = ContextProfile(
        context_tokens=16384,
        max_output_tokens=2048,
        safety_margin_tokens=512,
        history_turns=64,
        timeout_seconds=90,
    )
    provider = PacketOracle()
    report = run_evaluation(
        store,
        provider,
        cfg,
        baseline=lambda query, limit: baseline.search(query, BASELINE_ID, limit=limit),
    )
    assert report["status"] == "completed" and report["summary"]["passed_cases"] == 10
    assert report["query_mode"] == "original_question_no_oracle_hints"
    assert all(row["retrieval_query"] == row["question"] for row in report["cases"])
    assert report["summary"]["model_calls"] == provider.calls == 10
    assert report["summary"]["retrieval_evidence_recall_mean"] == 1
    assert report["summary"]["context_evidence_recall_mean"] == 1
    assert all(row["estimated_prompt_tokens"] <= cfg.prompt_budget for row in report["cases"])
    deep = next(row for row in report["cases"] if row["case_id"] == "deep_fact")
    assert deep["baseline_evidence_recall_at_k"] == 0
    assert deep["retrieval_evidence_recall_at_k"] == deep["context_evidence_recall"] == 1
    assert baseline.stats(BASELINE_ID) == before
    assert any(
        item.body.index("VESPER274") > 65536 for item in synthetic_corpus() if item.label == "deep"
    )
