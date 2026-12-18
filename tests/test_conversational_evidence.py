"""Synthetic natural display, durable-reference interpretation and conversation bounds."""

import re

import pytest

from pao.chat_evidence import UNAVAILABLE, EvidenceProvider
from pao.conversational_evidence import (
    contextual_question,
    date_ambiguity,
    focus_followup,
    natural_reply,
    references,
    source_request,
)
from pao.email_citations import SOURCE_PREFIX, render_sources
from tests.test_chat_evidence import Base, Reader, make_hits
from tests.test_email_metadata_packet import metadata_for


def recorded():
    hits = make_hits()
    meta = {hits[0]["message_id"]: metadata_for(hits[0])}
    raw = (
        "The fictional vials should arrive on May 12."
        + SOURCE_PREFIX
        + render_sources([h | {"email_metadata": meta[h["message_id"]]} for h in hits])
    )
    return raw, hits, meta


def test_default_display_is_plain_while_raw_provenance_is_retained():
    raw, hits, _ = recorded()
    visible = natural_reply(raw)
    assert visible == "The fictional vials should arrive on May 12."
    assert not re.search(r"[a-f0-9]{64}", visible)
    assert hits[0]["body_sha256"] in raw
    refs = references(raw)
    assert len(refs) == 1 and refs[0].message_id == hits[0]["message_id"]
    assert refs[0].metadata_sha256 is not None


@pytest.mark.parametrize(
    "question",
    [
        "sources?",
        "/sources",
        "Where did you get that?",
        "Can I see the sources?",
        "show me your sources",
        "which email was that from?",
    ],
)
def test_source_requests_are_conservative_whole_questions(question):
    assert source_request(question)


@pytest.mark.parametrize(
    "question",
    [
        "What was the source of the delay?",
        "List sources of freight increases",
        "Who supplied the vial?",
    ],
)
def test_actual_content_questions_do_not_turn_into_source_lookup(question):
    assert not source_request(question)


def test_sources_after_provider_restart_reverify_recorded_references_without_a_model_call():
    raw, hits, meta = recorded()
    reader = Reader(hits)
    checked = []
    reader.resolve_sources = lambda refs: checked.append(refs) or ("a" * 64, hits, meta)
    base = Base()
    fresh = EvidenceProvider(base, reader, lambda: None)
    source_reply = fresh.reply(
        [{"role": "user", "content": "Where did you get that?"}], source_reference=raw
    )
    visible = fresh.display_reply(source_reply)
    assert "Fictional harbor update" in visible and "Riley" in visible
    assert "Received UTC:" in visible and not re.search(r"[a-f0-9]{64}", visible)
    assert checked and not base.calls
    assert fresh.authorize_delivery(source_reply)
    reader.current = False
    assert not fresh.authorize_delivery(source_reply)


def test_corrupt_or_stale_source_request_never_searches_for_an_unrelated_replacement():
    raw, hits, _ = recorded()
    reader = Reader(hits)

    def bad(*args):
        raise ValueError("synthetic-private-details")

    reader.resolve_sources = bad
    base = Base()
    p = EvidenceProvider(base, reader, lambda: None)
    assert p.reply([{"role": "user", "content": "sources?"}], source_reference=raw) == UNAVAILABLE
    assert not base.calls and not reader.searches


def test_no_recorded_source_is_explicit_not_an_invented_reference():
    base = Base()
    reader = Reader(make_hits())
    p = EvidenceProvider(base, reader, lambda: None)
    assert "recorded source" in p.reply([{"role": "user", "content": "sources?"}])
    assert not reader.searches and not base.calls


def test_missing_and_unavailable_remain_distinct_but_read_naturally():
    from pao.chat_evidence import NOT_FOUND

    assert "specific detail" in EvidenceProvider.display_reply(NOT_FOUND)
    assert "lookup just now" in EvidenceProvider.display_reply(UNAVAILABLE)
    assert EvidenceProvider.display_reply(NOT_FOUND) != EvidenceProvider.display_reply(UNAVAILABLE)


@pytest.mark.parametrize(
    "replacement", ["[2] M1 chars", "[1] M9 chars", "[1] M1 chars 9:0", "# invented"]
)
def test_malformed_reference_is_not_displayed_or_accepted(replacement):
    raw, _, _ = recorded()
    broken = raw.replace("[1] M1 chars", replacement)
    with pytest.raises(ValueError):
        references(broken)
    with pytest.raises(ValueError):
        natural_reply(broken)


def test_explicit_followup_uses_owner_question_only_and_keeps_component_request_primary():
    messages = [
        {"role": "user", "content": "When will the fictional Juniper shipment arrive?"},
        {"role": "assistant", "content": "UNVERIFIED_OLD_DATE 2027-05-01"},
        {"role": "user", "content": "What about the vials, not the stoppers?"},
    ]
    result = contextual_question(messages)
    assert "Juniper" in result and result.endswith("What about the vials, not the stoppers?")
    assert "NOT evidence" in result and "UNVERIFIED_OLD_DATE" not in result
    assert len(result.encode()) <= 1024


