"""Deterministic document location, independent of model-generated answers."""

import json
import re
import time
from pathlib import Path

from pao.cleanup_trial import TrialLimits, _read_source
from pao.email_extract import _capture, assert_current_snapshot
from pao.email_metadata import MetadataBudget, normalize_marker, unique_pairs
from pao.export_store import private_root
from pao.local_documents import FORMATS, IMAGES, read_index
from pao.rag_process import _marker_links
from pao.rag_views import view_identity
from pao.schema import connect

_STOP = {
    "a",
    "an",
    "and",
    "the",
    "my",
    "our",
    "that",
    "this",
    "for",
    "from",
    "of",
    "with",
    "file",
    "files",
    "we",
    "attachment",
    "attachments",
    "document",
    "documents",
    "where",
    "is",
    "are",
    "can",
    "you",
    "find",
    "locate",
    "show",
    "me",
    "please",
    "get",
    "do",
    "have",
    "i",
    "link",
    "to",
    "on",
    "trello",
    "about",
    "related",
}
_ALIASES = {
    "invoices": "invoice",
    "inv": "invoice",
    "orders": "order",
    "bottles": "bottle",
    "btl": "bottle",
    "btls": "bottle",
    "cartons": "carton",
    "receipts": "receipt",
    "quotes": "quote",
    "specification": "spec",
    "specifications": "spec",
    "specs": "spec",
    "units": "unit",
    "labels": "label",
    "closures": "closure",
    "caps": "cap",
    "corks": "cork",
    "stoppers": "stopper",
    "boxes": "box",
    "containers": "container",
}

# Retrieval concepts, not assertions about the contents of any particular file.
_GLASS = {"glass", "bottle"}
_CLOSURES = {"closure", "cap", "stopper", "cork"}
_CARTONS = {"carton", "box"}
_OTHER = _CLOSURES | _CARTONS | {"label", "sleeve", "capsule", "plastic", "pet"}


def _concepts(terms):
    return terms & (_GLASS | _CLOSURES | _CARTONS | {"label"})


def document_query(text):
    text = text.strip().casefold()
    if text.startswith("/file "):
        return text[6:].strip()
    if re.search(
        r"\b(?:emails?|messages?|who|why|when|how much|amount|paid|latest|last|newest|most recent)\b",
        text,
    ):
        return None
    if re.match(
        r"^(?:where (?:is|are)|where's|(?:can you )?(?:find|locate|show|get)|do (?:we|you) have)\b",
        text,
    ) and (
        re.search(
            r"\b(?:files?|documents?|attachments?|invoices?|purchase orders?|po|receipts?|quotes?|specs?|packing list|bill of lading|pdf|excel|word|xlsx?|docx?|csv|tsv|txt|png|jpe?g)\b",
            text,
        )
        or _concepts(_terms(text))
    ):
        return text.replace("where's", "where is")
    return None


def _terms(text):
    text = text.casefold().replace("_", " ")
    # "Bottles without labels" is not a request for label artwork. These
    # descriptions broaden discovery only, never certify the packing state.
    if re.search(r"\b(?:glass|bottles?|btls?)\b", text):
        text = re.sub(
            r"\b(?:(?:no|without)\s+(?:labels?|box(?:es)?|cartons?)|unlabelled|unlabeled|unboxed|unpacked|bare)\b",
            "raw",
            text,
        )
    text = re.sub(
        r"\b(\d+(?:\.\d+)?)\s*(ml|l)\b",
        lambda m: m[1].replace(".", "point") + m[2],
        text,
    )
    words = re.findall(r"[^\W_]+", text)
    result = {_ALIASES.get(w, w) for w in words if w not in _STOP}
    if "po" in result or {"purchase", "order"} <= result:
        result.difference_update({"purchase", "order"})
        result.add("po")
    return result


def _label(value):
    # Untrusted names are plain labels, not links, commands or extra lines.
    return " ".join(re.sub(r"[^\w ()+-]", " ", value).split())[:160]


