"""Synthetic Telegram UTF-16 budget regressions; no model/transport calls."""

import hashlib
import json

import pytest

from pao.chat_evidence import EvidenceProvider
from pao.email_citations import (
    CONFLICT_PREFIX,
    FOOTER_BUDGET,
    MAX_ANSWER_UNITS,
    SOURCE_PREFIX,
    render_sources,
    units,
)
from pao.knowledge import Source
from pao.passage_store import passage_id, split_passages
from tests.test_chat_evidence import Base, Reader, make_hits
from tests.test_email_metadata_packet import metadata_for


@pytest.mark.parametrize("count", [3, 4])
def test_long_subjects_and_max_answer_remain_deliverable_with_complete_prompt_metadata(count):
    hits = make_hits(count=count)
    meta = {
        h["message_id"]: metadata_for(
            h,
            sender="R" * 512,
            subject="s" * 1000,
            received="2027-05-01T12:00:00.123456789Z",
            sent="2027-05-01T11:00:00.123456789Z",
        )
        for h in hits
    }
    reader = Reader(hits)
    reader.metadata_enabled = True
    reader.metadata_for_hits = lambda *a: meta
    base = Base()
    base.answer = json.dumps(
        {
            "status": "conflict",
            "answer": "a" * MAX_ANSWER_UNITS,
            "citations": ["C" + str(i + 1) for i in range(count)],
        }
    )
    provider = EvidenceProvider(base, reader, lambda: None)
    answer = provider.reply([{"role": "user", "content": "Who confirmed the schedule?"}])
    assert answer.startswith(CONFLICT_PREFIX + "a" * MAX_ANSWER_UNITS)
    assert units(answer) <= 3500 and "[truncated]" in answer
    for h in hits:
        assert h["message_id"] in answer and h["body_sha256"] in answer
        assert meta[h["message_id"]]["source"]["sha256"] in answer
    prompt = base.calls[0][-1]["content"]
    assert "s" * 1000 in prompt and "R" * 512 in prompt
    assert "2027-05-01T12:00:00.123456789+00:00" in answer


def test_four_unicode_parents_preserve_hashes_times_and_utf16_bound():
    hits = make_hits(count=4)
    for h in hits:
        source = Source.model_validate_json(json.dumps(h["source"])).model_copy(
            update={
                "size": 4 * 1024 * 1024,
                "sha256": hashlib.sha256(b"x" * (4 * 1024 * 1024)).hexdigest(),
            }
        )
        start, end = source.size - 1, source.size
        h.update(
            {
                "start": start,
                "end": end,
                "text": "x",
                "body_sha256": source.sha256,
                "source": source.model_dump(mode="json"),
                "passage_id": passage_id(
                    h["message_id"], source.sha256, start, end, "x", source=source
                ),
            }
        )
        h["email_metadata"] = metadata_for(
            h,
            sender="\U0001f642" * 512,
            subject="\U0001f642" * 1000,
            received="2027-05-01T12:00:00.123456789Z",
            sent="2027-05-01T11:00:00.123456789Z",
        )
    footer = render_sources(hits)
    assert units(footer) <= FOOTER_BUDGET and "[truncated]" in footer
    assert units(CONFLICT_PREFIX + "a" * MAX_ANSWER_UNITS + SOURCE_PREFIX + footer) <= 3500
    assert "\ufffd" not in footer
    for h in hits:
        assert h["email_metadata"]["source"]["sha256"] in footer


def test_repeated_passages_deduplicate_parent_metadata_but_keep_every_range():
    whole = make_hits(body="Synthetic sentence. " * 30)[0]
    source = Source.model_validate_json(json.dumps(whole["source"]))
    hits = split_passages(whole["message_id"], whole["text"], source, chars=160, overlap=0)[:4]
    meta = metadata_for(whole, subject="s" * 1000)
    hits = [h | {"email_metadata": meta} for h in hits]
    footer = render_sources(hits)
    assert footer.count("Sender:") == 1 and footer.count("Subject:") == 1
    assert footer.count("metadata " + meta["source"]["sha256"]) == 1
    for i, h in enumerate(hits, 1):
        assert f"[{i}] M1 chars {h['start']}:{h['end']}" in footer


def test_deduplication_rejects_conflicting_metadata_for_same_parent():
    whole = make_hits(body="Synthetic sentence. " * 30)[0]
    source = Source.model_validate_json(json.dumps(whole["source"]))
    hits = split_passages(whole["message_id"], whole["text"], source, chars=160, overlap=0)[:2]
    hits = [
        h | {"email_metadata": metadata_for(h, sender=name)}
        for h, name in zip(hits, ["Riley", "Morgan"], strict=True)
    ]
    with pytest.raises(ValueError, match="email_citation_parent_conflict"):
        render_sources(hits)


def test_existing_body_only_unicode_answer_limit_remains_compatible():
    hits = make_hits()
    base = Base()
    base.answer = json.dumps(
        {"status": "answered", "answer": "\U0001f642" * 1300, "citations": ["C1"]},
        ensure_ascii=False,
    )
    provider = EvidenceProvider(base, Reader(hits), lambda: None)
    reply = provider.reply([{"role": "user", "content": "What was agreed?"}])
    assert reply.startswith("\U0001f642" * 1300) and units(reply) <= 3500