def test_self_contained_question_is_not_contaminated_by_prior_topic():
    q = "When will the unrelated supplier dispatch the shipment?"
    assert (
        contextual_question(
            [{"role": "user", "content": "Different topic"}, {"role": "user", "content": q}]
        )
        == q
    )


def test_overlong_context_and_greetings_are_not_added_to_a_followup():
    q = "What about the vials?"
    assert (
        contextual_question(
            [
                {"role": "user", "content": "a" * 513},
                {"role": "assistant", "content": "private fake fact"},
                {"role": "user", "content": "Hello"},
                {"role": "user", "content": q},
            ]
        )
        == q
    )


def test_followup_requested_component_survives_distractor_selection_budget():
    distractors = make_hits(count=7, body="Fictional Juniper stoppers arrive May 1.")
    target = make_hits(count=8, body="Fictional Juniper vials arrive May 12.")[7]
    current = "What about the vials, not the stoppers?"
    contextual = contextual_question(
        [
            {"role": "user", "content": "When will Juniper shipments arrive?"},
            {"role": "user", "content": current},
        ]
    )
    ranked = focus_followup(distractors + [target], current, contextual, None)
    assert ranked[0] == target
    assert sorted(h["passage_id"] for h in ranked) == sorted(
        h["passage_id"] for h in distractors + [target]
    )
    from pao.retrieval import build_packet

    packet = build_packet(contextual, ranked, Base.context.interactive, max_passages=4)
    assert target["passage_id"] in {h["passage_id"] for h in packet.citations}
    assert "one item" in packet.prompt and "Current question:" in packet.prompt


def test_self_contained_semantic_ranks_are_not_replaced_by_word_overlap():
    original = make_hits(count=3)
    assert (
        focus_followup(original, "When will the bill settle?", "When will the bill settle?", None)
        is original
    )


def test_generic_group_date_query_clarifies_distinct_subjects_before_model_choice():
    stoppers = make_hits(body="Fictional Juniper stoppers arrive 2027-05-01.")[0]
    vials = make_hits(count=2, body="Fictional Juniper vials arrive 2027-05-12.")[1]
    stoppers["email_metadata"] = metadata_for(stoppers, subject="Synthetic Juniper stoppers")
    vials["email_metadata"] = metadata_for(vials, subject="Synthetic Juniper vials")
    assert "?" in date_ambiguity(
        "When will the fictional Juniper packaging arrive?", [stoppers, vials]
    )
    assert date_ambiguity("When will the Juniper vials arrive?", [stoppers, vials]) is None


def test_date_signal_does_not_treat_long_quoted_chains_as_component_facts():
    one = make_hits(body="Fictional Juniper vials arrive 2027-05-01; earlier quote 2027-04-20.")[0]
    two = make_hits(count=2, body="Fictional Juniper stoppers arrive 2027-05-12.")[1]
    for h in [one, two]:
        h["email_metadata"] = metadata_for(h)
    assert date_ambiguity("When will Juniper packaging arrive?", [one, two]) is None


def test_contextual_followup_respects_real_reader_term_budget_and_keeps_current_request():
    from pao.chat_retrieval import _expression

    prior = " ".join("searchable" + chr(97 + i) for i in range(25))
    current = "What about the vials?"
    result = contextual_question(
        [{"role": "user", "content": prior}, {"role": "user", "content": current}]
    )
    assert result.endswith(current)
    _expression(result, 8)
    _expression(result, 8, email_addresses=True)


@pytest.mark.parametrize(
    "prior", ["What is the latest email about Juniper?", "How many emails mention Juniper?"]
)
def test_followups_cannot_bypass_inherited_recency_or_exhaustive_limitations(prior):
    base = Base()
    reader = Reader(make_hits())
    p = EvidenceProvider(base, reader, lambda: None)
    reply = p.reply(
        [
            {"role": "user", "content": prior},
            {"role": "assistant", "content": "A limitation applies."},
            {"role": "user", "content": "What about the vials?"},
        ]
    )
    assert ("ordering" in reply or "counts" in reply) and not reader.searches and not base.calls


def test_trimming_search_context_never_trims_away_an_inherited_limitation():
    prior = " ".join("searchable" + chr(97 + i) for i in range(25)) + " latest email"
    base = Base()
    reader = Reader(make_hits())
    p = EvidenceProvider(base, reader, lambda: None)
    result = p.reply(
        [{"role": "user", "content": prior}, {"role": "user", "content": "What about the vials?"}]
    )
    assert "ordering" in result and not reader.searches and not base.calls