def _material_score(wanted, direct, subject, supplier):
    """Prefer literal file evidence, then aliases, then same-message context."""
    available = direct | subject
    if not wanted:
        return 0
    if wanted <= _GLASS and (direct & _OTHER or (not direct & _GLASS and subject & _OTHER)):
        return 0
    if wanted <= direct:
        return 5
    if wanted <= available:
        return 4
    if wanted <= _GLASS:
        # A bottle label, carton or cork is not itself glass. An explicit
        # non-glass material also beats a supplier-level hint.
        if available & {"plastic", "pet"}:
            return 0
        if direct & _GLASS:
            return 3
        if subject & _GLASS and not subject & _OTHER:
            return 2
        if supplier and "unit" in available and not available & _OTHER:
            return 1
    if wanted <= _CARTONS and available & _CARTONS:
        return 3
    if wanted == {"closure"} and available & _CLOSURES:
        return 3
    return 0


def _matches(rows, records, query, metadata=None, bottle_suppliers=(), *, deadline=None):
    wanted = _terms(query)
    if not wanted or len(wanted) > 20:
        return []
    materials = _concepts(wanted)
    # Application names select both generations of file formats. Explicit extensions
    # stay exact and cannot be satisfied by a reference in another file's body.
    formats = wanted & {ext[1:] for ext in FORMATS | IMAGES}
    qualifiers = wanted - materials - formats - {"excel", "word"}
    if materials & _GLASS:
        qualifiers.discard("raw")
    suppliers = {s.strip().casefold() for s in bottle_suppliers if s.strip()} - {"unknown"}
    found = {}
    content = {}
    for mid, ordinal, digest, name in rows:
        if deadline is not None and time.monotonic() >= deadline:
            raise ValueError("document_lookup_deadline")
        if (
            not isinstance(name, str)
            or len(name) > 256
            or Path(name).suffix.casefold() not in FORMATS | IMAGES
        ):
            continue
        suffix = Path(name).suffix.casefold()[1:]
        if (
            (formats and suffix not in formats)
            or ("excel" in wanted and suffix not in {"xls", "xlsx"})
            or ("word" in wanted and suffix not in {"doc", "docx"})
        ):
            continue
        if digest not in content:
            # Tokenize each original only once even if many messages forwarded it.
            terms = set()
            best = None
            best_count = 0
            for part in records.get(digest, ()):
                part_terms = _terms(part.text)
                terms.update(part_terms)
                count = len(part_terms & wanted)
                if materials & _GLASS and part_terms & _GLASS:
                    count += 1
                if count > best_count:
                    best_count, best = count, part
            content[digest] = terms, best
        body, best = content[digest]
        meta = metadata.get(mid) if metadata else None
        subject = _terms(meta.subject or "") if meta else set()
        sender = (meta.sender_address or "").casefold() if meta else ""
        direct = _terms(name)
        available = direct | subject
        if meta:
            available |= _terms(meta.sender_text or "")
        if not qualifiers <= available | body:
            continue
        score = _material_score(materials, direct, subject, sender in suppliers)
        if not direct & _OTHER:
            score = max(score, _material_score(materials, body, set(), sender in suppliers))
        if materials and not score:
            continue
        if "raw" in wanted and "raw" in direct | body and (direct | body) & _GLASS:
            score += 5
        rank = (score, len(wanted & direct), len(wanted & body))
        if digest not in found or rank > found[digest][0]:
            found[digest] = (rank, (mid, ordinal, digest, name, best, score))
    return [row for _, row in sorted(found.values(), key=lambda item: item[0], reverse=True)]


