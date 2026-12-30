"""Synthetic document locations, no real mail, credentials or external calls."""

import hashlib
from uuid import uuid4

import pytest
import test_email_metadata_integration as fixtures

from pao.chat_evidence import UNAVAILABLE, EvidenceProvider
from pao.document_lookup import DocumentLookup, _matches, document_query
from pao.local_documents import IndexPin, Section, build, read_index

metadata = fixtures.metadata
database = fixtures.database
corpus = fixtures.corpus
DATA = b"synthetic invoice bytes"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.mark.parametrize(
    "question",
    [
        "Do we have the Acme invoice 101?",
        "Find the Acme invoice 101 attachment",
        "Can you show me attachments for Acme invoice 101?",
    ],
)
def test_routing_words_do_not_mask_real_filters(question):
    query = document_query(question)
    assert query
    rows = [
        ("parent", 1, SHA, "Acme Invoice 101.pdf"),
        ("other", 2, "b" * 64, "Acme Invoice 102.pdf"),
    ]
    assert [r[2] for r in _matches(rows, {}, query)] == [SHA]


@pytest.mark.parametrize(
    "query,expected",
    [
        ("Find the Acme Excel file", ["xls", "xlsx"]),
        ("Find the Acme Word document", ["doc", "docx"]),
        ("Find the Acme XLS file", ["xls"]),
        ("Find Acme CSV", ["csv"]),
    ],
)
def test_application_aliases_and_exact_extensions(query, expected):
    rows = [
        ("p", 1, str(i), "Acme." + ext)
        for i, ext in enumerate(("xls", "xlsx", "doc", "docx", "csv", "pdf"))
    ]
    assert [r[3] for r in _matches(rows, {}, document_query(query))] == [
        "Acme." + ext for ext in expected
    ]


def test_file_routing_and_distinct_revisions():
    assert document_query("What was the invoice amount?") is None
    assert document_query("Find an email about an invoice") is None
    assert document_query("Where is the latest invoice?") is None
    assert document_query("/file ACME") == "acme"
    rows = [
        ("parent", 1, SHA, "PO 101.xlsx"),
        ("other", 2, SHA, "PO 101.xlsx"),
        ("other", 3, "b" * 64, "PO 101 revised.docx"),
        ("other", 4, "c" * 64, "PO 101.stl"),
    ]
    assert len(_matches(rows, {}, "Where is the purchase order 101?")) == 2
    assert not _matches(rows, {}, "Purchase order 10")
    assert not _matches(rows, {}, "show me the files")


@pytest.mark.integration
@pytest.mark.parametrize(
    "corpus",
    [{"first": {"attachments": {"bill.pdf": DATA}}, "second": {"attachments": {"copy.pdf": DATA}}}],
    indirect=True,
)
def test_content_only_match_is_local_verified_and_revocable(corpus, tmp_path):
    image = "sha256:" + "a" * 64
    calls = []

    def parse(data, extension, parser_image):
        calls.append((data, extension, parser_image))
        return (
            Section(location="Page 2", text="Acme invoice 101 for 750mL glass bottles", ocr=True),
        )

    index, counts = build(corpus.reader, image, parser=parse)
    assert calls == [(DATA, ".pdf", image)] and counts["indexed"] == 1
    raw = index.model_dump_json().encode()
    path = tmp_path / "index.json"
    path.write_bytes(raw)
    path.chmod(0o600)
    pin = IndexPin(path=str(path), sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="scope"):
        read_index(pin, uuid4())
    _, repeat = build(corpus.reader, image, previous=index, parser=parse)
    assert repeat["reused"] == 1 and len(calls) == 1
    lookup = DocumentLookup(corpus.reader, pin)
    provider = EvidenceProvider(object(), object(), lambda: None, documents=lookup)
    request = [{"role": "user", "content": "Where is the Acme invoice 101?"}]
    answer = provider.reply(request)
    assert answer.count("Page 2") == 1 and "OCR" in answer
    assert "trello" not in answer.lower() and "https://" not in answer
    assert "Page 2" in provider.reply([{"role": "user", "content": "/file raw glass 750 ml"}])
    assert provider.authorize_delivery(provider.reply(request))
    path.write_bytes(b"{}")
    assert not provider.authorize_delivery(answer)
    assert provider.reply(request) == UNAVAILABLE
    path.write_bytes(raw)
    for (mid, name), path in corpus.mail.paths.items():
        if name.startswith("attachment-"):
            path.write_bytes(b"X" * len(DATA))
    assert provider.reply(request) == UNAVAILABLE


@pytest.mark.integration
@pytest.mark.parametrize(
    "corpus", [{"first": {"attachments": {"Acme Invoice 101.pdf": DATA}}}], indirect=True
)
def test_archive_only_lookup_and_changed_checkpoint(metadata):
    from pao.schema import connect

    corpus, _, _ = metadata
    lookup = DocumentLookup(corpus.reader, None)
    provider = EvidenceProvider(object(), object(), lambda: None, documents=lookup)
    answer = provider.reply([{"role": "user", "content": "/file Acme invoice"}])
    assert "Acme Invoice 101.pdf" in answer and "https://" not in answer
    assert "Subject: Synthetic subject" in answer and "2027-01-01" in answer
    assert provider.authorize_delivery(answer)
    with connect(corpus.dsn) as c:
        c.execute(
            "UPDATE pao_rag.scopes SET ready_view_id=NULL WHERE scope_id=%s", (corpus.mail.scope,)
        )
    assert not provider.authorize_delivery(answer)


@pytest.mark.integration
@pytest.mark.parametrize(
    "corpus",
    [
        {
            "first": {"attachments": {"first.pdf": b"corrupt", "tiny.png": b"logo"}},
            "second": {"attachments": {"second.docx": b"office"}},
        }
    ],
    indirect=True,
)
def test_unreadable_first_batch_does_not_starve_later_documents(corpus):
    def fail(data, suffix, image):
        raise ValueError("unreadable")

    image = "sha256:" + "b" * 64
    first, stats = build(corpus.reader, image, parser=fail, limit=1)
    assert stats["unreadable"] == stats["pending"] == stats["decorative_or_small"] == 1
    later, stats = build(
        corpus.reader,
        image,
        parser=lambda *_: (Section(location="Text", text="sample", ocr=False),),
        previous=first,
        limit=1,
    )
    assert stats["indexed"] == stats["previously_skipped"] == 1
    assert not set(first.skipped) & set(later.records)
    with pytest.raises(ValueError, match="cache_binding"):
        build(corpus.reader, "sha256:" + "d" * 64, previous=later, parser=fail)
