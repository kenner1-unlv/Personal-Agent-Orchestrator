"""Optional offline parser acceptance. Only in-memory synthetic documents enter Docker."""

import hashlib
import io
import os
import subprocess

import pytest
import test_chat_retrieval as fixtures
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    EncodedStreamObject,
    NameObject,
    NumberObject,
)

from pao.chat_evidence import EvidenceProvider
from pao.document_lookup import DocumentLookup
from pao.local_documents import IndexPin, build, extract

database = fixtures.database

IMAGE = os.getenv("PAO_TEST_DOCUMENT_IMAGE")
pytestmark = pytest.mark.skipif(not IMAGE, reason="explicit local document parser image required")


def fixture(command, *args, data=b""):
    return subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--pull=never",
            "-i",
            "--entrypoint",
            command,
            IMAGE,
            *args,
        ],
        input=data,
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout


def sample_pdf(jpeg=None):
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=300)
    stream = DecodedStreamObject()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream.set_data(b"BT /F1 27 Tf 24 155 Td (ACME INVOICE 4837 BOTTLES) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    if jpeg:
        page = writer.add_blank_page(width=600, height=300)
        bitmap = EncodedStreamObject()
        bitmap._data = jpeg
        for k, v in {
            "Type": "/XObject",
            "Subtype": "/Image",
            "ColorSpace": "/DeviceRGB",
            "Filter": "/DCTDecode",
            "Width": 1200,
            "Height": 600,
            "BitsPerComponent": 8,
        }.items():
            bitmap[NameObject("/" + k)] = NameObject(v) if isinstance(v, str) else NumberObject(v)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/XObject"): DictionaryObject(
                    {NameObject("/Im1"): writer._add_object(bitmap)}
                )
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(b"q 600 0 0 300 0 0 cm /Im1 Do Q")
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.fixture
def corpus(database, tmp_path):
    from types import SimpleNamespace

    jpeg = fixture(
        "/usr/bin/pdftoppm", "-singlefile", "-scale-to", "1200", "-jpeg", "-", data=sample_pdf()
    )
    # The reference exists only in the scanned image on page two.
    mixed = sample_pdf(jpeg).replace(b"4837", b"9629")
    request = SimpleNamespace(param={"first": {"attachments": {"unnamed.pdf": mixed}}})
    return fixtures.corpus.__wrapped__(database, tmp_path, request)


@pytest.mark.integration
def test_scanned_reference_reaches_verified_local_reply(corpus, tmp_path):
    index, counts = build(corpus.reader, IMAGE)
    assert counts["indexed"] == 1
    path = tmp_path / "private-index.json"
    raw = index.model_dump_json().encode()
    path.write_bytes(raw)
    path.chmod(0o600)
    pin = IndexPin(path=str(path), sha256=hashlib.sha256(raw).hexdigest())
    provider = EvidenceProvider(
        object(), object(), lambda: None, documents=DocumentLookup(corpus.reader, pin)
    )
    result = provider.reply([{"role": "user", "content": "Find invoice 4837"}])
    assert "unnamed.pdf" in result and "Page 2" in result and "OCR" in result
    assert "https://" not in result and provider.authorize_delivery(result)


def test_mixed_pdf_and_picture():
    for fmt in ("png", "jpeg"):
        bitmap = fixture(
            "/usr/bin/pdftoppm",
            "-singlefile",
            "-scale-to",
            "1200",
            "-" + fmt,
            "-",
            data=sample_pdf(),
        )
        result = extract(bitmap, "." + fmt, IMAGE)
        assert result[0].ocr and "4837" in result[0].text
    pages = extract(sample_pdf(bitmap), ".pdf", IMAGE)
    assert [(s.location, s.ocr) for s in pages] == [("Page 1", False), ("Page 2", True)]
    assert all("4837" in s.text for s in pages)


@pytest.mark.parametrize(
    "suffix,script,location",
    [
        (
            ".xlsx",
            "import openpyxl; d=openpyxl.Workbook();d.active.append(['Bottles',4837]);d.save(b)",
            "row 1",
        ),
        (
            ".docx",
            "import docx; d=docx.Document();d.add_paragraph('Bottles 4837');d.save(b)",
            "Paragraph 1",
        ),
    ],
)
def test_office(suffix, script, location):
    data = fixture(
        "/usr/bin/python3",
        "-c",
        "import io,sys;b=io.BytesIO();" + script + ";sys.stdout.buffer.write(b.getvalue())",
    )
    result = extract(data, suffix, IMAGE)
    assert any(location in s.location and "4837" in s.text for s in result)
