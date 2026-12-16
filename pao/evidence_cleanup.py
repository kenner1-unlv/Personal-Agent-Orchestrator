"""Conservative derived email evidence. Never modifies originals or asserts business facts.

Only independently supplied exact evidence permits quote/signature deduplication. Every input
character belongs to an audited span; unknown/edited/ambiguous material stays in the body.
Header/signature material remains searchable metadata; duplicate quotations remain resolvable
supporting evidence, not discarded claims. No parser/model/network/filesystem side effects.
"""

import hashlib
import re
from bisect import bisect_left
from typing import Annotated, Literal

from pydantic import Field, model_validator

from pao.export_gate import Digest, ExportContract

VERSION = "canonical-email-v1"
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_REFERENCE_BYTES = 8 * 1024 * 1024
MAX_LINES = 20000
MAX_MATCH_BYTES = 32 * 1024 * 1024
HEADER_NAMES = {
    "from",
    "to",
    "cc",
    "bcc",
    "date",
    "sent",
    "subject",
    "message-id",
    "in-reply-to",
    "references",
    "reply-to",
}
BUSINESS_SIGNATURE = re.compile(
    r"[$€£%]|\b(?:USD|EUR|GBP|price|cost|quantity|qty|invoice|PO|SKU|BOM|payment|terms|"
    r"confirm(?:ed)?|deliver(?:y)?|effective|freight|duty|commit(?:ment)?|cancel(?:led)?|"
    r"lead\s*time|dispatch|schedul(?:e|ed)|waiv(?:e|ed)|demurrage|arriv(?:e|al)|"
    r"warehouse|requir(?:e|es)|pallets?|cases?|units?|kg|lbs?|order|shipping|shipment|"
    r"production|approv(?:e|ed|al)|reject(?:ed)?|pending)\b",
    re.IGNORECASE,
)


class CleanupError(ValueError):
    """Fixed code only; never include private content in errors/logging."""


class KnownEvidence(ExportContract):
    source_id: Digest
    text: Annotated[str, Field(max_length=MAX_BODY_BYTES)]
    kind: Literal["message", "signature"] = "message"
    sender: Annotated[str, Field(max_length=1024)] = ""


class EvidenceSpan(ExportContract):
    start: int
    end: int
    kind: Literal[
        "retained",
        "header_metadata",
        "duplicate_quote",
        "duplicate_signature",
        "ambiguous_quote",
        "ambiguous_signature",
    ]
    evidence_source_id: Digest | None = None
    evidence_start: int | None = None
    evidence_end: int | None = None


class HeaderEvidence(ExportContract):
    name: str
    value: str
    start: int
    end: int


