"""Separate natural owner display from bounded, private recorded provenance."""

import json
import re
import unicodedata
from dataclasses import dataclass

from pao.email_citations import CONFLICT_PREFIX, SOURCE_PREFIX, units

HASH = r"[a-f0-9]{64}"
_SOURCE_REQUEST = re.compile(
    r"(?:/sources?|sources?|show(?: me)? (?:the |your )?sources?|"
    r"(?:can|could) you (?:show|give) me (?:the |your )?sources?|"
    r"(?:can|could) I see (?:the |your )?sources?|"
    r"where did you get (?:that|this)(?: from)?|where did (?:that|this) come from|"
    r"what(?:'s| is) (?:the |your )?source|which email was that(?: from)?)\s*[?!.]*",
    re.IGNORECASE,
)


def source_request(question):
    return isinstance(question, str) and bool(_SOURCE_REQUEST.fullmatch(question.strip()))


@dataclass(frozen=True)
class SourceReference:
    message_id: str
    body_sha256: str
    metadata_sha256: str | None
    start: int
    end: int


def references(reply):
    if not isinstance(reply, str) or len(reply) > 3500:
        raise ValueError("source_reference_invalid")
    _answer, separator, footer = reply.rpartition(SOURCE_PREFIX)
    if not separator:
        return ()
    parents, result, indices = {}, [], []
    for line in footer.splitlines():
        parent = re.fullmatch(
            r"\[(M[1-4])\] email (" + HASH + r"); body (" + HASH + r"); metadata (" + HASH + r")",
            line,
        )
        if parent:
            if parent[1] in parents:
                raise ValueError("source_reference_duplicate")
            parents[parent[1]] = (parent[2], parent[3], parent[4])
            continue
        modern = re.fullmatch(r"\[([1-4])\] (M[1-4]) chars (\d{1,7}):(\d{1,7})", line)
        legacy = re.fullmatch(
            r"\[([1-4])\] email (" + HASH + r"); body (" + HASH + r"); chars (\d{1,7}):(\d{1,7})",
            line,
        )
        if modern:
            if modern[2] not in parents:
                raise ValueError("source_reference_parent_invalid")
            mid, sha, marker = parents[modern[2]]
            index, start, end = int(modern[1]), int(modern[3]), int(modern[4])
        elif legacy:
            index, mid, sha, marker, start, end = (
                int(legacy[1]),
                legacy[2],
                legacy[3],
                None,
                int(legacy[4]),
                int(legacy[5]),
            )
        elif line.startswith("Sender:"):
            # Untrusted display text is NEVER a source identity or lookup key.
            continue
        else:
            raise ValueError("source_reference_format_invalid")
        if not 0 <= start < end <= 4 * 1024 * 1024:
            raise ValueError("source_reference_range_invalid")
        indices.append(index)
        result.append(SourceReference(mid, sha, marker, start, end))
    if (
        not 1 <= len(result) <= 4
        or indices != list(range(1, len(result) + 1))
        or len(set(result)) != len(result)
    ):
        raise ValueError("source_reference_invalid")
    return tuple(result)


def natural_reply(raw):
    if not references(raw):
        return raw
    answer = raw.rpartition(SOURCE_PREFIX)[0]
    if answer.startswith(CONFLICT_PREFIX):
        answer = "The emails give different information: " + answer[len(CONFLICT_PREFIX) :]
    if not answer.strip() or units(answer) > 3500:
        raise ValueError("source_display_invalid")
    return answer


def contextual_question(messages):
    current = messages[-1]["content"]
    if len(current.encode()) > 256 or not re.search(
        r"^(?:and\s+)?(?:what|how)\s+about\b|^(?:when|who|what|where|why|how)\b.{0,60}\b(?:that|it|those|these)\b",
        current,
        re.IGNORECASE,
    ):
        return current
    for message in reversed(messages[:-1]):
        if message.get("role") != "user":
            continue
        prior = message.get("content")
        if (
            not isinstance(prior, str)
            or not prior.strip()
            or source_request(prior)
            or prior.startswith("/")
            or len(prior.encode()) > 512
            or re.fullmatch(r"(?:hi|hello|hey|thanks|thank you)[.!?\s]*", prior, re.IGNORECASE)
        ):
            continue
        result = (
            "Earlier owner question for context only, NOT evidence: "
            + prior
            + "\nCurrent question: "
            + current
        )
        if len(result.encode()) <= 1024:
            return result
    return current


def focus_followup(hits, current, contextual, metadata):
    """Stable bounded selection priority for explicit follow-ups, not a relevance guarantee.

    Existing full-query/semantic ranks are unchanged for self-contained requests. A short
    owner correction should not lose its newly requested component to earlier-topic matches.
    """
    if current == contextual:
        return hits
    from pao.passage_store import STOPWORDS

    def words(value):
        tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())
        return {
            t[:-1] if len(t) > 4 and t.endswith("s") and not t.endswith("ss") else t for t in tokens
        }

    ignored = words("what how about and the not it those these that please also") | set(STOPWORDS)
    negative = set()
    for term in re.findall(r"\bnot\s+(?:the\s+)?([^\W_]+)", current, re.IGNORECASE):
        negative.update(words(term))
    positive = words(current) - ignored - negative

    def score(hit):
        text = (
            hit["text"]
            + " "
            + str((metadata or {}).get(hit["message_id"], {}).get("subject") or "")
        )
        found = words(text)
        return len(positive & found) - len(negative & found)

    return sorted(hits, key=score, reverse=True)


def human_sources(hits, metadata):
    # Facts come from current original verification, never the old footer's preview text.
    rows, seen = [], set()
    for hit in hits:
        mid = hit["message_id"]
        if mid in seen:
            continue
        seen.add(mid)
        info = metadata.get(mid)
        if info is None:
            rows.append(
                f"{len(rows) + 1}. Original email body; sender/subject metadata unavailable."
            )
            continue
        from pao.email_metadata import EmailMetadata

        value = EmailMetadata.model_validate_json(json.dumps(info))

        def preview(text):
            if text is None:
                return "unknown"
            return (
                text
                if units(text) <= 140
                else text.encode("utf-16-le")[:240].decode("utf-16-le", errors="ignore")
                + "… [truncated]"
            )

        rows.append(
            f"{len(rows) + 1}. {preview(value.subject)}\nFrom: {preview(value.sender_text)}\nReceived UTC: {value.received_utc or 'unknown'}; sent UTC: {value.sent_utc or 'unknown'}"
        )
    result = "Here are the emails behind that answer:\n\n" + "\n\n".join(rows)
    if units(result) > 1800:
        raise ValueError("source_display_budget")
    return result
