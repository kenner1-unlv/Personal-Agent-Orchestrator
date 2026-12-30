"""Synthetic, scope-bound material searches. No document text or vendor data."""

from types import SimpleNamespace

import pytest
import test_email_metadata_integration as fixtures

from pao.document_lookup import DocumentLookup, _matches, document_query
from pao.local_documents import Section

database = fixtures.database
corpus = fixtures.corpus
metadata = fixtures.metadata


def names(query, filenames, **kwargs):
    rows = [(str(i), 1, str(i), name) for i, name in enumerate(filenames)]
    return [row[3] for row in _matches(rows, kwargs.pop("records", {}), query, **kwargs)]


def test_rank_by_material_without_erasing_size_or_reference():
    files = [
        "Bottles 750ml 101.pdf",
        "Raw Glass 750ml 101.xlsx",
        "Glass 750 ml 101.pdf",
        "Bottle labels 750ml 101.pdf",
        "Glass 1L 101.pdf",
        "Plastic bottles 750ml 101.pdf",
        "Glass 750 ml 1010.pdf",
        "Glass bottle corks 750ml 101.pdf",
    ]
    assert names("Find the raw glass 750 ml 101", files) == [files[1], files[2], files[0]]
    assert names("bottles", ["Glass.pdf"]) == ["Glass.pdf"]
    assert names("raw glass no labels no box", ["Bottle labels.pdf", "Bottles.pdf"]) == [
        "Bottles.pdf"
    ]
    assert names("unlabeled bottles", ["Glass without labels.pdf", "Cartons.pdf"]) == [
        "Glass without labels.pdf"
    ]
    assert names("raw glass 1.75 L", ["BTL_1.75L.pdf", "Glass_75L_1.pdf"]) == ["BTL_1.75L.pdf"]
    assert names("closures", ["Corks.pdf", "Caps.xlsx", "Labels.pdf"]) == ["Corks.pdf", "Caps.xlsx"]
    assert names("cartons", ["Boxes.pdf", "Corks.xlsx"]) == ["Boxes.pdf"]
    assert names("bottle labels", files) == [files[3]]
    assert document_query("Show me raw glass") == "show me raw glass"
    assert document_query("What did they say about raw glass?") is None


def test_units_are_contextual_and_never_a_global_alias():
    files = ["Units.pdf", "Units.xls", "Units.docx", "Units.csv", "Units labels.pdf"]
    records = {"0": (Section(location="Page 1", text="Unit quote", ocr=False),)}
    metadata = {
        str(i): SimpleNamespace(sender_address=sender, subject=subject, sender_text=None)
        for i, sender, subject in [
            (0, "second@example.test", "Quote"),
            (1, "vendor@example.test", "Quote"),
            (2, None, "750ml bottles"),
            (3, "notvendor@example.test", "Units"),
            (4, "vendor@example.test", "Labels"),
        ]
    }
    assert names("glass", files, metadata=metadata, records=records) == [files[2]]
    assert names(
        "raw glass",
        files,
        metadata=metadata,
        records=records,
        bottle_suppliers=("second@example.test", "vendor@example.test"),
    ) == [files[2], files[0], files[1]]
    assert not names("glass", ["Units.pdf"], bottle_suppliers=("unknown",))


@pytest.mark.integration
@pytest.mark.parametrize(
    "corpus",
    [
        {
            "first": {
                "subject": "Quote for 750 mL units",
                "attachments": {"Invoice 101.pdf": b"sample"},
            }
        }
    ],
    indirect=True,
)
def test_material_matches_verified_sender_and_subject(metadata):
    data, _, _ = metadata
    query = "Where is the raw glass invoice 750ml?"
    _, miss = DocumentLookup(data.reader, None).find(query)
    assert "No matching" in miss
    lookup = DocumentLookup(data.reader, None, ("riley@example.test",))
    _, answer = lookup.find(query)
    assert "Invoice 101.pdf" in answer and "Possible match" in answer
    assert "packing are not verified" in answer