class DocumentLookup:
    def __init__(self, reader, pin, bottle_suppliers=()):
        self.reader = reader
        self.pin = pin
        self.bottle_suppliers = bottle_suppliers

    def check(self, snapshot):
        assert_current_snapshot(self.reader._dsn, self.reader.scope_id, snapshot)
        if self.pin:
            read_index(self.pin, self.reader.scope_id)

    def find(self, query):
        scope = self.reader.scope_id
        dsn = self.reader._dsn
        records = read_index(self.pin, scope).records if self.pin else {}
        deadline = time.monotonic() + 45
        terms = _terms(query)
        metadata = None
        if self.reader.metadata_enabled:
            # ready() already captures and validates the full manifest. Don't do it twice.
            with connect(dsn) as c:
                c.execute("SET TRANSACTION READ ONLY")
                c.execute("SET LOCAL statement_timeout='5s'")
                row = c.execute(
                    "SELECT snapshot_sha256 FROM pao_intake.folders WHERE grant_id=%s", (scope,)
                ).fetchone()
            if not row:
                raise ValueError("document_scope_unavailable")
            manifest, metadata = self.reader.metadata_store.ready(scope, row[0], deadline=deadline)
        else:
            manifest, _ = _capture(dsn, scope, max_records=50000, deadline=deadline)
        snapshot = manifest.inventory_sha256
        with connect(dsn) as c:
            c.execute("SET TRANSACTION READ ONLY")
            c.execute("SET LOCAL statement_timeout='10s'")
            rows = c.execute(
                "SELECT m.message_id,a.ordinal,a.document_id,a.link->>'original_name' "
                "FROM pao_rag.members m JOIN pao_rag.record_attachments a USING(record_sha) "
                "WHERE m.view_id=%s ORDER BY m.message_id,a.ordinal LIMIT 50001",
                (view_identity(scope, snapshot),),
            ).fetchall()
        if len(rows) > 50000:
            raise ValueError("document_lookup_limit")
        matches = _matches(rows, records, query, metadata, self.bottle_suppliers, deadline=deadline)
        budget = MetadataBudget(
            TrialLimits(max_files=6, max_input_bytes=128 * 1024**2, deadline_seconds=45), deadline
        )
        parents = {m.message_id: m for m in manifest.messages}
        root = private_root(self.reader.archive_root)
        lines = []
        for mid, ordinal, digest, name, best, score in matches[:3]:
            message = parents[mid]
            marker = next(s for s in message.sources if s.filename == "complete.json")
            raw = _read_source(root, marker, budget, keep=True, maximum=65536)
            payload = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
            links, _ = _marker_links(snapshot, message, payload)
            if not 1 <= ordinal <= len(links):
                raise ValueError("document_ordinal_invalid")
            link = links[ordinal - 1]["link"]
            if link["original_name"] != name or link["source"]["sha256"] != digest:
                raise ValueError("document_link_mismatch")
            source = next(s for s in message.sources if s.filename == link["source"]["filename"])
            _read_source(root, source, budget)
            suffix = Path(name).suffix
            label = _label(name[: -len(suffix)]) + suffix
            details = [label]
            if score == 1:
                details.append("Possible match: units from a bottle supplier.")
            if best:
                details.append(
                    "Matching text: "
                    + _label(best.location)[:80]
                    + (" (OCR; verify original)" if best.ocr else "")
                )
            if self.reader.metadata_enabled:
                meta = normalize_marker(raw, mid, marker)
                if metadata is not None and metadata.get(mid) != meta:
                    raise ValueError("document_metadata_mismatch")
                if meta.subject:
                    details.append("Subject: " + _label(meta.subject)[:96])
                if meta.sender_text:
                    details.append("From: " + _label(meta.sender_text)[:64])
                if meta.received_utc:
                    details.append("Email received " + meta.received_utc[:10] + " UTC")
            details.append("Source: local email archive")
            lines.append("\n".join(details))
        budget.check()
        self.check(snapshot)
        if not lines:
            return (
                snapshot,
                "No matching file in the local email index. Some attachments may not be readable yet.",
            )
        if len(matches) > 3:
            lines.append(f"Showing 3 of {len(matches)} matches. Narrow by supplier or reference.")
        if "raw" in terms and terms & _GLASS:
            lines.append("Bottle matches only. Labeling and packing are not verified.")
        return snapshot, "\n\n".join(lines)