class CanonicalEmail(ExportContract):
    version: Literal["canonical-email-v1"] = VERSION
    source_id: Digest
    original_sha256: Digest
    original_text: Annotated[str, Field(max_length=MAX_BODY_BYTES)]
    spans: Annotated[tuple[EvidenceSpan, ...], Field(max_length=MAX_LINES)]
    headers: Annotated[tuple[HeaderEvidence, ...], Field(max_length=MAX_LINES)]
    supporting_evidence: Annotated[tuple[KnownEvidence, ...], Field(max_length=64)]

    @model_validator(mode="after")
    def audited_original(self):
        _bounded(self.original_text, MAX_BODY_BYTES)
        if hashlib.sha256(self.original_text.encode()).hexdigest() != self.original_sha256:
            raise ValueError("cleanup_original_hash_mismatch")
        refs = {ref.source_id: ref for ref in self.supporting_evidence}
        if len(refs) != len(self.supporting_evidence) or self.source_id in refs:
            raise ValueError("cleanup_reference_identity_conflict")
        if sum(_bounded(ref.text, MAX_BODY_BYTES) for ref in refs.values()) > MAX_REFERENCE_BYTES:
            raise ValueError("cleanup_reference_limit")
        offset = 0
        used = set()
        for span in self.spans:
            if span.start != offset or not span.start < span.end <= len(self.original_text):
                raise ValueError("cleanup_span_coverage_invalid")
            offset = span.end
            if span.kind in {"duplicate_quote", "duplicate_signature"}:
                ref = refs.get(span.evidence_source_id)
                if (
                    ref is None
                    or span.evidence_start is None
                    or span.evidence_end is None
                    or not (0 <= span.evidence_start < span.evidence_end <= len(ref.text))
                ):
                    raise ValueError("cleanup_proof_missing")
                actual = self.original_text[span.start : span.end].splitlines()
                if span.kind == "duplicate_quote":
                    if ref.kind != "message":
                        raise ValueError("cleanup_proof_invalid")
                    if actual and all(re.match(r"^[ \t]*>", line) for line in actual):
                        actual = [re.sub(r"^[ \t]*>[ ]?", "", line, count=1) for line in actual]
                elif ref.kind != "signature":
                    raise ValueError("cleanup_proof_invalid")
                if actual != ref.text[span.evidence_start : span.evidence_end].splitlines():
                    raise ValueError("cleanup_proof_invalid")
                used.add(ref.source_id)
            elif any(
                value is not None
                for value in (span.evidence_source_id, span.evidence_start, span.evidence_end)
            ):
                raise ValueError("cleanup_unexpected_proof")
        if offset != len(self.original_text) or used != set(refs):
            raise ValueError("cleanup_span_coverage_invalid")
        for header in self.headers:
            if header.name not in HEADER_NAMES or not any(
                span.kind == "header_metadata"
                and span.start <= header.start < header.end <= span.end
                for span in self.spans
            ):
                raise ValueError("cleanup_header_provenance_invalid")
        return self

    @property
    def cleaned_text(self):
        return "".join(
            self.original_text[s.start : s.end]
            for s in self.spans
            if s.kind in {"retained", "ambiguous_quote", "ambiguous_signature"}
        )

    @property
    def search_text(self):
        # Moving headers/contact signatures is not a license to lose their facts. Quote
        # bodies are deduplicated only with supporting evidence links, not copied here again.
        metadata = "".join(
            self.original_text[s.start : s.end]
            for s in self.spans
            if s.kind in {"header_metadata", "duplicate_signature"}
        )
        return metadata + self.cleaned_text

    @property
    def fact_text(self):
        """Bounded evidence union for extraction, NOT an authoritative fact ledger.

        Consumers must follow source IDs and roles, including confirmation/negation context.
        Search/body text alone is intentionally not the complete evidence packet.
        """
        return self.search_text + "".join(
            "\n[Referenced source: " + ref.source_id + "]\n" + ref.text
            for ref in self.supporting_evidence
            if ref.kind == "message"
        )


def _bounded(text, maximum):
    if not isinstance(text, str):
        raise CleanupError("cleanup_invalid_text")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError:
        raise CleanupError("cleanup_invalid_encoding") from None
    if size > maximum or len(text.splitlines()) > MAX_LINES:
        raise CleanupError("cleanup_input_limit")
    return size


def _prepare_reference(reference):
    lines = reference.text.splitlines(keepends=True)
    normalized_starts, original_starts = [], [0]
    normalized_offset = 0
    for line in lines:
        normalized_starts.append(normalized_offset)
        normalized_offset += len(line.rstrip("\r\n")) + 1
        original_starts.append(original_starts[-1] + len(line))
    return "\n".join(line.rstrip("\r\n") for line in lines), normalized_starts, original_starts


def _reference_matches(block, prepared):
    """Match whole lines only; newline normalization never changes amounts/words/spacing."""
    normalized, starts, offsets = prepared
    needle = "\n".join(block)
    position = normalized.find(needle)
    matches = []
    while position >= 0:
        end = position + len(needle)
        if (position == 0 or normalized[position - 1] == "\n") and (
            end == len(normalized) or normalized[end] == "\n"
        ):
            first = bisect_left(starts, position)
            matches.append((offsets[first], offsets[first + len(block)]))
            if len(matches) == 2:
                break  # Two matches already prove ambiguity; never enumerate repetitions.
        position = normalized.find(needle, position + 1)
    return matches


