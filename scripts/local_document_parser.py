"""One untrusted original on stdin, bounded JSON on stdout. Run only inside the parser image."""

import io
import json
import re
import subprocess
import sys
from pathlib import Path


def tool(*args, data=None):
    return subprocess.run(
        args,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=True,
    ).stdout


def ocr(data):
    # Never give Tesseract an arbitrary file list, URL or original filename.
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise ValueError("not_image")
    return tool("tesseract", "stdin", "stdout", "-l", "eng", data=data).decode()


def rows(sheet, values):
    for number, row in enumerate(values, 1):
        if number > 20000 or len(row) > 512:
            raise ValueError("sheet_limit")
        if any(v is not None and str(v).strip() for v in row):
            yield (
                f"Sheet {sheet} row {number}",
                " | ".join("" if v is None else str(v) for v in row),
                False,
            )


def sections(data, suffix):
    if suffix == ".pdf":
        source = Path("/tmp/source.pdf")
        source.write_bytes(data)
        info = tool("pdfinfo", str(source))
        pages = int(re.search(rb"(?m)^Pages:\s+(\d+)", info)[1])
        if not 1 <= pages <= 32 or re.search(rb"Encrypted:\s+yes", info):
            raise ValueError("pdf_limit")
        for n in range(1, pages + 1):
            bounds = ("-f", str(n), "-l", str(n))
            text = tool("pdftotext", *bounds, "-layout", str(source), "-").decode()
            scanned = not text.strip()
            if scanned:
                image = tool(
                    "pdftoppm", *bounds, "-singlefile", "-scale-to", "2400", "-png", str(source)
                )
                text = ocr(image)
            yield f"Page {n}", text, scanned
    elif suffix in {".png", ".jpg", ".jpeg"}:
        yield "Image", ocr(data), True
    elif suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True, keep_links=False
        )
        for sheet in book.worksheets:
            yield from rows(sheet.title, sheet.values)
    elif suffix == ".xls":
        import xlrd

        for sheet in xlrd.open_workbook(file_contents=data, on_demand=True).sheets():
            yield from rows(sheet.name, (sheet.row_values(i) for i in range(sheet.nrows)))
    elif suffix == ".docx":
        import docx

        doc = docx.Document(io.BytesIO(data))
        for n, p in enumerate(doc.paragraphs, 1):
            if p.text.strip():
                yield f"Paragraph {n}", p.text, False
        for n, table in enumerate(doc.tables, 1):
            for i, row in enumerate(table.rows, 1):
                yield f"Table {n} row {i}", " | ".join(cell.text for cell in row.cells), False
    elif suffix == ".doc":
        source = Path("/tmp/source.doc")
        source.write_bytes(data)
        yield "Document", tool("antiword", str(source)).decode(), False
    elif suffix in {".csv", ".tsv", ".txt"}:
        yield "Text", data.decode("utf-8-sig"), False
    else:
        raise ValueError("unsupported")


def main():
    data = sys.stdin.buffer.read(16 * 1024**2 + 1)
    if not data or len(data) > 16 * 1024**2:
        raise ValueError("input_limit")
    parts = []
    length = 0
    for loc, text, scanned in sections(data, sys.argv[1]):
        text = " ".join(text.split())
        length += len(text.encode())
        if length > 512 * 1024 or len(parts) >= 4000:
            raise ValueError("output_limit")
        parts.append({"location": loc, "text": text, "ocr": scanned})
    output = json.dumps(parts, ensure_ascii=False).encode()
    if len(output) > 1024**2:
        raise ValueError("output_limit")
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 -- fixed exit status only
        # Parser exceptions can include private filenames and document fragments.
        raise SystemExit(1) from None
