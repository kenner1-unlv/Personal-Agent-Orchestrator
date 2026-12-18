"""Single-call conversational evidence boundary; documents never grant authority.

Original chat history is deliberately excluded from retrieved factual answers. This
wrapper adds no model capability, transport, retry, or durable-state mutation.
"""

import hashlib
import json
import re

from pao.retrieval import build_packet, parse_answer

NOT_FOUND = "I couldn't find supporting evidence in the current indexed email passages."
UNAVAILABLE = "I couldn't verify a supported answer safely. Please try again later."
LATEST_LIMITATION = (
    "Ranked passages cannot establish the latest or most recent item. "
    "I can't verify ordering with this retrieval path."
)
EXHAUSTIVE_LIMITATION = (
    "Ranked passages are not a complete inventory. "
    "I can't verify collection-wide counts, totals or exhaustive lists with this retrieval path."
)
CAPABILITY = (
    "Read-only document retrieval is enabled. Ask a specific question about indexed email body "
    "text; I will cite sources. Attachments and latest-sender lookup are not supported yet."
)
_CAPABILITY = re.compile(
    r"can\s+you\s+(?:see|access|search|read)\s+(?:(?:my|the)\s+)?"
    r"(?:e-?mails?|documents?|rag)[?!.\s]*",
    re.IGNORECASE,
)
_GREETING = re.compile(
    r"(?:hi|hello|hey|good morning|good afternoon|good evening|thanks|thank you)[.!?\s]*",
    re.IGNORECASE,
)
_RECENCY = re.compile(r"\b(?:latest|newest|most\s+recent)\b", re.IGNORECASE)
_EMAIL = re.compile(r"\b(?:e-?mails?|messages?)\b", re.IGNORECASE)
_LAST = re.compile(r"\blast\b", re.IGNORECASE)
_EXHAUSTIVE = re.compile(
    r"\b(?:all|every|entire|complete)\s+(?:\w+\s+){0,3}"
    r"(?:e-?mails?|messages?|documents?|files?|invoices?|corpus|collection|inventory)\b"
    r"|\b(?:how many|number of|count of|total)\s+(?:\w+\s+){0,3}"
    r"(?:e-?mails?|messages?|documents?|files?|invoices?)\b",
    re.IGNORECASE,
)


def _bounded(text):
    return isinstance(text, str) and len(text.encode("utf-16-le")) // 2 <= 3500


class EvidenceProvider:
    """Duck-typed Bolt replacement with trusted reader/policy injected by the runner."""

    def __init__(self, base, reader, policy_check):
        self.base = base
        self.reader = reader
        self.policy_check = policy_check
        self._delivery_proof = None
        self._request_snapshot = None

    @property
    def context(self):
        return self.base.context

    @property
    def shutdown_timeout_seconds(self):
        return (
            self.base.shutdown_timeout_seconds
            + 45
            + getattr(self.reader, "extra_shutdown_seconds", 0)
        )

    def close(self):
        try:
            close = getattr(self.reader, "close", None)
            if close is not None:
                close()
        finally:
            self.base.close()

    def _check(self, snapshot):
        self.policy_check()
        if self.reader.assert_current(snapshot) is False:
            raise ValueError("evidence_stale")

    def reply(self, messages):
        self._request_snapshot = None
        result = self._reply(messages)
        self._delivery_proof = (hashlib.sha256(result.encode()).hexdigest(), self._request_snapshot)
        return result

    def authorize_delivery(self, text):
        # Proof is deliberately not reconstructed from model text. After restart an old
        # ready factual answer is rejected, never blindly replayed under a new scope.
        try:
            if (
                not self._delivery_proof
                or hashlib.sha256(text.encode()).hexdigest() != self._delivery_proof[0]
            ):
                return False
            self.policy_check()
            snapshot = self._delivery_proof[1]
            if snapshot is not None:
                self._check(snapshot)
            return True
        except Exception:  # noqa: BLE001 -- a failed pre-network check exposes no private error.
            return False

    def _reply(self, messages):
        # All operational exceptions terminate this attempt with public fixed text.
        # In particular, do not fall back to ungrounded base chat after reader failure.
        try:
            self.policy_check()
            if (
                not isinstance(messages, (list, tuple))
                or not messages
                or not isinstance(messages[-1], dict)
                or set(messages[-1]) != {"role", "content"}
                or messages[-1]["role"] != "user"
            ):
                return UNAVAILABLE
            question = messages[-1]["content"]
            if not isinstance(question, str) or not question.strip():
                return UNAVAILABLE
            if len(question.encode("utf-8")) > 1024:
                return UNAVAILABLE
            if _CAPABILITY.fullmatch(question.strip()):
                return CAPABILITY
            if _GREETING.fullmatch(question.strip()):
                answer = self.base.reply([{"role": "user", "content": question}])
                self.policy_check()
                return answer if _bounded(answer) and len(answer) <= 1800 else UNAVAILABLE
            if _RECENCY.search(question) or (_LAST.search(question) and _EMAIL.search(question)):
                return LATEST_LIMITATION
            if _EXHAUSTIVE.search(question):
                return EXHAUSTIVE_LIMITATION
            snapshot, hits = self.reader.search(question, limit=8)
            self._request_snapshot = snapshot
            self._check(snapshot)
            metadata = (
                self.reader.metadata_for_hits(hits, snapshot)
                if getattr(self.reader, "metadata_enabled", False)
                else None
            )
            packet = build_packet(
                question, hits, self.context.interactive, max_passages=4, metadata=metadata
            )
            if packet.evidence_missing:
                self._check(snapshot)
                return NOT_FOUND
            self._check(snapshot)
            reply = self.base.reply(list(packet.messages))
            self._check(snapshot)
            parsed = parse_answer(reply, packet)
            if parsed["status"] == "missing":
                return NOT_FOUND
            answer = parsed["answer"]
            if len(answer) > 1800:
                return UNAVAILABLE
            cited = set(parsed["citations"])
            # Whitelist/provenance comes only from the immutable selected packet,
            # never from model-supplied source names or offsets.
            sources = [item for item in packet.citations if item["passage_id"] in cited]
            if not 1 <= len(sources) <= 4:
                return UNAVAILABLE
            footer = "\n\nSources:\n" + "\n".join(
                f"[{index}] "
                + _metadata_footer(item)
                + f"email {item['message_id']}; body {item['body_sha256']}; "
                f"chars {item['start']}:{item['end']}"
                for index, item in enumerate(sources, 1)
            )
            prefix = "Conflicting evidence: " if parsed["status"] == "conflict" else ""
            result = prefix + answer + footer
            return result if _bounded(result) else UNAVAILABLE
        except Exception:  # noqa: BLE001 -- final privacy boundary; never log private errors.
            self._request_snapshot = None
            return UNAVAILABLE


def _metadata_footer(item):
    if "email_metadata" not in item:
        return ""
    from pao.email_metadata import EmailMetadata

    meta = EmailMetadata.model_validate_json(json.dumps(item["email_metadata"]))
    # JSON string quoting prevents source newlines/control characters impersonating footers.
    fields = {
        "sender": meta.sender_text,
        "address": meta.sender_address,
        "subject": meta.subject,
        "received_utc": meta.received_utc,
        "sent_utc": meta.sent_utc,
        "metadata_sha256": meta.source.sha256,
    }
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":")) + "; "