def _contact_signature(text):
    """Positive narrow footer grammar, not a claim of semantic business-fact detection.

    Names/organizations and all free prose remain ambiguous regardless of capitalization.
    Even moved blocks remain original-offset-linked searchable metadata.
    """
    if BUSINESS_SIGNATURE.search(text):
        return False
    contact = False
    for line in text.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        email = re.fullmatch(
            r"(?:(?:E|Email|Mail)\s*:\s*)?[^\s@]+@[^\s@]+\.[^\s@]+", line, re.IGNORECASE
        )
        url = re.fullmatch(r"(?:https?://|www\.)[^\s]+", line, re.IGNORECASE)
        phone = re.fullmatch(
            r"(?:(?:Tel|Phone|Mobile|Fax|T|M|F)\s*[:.]?\s*)?\+?[0-9][0-9 ().-]*[0-9](?:\s*(?:ext|x)\.?\s*[0-9]{1,6})?",
            line,
            re.IGNORECASE,
        )
        if email or url:
            contact = True
            continue
        if (
            phone
            and 7 <= sum(char.isdigit() for char in line) <= 15
            and not re.search(r"\b[0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}\b", line)
        ):
            contact = True
            continue
        return False
    return contact


def derive_email(
    source_id: str, body: str, *, sender: str = "", known_sources=()
) -> CanonicalEmail:
    _bounded(body, MAX_BODY_BYTES)
    if not isinstance(sender, str) or len(sender) > 1024:
        raise CleanupError("cleanup_sender_invalid")
    if not isinstance(known_sources, (list, tuple)) or len(known_sources) > 64:
        raise CleanupError("cleanup_reference_limit")
    references, total = {}, 0
    for value in known_sources:
        if not isinstance(value, KnownEvidence):
            raise CleanupError("cleanup_reference_invalid")
        ref = KnownEvidence.model_validate_json(value.model_dump_json())
        total += _bounded(ref.text, MAX_BODY_BYTES)
        if total > MAX_REFERENCE_BYTES:
            raise CleanupError("cleanup_reference_limit")
        if ref.source_id == source_id or ref.source_id in references:
            raise CleanupError("cleanup_reference_identity_conflict")
        references[ref.source_id] = ref
    prepared = {
        key: _prepare_reference(ref) for key, ref in references.items() if ref.kind == "message"
    }
    match_cache, match_bytes = {}, 0

    def find_matches(block):
        nonlocal match_bytes
        key = tuple(block)
        if key in match_cache:
            return match_cache[key]
        matches = []
        for source, value in prepared.items():
            # Bound total distinct-block scans in addition to individual input limits.
            match_bytes += len(value[0].encode("utf-8"))
            if match_bytes > MAX_MATCH_BYTES:
                raise CleanupError("cleanup_matching_limit")
            matches.extend((references[source], span) for span in _reference_matches(block, value))
            if len(matches) >= 2:
                break
        match_cache[key] = matches
        return matches

    lines = body.splitlines(keepends=True)
    starts, offset = [], 0
    for line in lines:
        starts.append(offset)
        offset += len(line)
    labels = [("retained", None, None, None)] * len(lines)
    headers = []
    # Only a contiguous top envelope with From/To/Subject/Date is recognized. Embedded
    # forwarded headers/isolated `Date:` facts are ordinary body evidence, never heuristically cut.
    header_rows = []
    for i, line in enumerate(lines):
        match = re.fullmatch(r"([A-Za-z][A-Za-z0-9-]*):[ \t]*(.*)", line.rstrip("\r\n"))
        if match and match[1].lower() in HEADER_NAMES:
            header_rows.append([match[1].lower(), match[2], i, i])
        elif line[:1] in {" ", "\t"} and header_rows:
            header_rows[-1][1] += "\n" + line.rstrip("\r\n")
            header_rows[-1][3] = i
        else:
            break
    names = {row[0] for row in header_rows}
    header_end = header_rows[-1][3] + 1 if header_rows else 0
    if (
        {"from", "to", "subject"} <= names
        and names & {"date", "sent"}
        and (header_end == len(lines) or not lines[header_end].strip())
    ):
        for name, value, first, last in header_rows:
            headers.append(
                HeaderEvidence(
                    name=name, value=value, start=starts[first], end=starts[last] + len(lines[last])
                )
            )
            for i in range(first, last + 1):
                labels[i] = ("header_metadata", None, None, None)
    used = set()
    i = 0
    while i < len(lines):
        if labels[i][0] != "retained" or not re.match(r"^[ \t]*>", lines[i]):
            i += 1
            continue
        end = i
        while (
            end < len(lines) and labels[end][0] == "retained" and re.match(r"^[ \t]*>", lines[end])
        ):
            end += 1
        block = [re.sub(r"^[ \t]*>[ ]?", "", line.rstrip("\r\n"), count=1) for line in lines[i:end]]
        matches = []
        if sum(bool(line.strip()) for line in block) >= 2 and len("\n".join(block)) >= 80:
            matches = find_matches(block)
        if len(matches) == 1:
            ref, (start, finish) = matches[0]
            used.add(ref.source_id)
            kind = ("duplicate_quote", ref.source_id, start, finish)
        else:
            kind = ("ambiguous_quote", None, None, None)
        for index in range(i, end):
            labels[index] = kind
        i = end
    # Outlook/plain forwarded tails are only deduplicated after explicit boundaries and
    # an independently proven exact tail. Keep the boundary itself (sender/date context).
    for i, line in enumerate(lines):
        if labels[i][0] != "retained" or not re.fullmatch(
            r"(?:-{2,}\s*Original Message\s*-{2,}|On .{1,512} wrote:)",
            line.rstrip("\r\n"),
            re.IGNORECASE,
        ):
            continue
        first = i + 1
        while first < len(lines) and not lines[first].strip():
            first += 1
        if first == len(lines) or any(label[0] != "retained" for label in labels[first:]):
            continue
        block = [item.rstrip("\r\n") for item in lines[first:]]
        matches = []
        if sum(bool(item.strip()) for item in block) >= 2 and len("\n".join(block)) >= 80:
            matches = find_matches(block)
        if len(matches) == 1:
            ref, (start, finish) = matches[0]
            used.add(ref.source_id)
            kind = ("duplicate_quote", ref.source_id, start, finish)
        else:
            kind = ("ambiguous_quote", None, None, None)
        for index in range(first, len(lines)):
            labels[index] = kind
        break
    for i, line in enumerate(lines):
        if labels[i][0] != "retained" or line.rstrip("\r\n") != "-- ":
            continue
        tail = body[starts[i] :]
        matches = [
            ref
            for ref in references.values()
            if ref.kind == "signature"
            and ref.sender == sender
            and bool(sender)
            and ref.text.splitlines() == tail.splitlines()
        ]
        if len(matches) == 1 and _contact_signature(tail):
            ref = matches[0]
            used.add(ref.source_id)
            kind = ("duplicate_signature", ref.source_id, 0, len(ref.text))
        else:
            kind = ("ambiguous_signature", None, None, None)
        for index in range(i, len(lines)):
            if labels[index][0] == "retained":
                labels[index] = kind
        break
    spans = []
    for index, (kind, evidence, start, end) in enumerate(labels):
        first, last = starts[index], starts[index] + len(lines[index])
        if spans and (
            spans[-1].kind,
            spans[-1].evidence_source_id,
            spans[-1].evidence_start,
            spans[-1].evidence_end,
        ) == (kind, evidence, start, end):
            spans[-1] = spans[-1].model_copy(update={"end": last})
        else:
            spans.append(
                EvidenceSpan(
                    start=first,
                    end=last,
                    kind=kind,
                    evidence_source_id=evidence,
                    evidence_start=start,
                    evidence_end=end,
                )
            )
    return CanonicalEmail(
        source_id=source_id,
        original_sha256=hashlib.sha256(body.encode()).hexdigest(),
        original_text=body,
        spans=tuple(spans),
        headers=tuple(headers),
        supporting_evidence=tuple(references[key] for key in sorted(used)),
    )
