"""Bounded deterministic source display; full evidence is retained in the model packet."""

import json

from pao.email_metadata import EmailMetadata
from pao.retrieval import _hit

MAX_REPLY_UNITS = 3500
MAX_ANSWER_UNITS = 1800
CONFLICT_PREFIX = "Conflicting evidence: "
SOURCE_PREFIX = "\n\nSources:\n"


def units(text):
    return len(text.encode("utf-16-le")) // 2


FOOTER_BUDGET = MAX_REPLY_UNITS - MAX_ANSWER_UNITS - units(CONFLICT_PREFIX + SOURCE_PREFIX)


def _preview(value, maximum):
    if value is None:
        return "unknown"
    if units(value) > maximum:
        value = (
            value.encode("utf-16-le")[: maximum * 2].decode("utf-16-le", errors="ignore")
            + "… [truncated]"
        )
    # Quotes/escapes prevent source text from impersonating a footer line.
    return json.dumps(value, ensure_ascii=False)


def render_sources(sources, *, max_units=FOOTER_BUDGET):
    if (
        not isinstance(sources, (tuple, list))
        or not 1 <= len(sources) <= 4
        or type(max_units) is not int
        or not 1 <= max_units <= MAX_REPLY_UNITS
    ):
        raise ValueError("email_citation_input_invalid")
    cores = [_hit(item) for item in sources]
    if not any("email_metadata" in item for item in sources):
        result = "\n".join(
            f"[{index}] email {item['message_id']}; body {item['body_sha256']}; chars {item['start']}:{item['end']}"
            for index, item in enumerate(cores, 1)
        )
        if units(result) > max_units:
            raise ValueError("email_citation_budget")
        return result

    parents, references = {}, []
    for index, (core, item) in enumerate(zip(cores, sources, strict=True), 1):
        meta = EmailMetadata.model_validate_json(json.dumps(item.get("email_metadata")))
        if meta.message_id != core["message_id"]:
            raise ValueError("email_citation_parent_invalid")
        value = (core["body_sha256"], meta)
        if meta.message_id in parents:
            label, previous = parents[meta.message_id]
            if previous != value:
                raise ValueError("email_citation_parent_conflict")
        else:
            label = "M" + str(len(parents) + 1)
            parents[meta.message_id] = (label, value)
        references.append(f"[{index}] {label} chars {core['start']}:{core['end']}")

    def render(maximum):
        headers = []
        for mid, (label, (body_sha, meta)) in parents.items():
            headers.append(
                f"[{label}] email {mid}; body {body_sha}; metadata {meta.source.sha256}\n"
                f"Sender: {_preview(meta.sender_text, maximum)}; Subject: {_preview(meta.subject, maximum)}; "
                f"Received UTC: {meta.received_utc or 'unknown'}; Sent UTC: {meta.sent_utc or 'unknown'}"
            )
        return "\n".join(headers + references)

    result = render(2048)
    if units(result) <= max_units:
        return result
    # All hashes, ranges and known timestamps are kept. Only DISPLAY previews shrink;
    # the full original-bound metadata remains unchanged in the inference packet.
    result = render(0)
    if units(result) > max_units:
        raise ValueError("email_citation_budget")
    low, high = 0, 2048
    while low <= high:
        middle = (low + high) // 2
        proposed = render(middle)
        if units(proposed) <= max_units:
            result, low = proposed, middle + 1
        else:
            high = middle - 1
    return result
